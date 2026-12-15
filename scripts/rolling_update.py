"""Replace app replicas in one running Compose project, leaving DB and gateway running."""
import argparse
import ipaddress
from pathlib import Path
import subprocess as sp

ROOT = Path(__file__).resolve().parents[1]


def roll(original, add_ready, route, stop):
    """Only stop a member after a healthy replacement and a successful drain."""
    active = list(original)
    if len(active) < 2 or len(set(active)) != len(active):
        raise ValueError("Need at least two distinct healthy replicas")
    route(active)
    for old in list(active):
        new = add_ready()
        if new in active:
            raise RuntimeError("Replacement must be a new replica")
        active = [member for member in active if member != old] + [new]
        route(active)
        stop(old)
    return active


# Reload returns before old workers have finished their last requests.
RELOAD = """
test -s /var/run/app.inc
master=$(cat /var/run/nginx.pid)
children=/proc/$master/task/$master/children
old=$(cat "$children")
test -n "$old"
cat > /var/run/app.next
test -s /var/run/app.next
cp /var/run/app.inc /var/run/app.prev
mv /var/run/app.next /var/run/app.inc
if ! nginx -t || ! nginx -s reload; then
    mv /var/run/app.prev /var/run/app.inc
    exit 1
fi
for i in $(seq 1 90); do
    sleep 0.5
    busy=0
    for pid in $old; do
        if kill -0 "$pid" 2>/dev/null; then busy=1; fi
    done
    if [ "$busy" = 0 ] && [ -n "$(cat "$children")" ]; then
        wget -qO- http://127.0.0.1:8080/api/v1/health >/dev/null
        exit 0
    fi
done
echo "Nginx workers did not drain; keeping app containers running" >&2
exit 1
"""


def deploy(project):
    compose = ["docker", "compose", "-p", project, "-f", "docker-compose.yml"]

    def output(*args):
        return sp.check_output(args, cwd=ROOT, text=True).strip()

    def ids():
        return output(*compose, "ps", "-a", "-q", "app").splitlines()

    def address(container):
        info = output("docker", "inspect", "-f",
                      '{{.State.Health.Status}} {{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}',
                      container).split()
        if len(info) != 2 or info[0] != "healthy":
            raise RuntimeError(f"{container[:12]} must be healthy on one Compose network")
        return ipaddress.IPv4Address(info[1])

    gateway = compose + ["exec", "-T", "gateway"]

    def route(active):
        content = "".join(f"server {address(c)}:8080 max_fails=1 fail_timeout=5s;\n" for c in active)
        sp.run(gateway + ["sh", "-ec", RELOAD], cwd=ROOT, input=content.encode(), check=True)

    original = ids()
    if len(original) < 2:
        raise RuntimeError("Start the production project with --scale app=2 or more")
    for container in original:
        address(container)
    default = output(*gateway, "cat", "/etc/nginx/upstream.default")
    if not default or output(*gateway, "cat", "/var/run/app.inc") != default:
        raise RuntimeError("Gateway already pinned. Check the previous rollout before retrying.")
    tag = output("docker", "inspect", "-f", "{{.Config.Image}}", original[0])
    if tag not in output(*compose, "config", "--images", "app").splitlines():
        raise RuntimeError("Running app image does not match this Compose project")
    sp.run(compose + ["build", "app"], cwd=ROOT, check=True)
    built = output("docker", "image", "inspect", "-f", "{{.Id}}", tag)

    def add_ready():
        before = set(ids())
        if len(before) != len(original):
            raise RuntimeError("Replica count changed unexpectedly")
        sp.run(compose + ["up", "-d", "--no-build", "--no-recreate", "--no-deps", "--wait",
                          "--wait-timeout", "180", "--scale", f"app={len(before)+1}", "app"],
               cwd=ROOT, check=True)
        after = set(ids())
        if not before < after or len(after) != len(before) + 1:
            raise RuntimeError("Unexpected change to running replicas")
        new = (after - before).pop()
        address(new)
        if output("docker", "inspect", "-f", "{{.Image}}", new) != built:
            raise RuntimeError("Replacement did not start from the image just built")
        return new

    def stop(old):
        sp.run(["docker", "stop", "--time", "45", old], check=True)
        if output("docker", "inspect", "-f", "{{.State.ExitCode}}", old) not in ("0", "143"):
            raise RuntimeError("Old replica did not exit gracefully")
        sp.run(["docker", "rm", old], check=True)

    current = roll(original, add_ready, route, stop)
    if set(ids()) != set(current):
        raise RuntimeError("Replica set changed before DNS handoff")
    for container in current:
        address(container)
    sp.run(gateway + ["sh", "-ec", RELOAD], cwd=ROOT, input=(default + "\n").encode(), check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="Existing production Compose project")
    deploy(parser.parse_args().project)
