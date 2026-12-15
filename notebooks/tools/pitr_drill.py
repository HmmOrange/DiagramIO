"""ADR-018. Restore a disposable cluster from the same archive and base scripts as Compose."""
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import shutil
import subprocess as sp
import tempfile
import time

import bench_meta as bm
from deploy_lab import ROOT, binary, port


def drill():
    (ROOT / "target").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "target") as tmp:
        results = exercise(Path(tmp))
    meta = bm.run_meta("ADR-018", {}, repo=ROOT, **results)
    bm.save_run_meta(ROOT / "target/results/adr018", meta)
    print(results)
    return results


def exercise(work):
    pg = Path(binary("pg_ctl", os.getenv("PG_BIN"))).parent
    path = [str(pg)]
    if os.name == "nt":
        path.append(str(Path(os.environ["ProgramFiles"]) / "Git/usr/bin"))
    path.append(os.environ["PATH"])
    password = secrets.token_hex(24)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update(PATH=os.pathsep.join(path), PGHOST="127.0.0.1", PGUSER="postgres",
               PGDATABASE="postgres", PGPASSWORD=password, POSTGRES_PASSWORD=password,
               POSTGRES_USER="postgres", POSTGRES_DB="postgres")
    shell = binary("sh", env["PATH"])
    for script in ("archive.sh", "base.sh", "restore.sh"):
        shutil.copyfile(ROOT / "deploy/backup" / script, work / script)
    (work / "wal").mkdir()
    (work / "base").mkdir()
    (work / "pw").write_text(password + "\n", encoding="ascii")

    def run(tool, *args):
        command = [shell if tool == "sh" else binary(tool, str(pg)), *args]
        if tool == "pg_ctl":
            # On Windows the background postmaster can inherit an output pipe.
            sp.run(command, cwd=work, env=env, stdout=sp.DEVNULL, check=True, timeout=90)
            return
        return sp.check_output(command, cwd=work, env=env, text=True, timeout=90).strip()

    def sql(query):
        return run("psql", "-XAtqw", "-v", "ON_ERROR_STOP=1", "-c", query)

    @contextmanager
    def server(name):
        env["PGPORT"] = str(port())
        log = work / (name + ".log")
        try:
            run("pg_ctl", "-D", name, "-l", log, "-w", "-o", f"-h 127.0.0.1 -p {env['PGPORT']}", "start")
            try:
                yield
            finally:
                if (work / name / "postmaster.pid").exists():
                    run("pg_ctl", "-D", name, "-w", "-m", "fast", "stop")
        except Exception:
            if log.exists():
                print(log.read_text(errors="replace")[-1200:])
            raise

    run("initdb", "-D", "primary", "-U", "postgres", "--pwfile=pw",
        "--auth=scram-sha-256", "--locale=C", "-E", "UTF8")
    (work / "pw").unlink()
    with (work / "primary/postgresql.conf").open("a", encoding="ascii") as config:
        config.write("""
wal_level = replica
archive_mode = on
archive_timeout = 60
archive_command = 'sh ../archive.sh "%p" "../wal/%f"'
""")
    with server("primary"):
        version = sql("SHOW server_version")
        sql("CREATE TABLE marker (id int primary key); INSERT INTO marker VALUES (1)")
        run("sh", "base.sh", "base")
        [verified] = (work / "base").glob("*.verified")
        base = verified.with_suffix("")
        sql("INSERT INTO marker VALUES (2)")
        sql("SELECT pg_create_restore_point('before_delete')")
        point = float(sql("SELECT extract(epoch FROM clock_timestamp())"))
        time.sleep(1)
        incident = float(sql("DELETE FROM marker RETURNING extract(epoch FROM clock_timestamp())").splitlines()[0])
        assert sql("SELECT count(*) FROM marker") == "0"
        segment = sql("SELECT pg_walfile_name(pg_current_wal_insert_lsn())")
        sql("SELECT pg_switch_wal()")
        done = work / "primary/pg_wal/archive_status" / (segment + ".done")
        deadline = time.monotonic() + 30
        while not done.exists() and time.monotonic() < deadline:
            time.sleep(.2)
        assert done.exists() and (work / "wal" / segment).is_file(), "WAL archive timeout"

    start = time.monotonic()
    run("sh", "restore.sh", base.relative_to(work).as_posix(), "before_delete", "recovered", "../wal")
    with server("recovered"):
        deadline = time.monotonic() + 30
        while sql("SELECT pg_is_in_recovery()") != "f":
            if time.monotonic() > deadline:
                raise TimeoutError("Recovery did not finish")
            time.sleep(.2)
        rows = sql("SELECT id FROM marker ORDER BY id").splitlines()
        assert rows == ["1", "2"], rows
        elapsed = time.monotonic() - start
    return dict(postgres=version, target="before_delete", restored_rows=len(rows),
                lost_valid_rows=0, target_gap_s=round(incident - point, 3), rto_s=round(elapsed, 3))


if __name__ == "__main__":
    drill()
