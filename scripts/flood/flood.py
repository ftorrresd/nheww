"""`make flood`: flood the production setup on this computer, while two people go on writing.

It makes a stand-in for the server: a container with 2 processors and 2 GB of memory, with SSH, the
firewall of server/nftables.conf and a Docker of its own, which runs compose.prod.yaml as the real
one does. Around it, on a network with no way out, a container for the casa and one for the
strangers. All of them are made for the occasion and removed at the end, and nothing else is touched.
What stays is what makes the next build fast: the images downloaded the first time, and the stages
of the build. It needs podman, or a Docker that this user can reach.

There is no option for an address to flood: only the server it made, whose address is private
(target.py checks it again).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

HERE = Path(__file__).parent
MINE = f"nheww-flood-{os.getpid()}"
NET4, NET6 = "10.213.0.0/16", "fd00:213::/32"
SERVER4, SERVER6 = "10.213.0.2", "fd00:213::2"
CASA4, STRANGERS4 = "10.213.0.3", "10.213.0.4"
SERVER = ["--cpus=2", "--memory=2g", "--memory-swap=2g", "--pids-limit=2000"]
STRANGERS = ["--cpus=2", "--memory=1g", "--memory-swap=1g", "--pids-limit=200"]
CASA = ["--cpus=0.5", "--memory=256m", "--memory-swap=256m", "--pids-limit=50"]
CALM, AFTER = 6, 12  # seconds before and after the flood
LONGEST_FLOOD = 60
PASSWORD = "girassol amarelo"
LATEST = 2.0  # seconds a message may take to arrive


def engine() -> str:
    for name in ("podman", "docker"):
        if shutil.which(name) and run(name, "info", check=False, quiet=True).returncode == 0:
            return name
    sys.exit("It needs podman, or a Docker that this user can reach.")


def run(*command: object, check: bool = True, quiet: bool = False, **more) -> subprocess.CompletedProcess:
    more = {"capture_output": True, "text": True, "timeout": 900} | more
    done = subprocess.run([str(part) for part in command], **more)
    if check and done.returncode != 0:
        sys.exit(f"Failed: {' '.join(map(str, command))}\n{(done.stderr or '')[-3000:]}")
    return done


class Stage:
    """The containers, and what is asked of them."""

    def __init__(self, tree: Path, strangers: int) -> None:
        self.docker, self.tree, self.strangers = engine(), tree, strangers

    def do(self, *command: object, **more) -> str:
        return run(self.docker, *command, **more).stdout

    def on_server(self, command: str, **more) -> str:
        return self.do("exec", *(["-i"] if "input" in more else []), f"{MINE}-server", "sh", "-c", command, **more)

    def build(self) -> None:
        for target, name in (("runtime", "nheww:prod"), ("proxy", "nheww-proxy:prod")):
            self.do("build", "-q", "--target", target, "-t", f"localhost/{MINE}-{name}", self.tree)
        self.do("build", "-q", "-t", f"localhost/{MINE}", HERE)

    def start(self) -> None:
        self.do("network", "create", "--internal", "--ipv6", "--subnet", NET4, "--subnet", NET6, MINE)
        self.do(
            "run", "-d", "--rm", "--privileged", "--name", f"{MINE}-server", *SERVER, "--network", MINE,
            "--ip", SERVER4, "--ip6", SERVER6,
            "-v", "/var/lib/docker", "-e", "DOCKER_TLS_CERTDIR=", f"localhost/{MINE}", "dockerd",
        )  # fmt: skip
        self.wait("docker info", 60)
        for name in ("nheww:prod", "nheww-proxy:prod"):
            save = subprocess.Popen([self.docker, "save", f"localhost/{MINE}-{name}"], stdout=subprocess.PIPE)
            loaded = self.do("exec", "-i", f"{MINE}-server", "docker", "load", stdin=save.stdout)
            save.wait()
            self.on_server(f"docker tag {loaded.split()[-1]} {name}")
        # The firewall and SSH as docs/SERVER.md sets them up, and what `make deploy` starts.
        self.do("cp", self.tree / "server/nftables.conf", f"{MINE}-server:/etc/nftables.conf")
        self.do("cp", self.tree / "compose.prod.yaml", f"{MINE}-server:/root/compose.prod.yaml")
        self.on_server("nft -f /etc/nftables.conf && /usr/sbin/sshd")
        # An invented key: the network has no way out, so the model is never reached.
        self.on_server("printf 'NHEWW_ADDRESS=casa.internal\\nDEEPSEEK_API_KEY=invented\\n' > /root/.env.prod")
        self.on_server(f"cd /root && {COMPOSE} up -d --no-build --wait --wait-timeout 120")
        for name in ("Ana", "Bruno"):
            self.on_server(f"cd /root && {COMPOSE} exec -T nheww nheww login {name}", input=f"{PASSWORD}\n{PASSWORD}\n")
        self.do(
            "run", "-d", "--rm", "--name", f"{MINE}-strangers", *STRANGERS, "--cap-add=NET_ADMIN", "--network", MINE,
            "--ip", STRANGERS4, "--entrypoint", "sleep", f"localhost/{MINE}", "3600",
        )  # fmt: skip

    def wait(self, command: str, seconds: float) -> None:
        until = time.monotonic() + seconds
        while self.do("exec", f"{MINE}-server", "sh", "-c", f"{command} >/dev/null 2>&1 && echo yes", check=False) != "yes\n":
            if time.monotonic() > until:
                sys.exit(f"The stand-in server is not ready after {seconds} s: {command}")
            time.sleep(0.5)

    def addresses(self) -> list[str]:
        """The strangers': as many IPv4 addresses as asked for, and half as many IPv6 networks."""
        ours = [f"10.213.{1 + n // 250}.{1 + n % 250}" for n in range(self.strangers)]
        ours += [f"fd00:213:0:{1 + n:x}::1" for n in range(self.strangers // 2)]
        batch = "\n".join(f"addr add {a}{'/16' if '.' in a else '/32 nodad'} dev eth0" for a in ours)
        self.do("exec", "-i", f"{MINE}-strangers", "ip", "-batch", "-", input=batch)
        return ours

    def paths(self) -> list[str]:
        """What a page load asks for, and one address of the casa."""
        page = self.on_server(f"cd /root && {COMPOSE} exec -T nheww python -c \"{READ_PAGE}\"")
        return ["/", "/api/conversa", *re.findall(r'(?:src|href)="(/assets/[^"]+)"', page)]

    def state(self) -> dict[str, dict]:
        """What the containers use, and what became of them."""
        found = {}
        for name in ("nheww", "proxy"):
            out = self.on_server(STATE.format(name=f"nheww-prod-{name}-1"), check=False)
            values = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
            found[name] = values
        return found

    def remove(self) -> None:
        for name in ("strangers", "casa", "server"):
            self.do("rm", "-f", "-v", f"{MINE}-{name}", check=False)
        self.do("network", "rm", "-f", MINE, check=False)
        for name in ("", "-nheww:prod", "-nheww-proxy:prod"):
            self.do("rmi", f"localhost/{MINE}{name}", check=False)


COMPOSE = "docker compose --env-file .env.prod -f compose.prod.yaml"
READ_PAGE = "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/').read().decode())"
STATE = """
id=$(docker inspect -f '{{{{.Id}}}}' {name})
docker inspect -f 'restarts={{{{.RestartCount}}}}
health={{{{if .State.Health}}}}{{{{.State.Health.Status}}}}{{{{end}}}}
started={{{{.State.StartedAt}}}}' $id
cd /sys/fs/cgroup/docker/$id && awk '/^(anon|kernel|sock) /{{s+=$2}} END{{print "memory=" s}}' memory.stat
echo "limit=$(cat memory.max)"; awk '/^oom_kill /{{print "killed=" $2}}' memory.events
awk '/^usage_usec/{{print "cpu=" $2}}' cpu.stat; echo "pids=$(cat pids.current)"
echo "logs=$(du -sk /var/lib/docker/containers/$id | cut -f1)"
"""


# --- the report ----------------------------------------------------------------------------------


def _times(events: list[dict], what: str, start: float, end: float) -> str:
    those = [e for e in events if e["what"] == what and start <= e["at"] < end]
    took = sorted(e["took"] for e in those if "failed" not in e)
    failed = len(those) - len(took)
    if not took:
        return f"none worked, {failed} failed" if failed else "none"
    late = took[max(0, int(len(took) * 0.95 + 0.5) - 1)]
    text = f"{len(took)}: half within {statistics.median(took):.2f} s, 95% {late:.2f} s, slowest {took[-1]:.2f} s"
    return text + (f"; {failed} failed" if failed else "")


def flood(args: argparse.Namespace) -> int:
    stage = Stage(args.tree.resolve(), args.strangers)
    try:
        print("Building the images and starting the stand-in server...", flush=True)
        stage.build()
        stage.start()
        sources, paths = stage.addresses(), stage.paths()
        before = stage.state()
        total = CALM + args.seconds + AFTER
        casa = subprocess.Popen(
            [stage.docker, "run", "--rm", "--name", f"{MINE}-casa", *CASA, "--network", MINE, "--ip", CASA4,
             "--entrypoint", "python3", f"localhost/{MINE}",
             "/flood/casa.py", SERVER4, PASSWORD, f"--seconds={total}"],
            stdout=subprocess.PIPE, text=True,
        )  # fmt: skip
        for line in casa.stdout:
            if line == "ready\n":
                break
        else:
            sys.exit("The casa could not log in.")
        began = time.time()
        time.sleep(CALM)
        print(f"Flooding it for {args.seconds} s from {len(sources)} addresses...", flush=True)
        strangers = subprocess.Popen(
            [stage.docker, "exec", f"{MINE}-strangers", "python3", "/flood/strangers.py", SERVER4, SERVER6,
             f"--sources={','.join(sources)}", f"--paths={','.join(paths)}", f"--seconds={args.seconds}",
             *([f"--kinds={args.kinds}"] if args.kinds else [])],
            stdout=subprocess.PIPE, text=True,
        )  # fmt: skip
        flooding, most, last = time.time(), {"nheww": 0, "proxy": 0}, before
        while strangers.poll() is None and time.time() < flooding + args.seconds + 15:
            time.sleep(1.5)
            for name, now in stage.state().items():
                most[name] = max(most[name], int(now.get("memory") or 0))
        with suppress(ProcessLookupError):
            strangers.kill()
        over = time.time()
        if over < flooding + args.seconds - 1:
            sys.exit("The strangers stopped too soon: nothing was proved.")
        did: dict[str, int] = {}
        for line in strangers.stdout:
            for what, count in json.loads(line).items():
                did[what] = did.get(what, 0) + count
        spent = stage.state()
        events = [json.loads(line) for line in casa.stdout if line.startswith("{")]
        last = stage.state()
        logs = stage.on_server("for c in nheww proxy; do echo \"--- $c\"; docker logs nheww-prod-$c-1 2>&1 | tail -n 400; done")
        if args.keep:
            args.keep.write_text(json.dumps(events) + "\n" + json.dumps(did) + "\n" + logs)
        end = began + total
        print("\nThe strangers:", ", ".join(f"{k} {v}" for k, v in sorted(did.items())))
        for title, start, stop in (("before", began, flooding), ("during", flooding, over), ("after", over, end + 1)):
            print(f"\n{title.capitalize()} the flood")
            for what, name in (("message", "messages arrived"), ("opening", "app opened again"), ("login", "another login"), ("ssh", "SSH answered")):
                print(f"  {name:17} {_times(events, what, start, stop)}")
        print(f"\nLive feeds lost: {sum(e['what'] == 'feed lost' for e in events)}")
        for name in ("nheww", "proxy"):
            cpu = (int(spent[name].get("cpu", 0)) - int(before[name]["cpu"])) / 1e6 / max(1, over - began)
            print(
                f"{name:6} memory at most {most[name] >> 20} of {int(last[name].get('limit', 0)) >> 20} MiB, {cpu:.2f} processors, "
                f"{last[name].get('logs')} KB of logs, {last[name].get('restarts')} restarts, health {last[name].get('health') or '-'}"
            )
        return _verdict(events, before, last, flooding, over)
    finally:
        print("Removing what was made...", flush=True)
        stage.remove()


def _verdict(events: list[dict], before: dict, last: dict, flooding: float, over: float) -> int:
    wrong = []
    messages = [e for e in events if e["what"] == "message"]
    if not any(flooding <= e["at"] < over for e in messages):
        wrong.append("nothing was written during the flood")
    if late := [e for e in messages if "failed" in e or e["took"] > LATEST]:
        wrong.append(f"{len(late)} of {len(messages)} messages took more than {LATEST:g} s, or never arrived")
    if any("failed" in e for e in events if e["what"] == "ssh"):
        wrong.append("SSH did not always answer")
    for name in last:
        if last[name].get("started") != before[name].get("started") or last[name].get("restarts") != "0":
            wrong.append(f"{name} was started again")
        if last[name].get("health") not in ("", "healthy"):
            wrong.append(f"{name} is {last[name].get('health')}")
    print("\n" + ("Not good: " + "; ".join(wrong) if wrong else f"Good: every message arrived within {LATEST:g} s."))
    return 1 if wrong else 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="make flood", description=__doc__.partition("\n\n")[0])
    parser.add_argument("--seconds", type=int, default=40, help=f"of flood (at most {LONGEST_FLOOD})")
    parser.add_argument("--strangers", type=int, default=100, help="addresses they come from")
    parser.add_argument("--kinds", help="only some, with commas: connections,slow,requests,forged,guesses,large,unread")
    parser.add_argument("--tree", type=Path, default=HERE.parent.parent, help="another copy of nheww, to compare")
    parser.add_argument("--keep", type=Path, help="write everything that was measured, and the logs, to this file")
    args = parser.parse_args()
    args.seconds, args.strangers = min(args.seconds, LONGEST_FLOOD), max(2, min(args.strangers, 1000))
    sys.exit(flood(args))


if __name__ == "__main__":
    main()
