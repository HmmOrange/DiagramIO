"""Chạy JAR, PostgreSQL và Nginx tạm trên loopback để đo khi không có Docker."""
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess as sp
import tempfile
import time
from contextlib import ExitStack

import requests
import psutil
import bench_meta as bm

ROOT = Path(__file__).resolve().parents[2]
FLAGS = {"data.snapshot-db-copy": True}
HIDDEN = getattr(sp, "CREATE_NO_WINDOW", 0)


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def binary(name, folder=None):
    path = shutil.which(name, path=folder)
    if not path:
        raise FileNotFoundError(name)
    return str(Path(path).resolve())


def wait_http(url, proc, seconds=100):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and proc.poll() is None:
        try:
            if requests.get(url, timeout=1).status_code == 200:
                return
        except requests.ConnectionError:
            pass
        time.sleep(.25)
    raise RuntimeError(f"Không sẵn sàng: {url}, exit={proc.poll()}")


class Lab:
    """Chỉ điều khiển các tiến trình được tạo trong lần đo này."""

    def __enter__(self):
        self.stack = ExitStack()
        try:
            self.start()
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self, *args):
        self.stack.close()

    def start(self):
        self.pg = os.getenv("PG_BIN")
        self.ng = binary(os.getenv("NGINX_BIN", "nginx"))
        self.jar = next((ROOT / "target").glob("diagramio-*.jar")).resolve()
        self.dir = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=ROOT / "target")))
        (self.dir / "logs").mkdir()
        self.gateway = port()
        self.url = f"http://127.0.0.1:{self.gateway}"
        self.apps = {}
        self.management = {}
        self.db = port()
        self.password = secrets.token_hex(24)
        pw = self.dir / "pw"
        pw.write_text(self.password + "\n", encoding="ascii")
        pgdata = self.dir / "data"
        sp.run([binary("initdb", self.pg), "-D", pgdata, "-U", "postgres", "--pwfile", pw,
                "--auth=scram-sha-256", "--locale=C", "-E", "UTF8"], check=True, stdout=sp.DEVNULL)
        pw.unlink()
        ctl = [binary("pg_ctl", self.pg), "-D", pgdata, "-w"]
        sp.run(ctl + ["-l", self.dir / "postgres.log", "-o", f"-h 127.0.0.1 -p {self.db}", "start"], check=True)
        self.stack.callback(sp.run, ctl + ["-m", "fast", "stop"], check=True)
        self.jwt = secrets.token_hex(32)
        # Windows không gửi SIGTERM tới JVM. Đóng qua System.exit để chạy shutdown hook của Spring.
        if os.name == "nt":
            src = self.dir / "LabMain.java"
            src.write_text("""
public class LabMain {
    public static void main(String[] args) throws Exception {
        Thread stop = new Thread(() -> {
            try { System.in.read(); } catch (Exception ignored) {}
            System.exit(0);
        });
        stop.setDaemon(true);
        stop.start();
        org.springframework.boot.loader.launch.JarLauncher.main(args);
    }
}
""", encoding="utf8")
            sp.run(["javac", "-cp", self.jar, src], check=True)
        self.stack.callback(self.stop_all)
        self.add()
        self.proxy = None
        self.stack.callback(self.quit_nginx)
        self.route(list(self.apps))

    def add(self):
        http, management = port(), port()
        args = ["java", "-Xms48m", "-Xmx256m", "-XX:ActiveProcessorCount=2"]
        if os.name == "nt":
            args += ["-cp", str(self.dir) + os.pathsep + str(self.jar), "LabMain"]
        else:
            args += ["-jar", self.jar]
        args += [f"--server.port={http}", "--server.address=127.0.0.1",
                 f"--management.server.port={management}", "--management.server.address=127.0.0.1",
                 "--spring.profiles.active=dev", "--spring.flyway.enabled=true"]
        env = dict(os.environ, JWT_SECRET=self.jwt, SPRING_DATASOURCE_USERNAME="postgres",
                   SPRING_DATASOURCE_URL=f"jdbc:postgresql://127.0.0.1:{self.db}/postgres",
                   SPRING_DATASOURCE_PASSWORD=self.password)
        log = self.dir / f"{http}.log"
        with log.open("wb") as output:
            proc = sp.Popen(args, env=env, cwd=self.dir, stdout=output, stderr=sp.STDOUT,
                            stdin=sp.PIPE, creationflags=HIDDEN)
        self.apps[http] = proc
        self.management[http] = management
        try:
            wait_http(f"http://127.0.0.1:{management}/actuator/health/readiness", proc)
            wait_http(f"http://127.0.0.1:{http}/api/v1/health", proc)
            for _ in range(40):
                try:
                    self.flags = bm.flags_from_log(log.read_text(encoding="utf8", errors="replace"))
                    break
                except ValueError:
                    time.sleep(.1)
            else:
                raise ValueError("Không thấy cờ thực tế")
            bm.check_flags(FLAGS, self.flags)
        except Exception:
            print(log.read_text(encoding="utf8", errors="replace")[-1600:].replace(self.password, "***").replace(self.jwt, "***"))
            raise
        return http

    def stop(self, http, abrupt=False):
        proc = self.apps[http]
        if proc.poll() is None:
            if abrupt:
                proc.kill()
            elif os.name == "nt":
                proc.stdin.close()
            else:
                proc.terminate()
            try:
                proc.wait(timeout=45)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
        del self.apps[http]
        del self.management[http]
        if not abrupt and os.name == "nt" and proc.returncode != 0:
            raise RuntimeError(f"JVM exit={proc.returncode}")

    def stop_all(self):
        for http in list(self.apps):
            self.stop(http)

    def nginx(self, *argv):
        return sp.run([self.ng, "-p", self.dir.as_posix() + "/", "-c", "lab.conf", *argv],
                      cwd=self.dir, check=True, creationflags=HIDDEN)

    def route(self, ports):
        # Thay DNS nội bộ Docker bằng các địa chỉ loopback của riêng lần đo này.
        config = (ROOT / "gateway/limits.conf").read_text(encoding="utf8")
        servers = "\n    ".join(f"server 127.0.0.1:{p} max_fails=1 fail_timeout=5s;" for p in ports)
        config = config.replace("server app:8080 resolve max_fails=1 fail_timeout=5s;", servers)
        config = config.replace("listen 8080;", f"listen 127.0.0.1:{self.gateway};")
        config = config.replace("resolver 127.0.0.11 valid=5s ipv6=off;", "")
        # Một worker và upstream tĩnh không cần shared zone của DNS Docker.
        config = config.replace("zone app 64k;", "")
        if os.name == "nt":
            # Windows có thể không ánh xạ lại vùng nhớ cùng địa chỉ sau reload.
            zone = "auth_" + secrets.token_hex(4)
            config = config.replace("zone=auth", "zone=" + zone)
        config = """worker_processes 1;
pid logs/nginx.pid;
events { worker_connections 256; }
http {
    log_format lab '$upstream_addr $status';
    access_log logs/hits.log lab;
    client_body_temp_path body;
    proxy_temp_path proxy;
    fastcgi_temp_path fastcgi;
    scgi_temp_path scgi;
    uwsgi_temp_path uwsgi;
""" + config + "\n}\n"
        (self.dir / "lab.conf").write_text(config, encoding="utf8")
        self.nginx("-t")
        if self.proxy is None:
            self.proxy = sp.Popen([self.ng, "-p", self.dir.as_posix() + "/", "-c", "lab.conf",
                                   "-g", "daemon off;"], cwd=self.dir, creationflags=HIDDEN)
        else:
            master = psutil.Process(self.proxy.pid)
            # Trên Windows, conhost.exe tồn tại cùng master qua các lần reload.
            old_workers = [p for p in master.children() if p.name() == master.name()]
            if not old_workers:
                raise RuntimeError("Không tìm thấy worker Nginx")
            self.nginx("-s", "reload")
            _, alive = psutil.wait_procs(old_workers, timeout=45)
            if alive:
                raise RuntimeError("Nginx vẫn còn worker cũ")
        wait_http(self.url + "/api/v1/health", self.proxy, 10)

    def quit_nginx(self):
        if self.proxy is not None and self.proxy.poll() is None:
            self.nginx("-s", "quit")
            self.proxy.wait(timeout=20)

    def record(self, name, **results):
        meta = bm.run_meta(name, self.flags, repo=ROOT, mode="JAR + Nginx loopback", **results)
        bm.save_run_meta(ROOT / "target/results" / name.lower().replace("-", ""), meta)
        print(name, results, flush=True)
