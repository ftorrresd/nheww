"""The production commands of the Makefile and what compose.prod.yaml asks of Docker, without a
server: a stand-in for `docker` and `ssh` writes down how it was called."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SECRET = "sk-$HOME#$(touch stolen)`touch stolen`"
STAND_IN = """#!/bin/sh
echo "$(basename "$0") host=$DOCKER_HOST args=$*" >> "$CALLS"
case "$(basename "$0") $*" in *" -n "*) ;; *) sed 's/^/typed: /' >> "$CALLS" ;; esac  # both read it, unless told not to
"""


@pytest.fixture
def computer(tmp_path):
    """The owner's computer. `make(...)` gives the exit code, what was shown, and the calls."""
    if not (shutil.which("make") and (ROOT / "Makefile").exists()):
        pytest.skip("needs make and the repository")
    shutil.copy(ROOT / "Makefile", tmp_path)
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts")
    programs, calls = tmp_path / "programs", tmp_path / "calls"
    programs.mkdir()
    for name in ("docker", "ssh"):
        (programs / name).write_text(STAND_IN)
        (programs / name).chmod(0o755)

    def make(*args: str, typed: str = "") -> tuple[int, str, list[str]]:
        calls.write_text("")
        env = {k: v for k, v in os.environ.items() if k not in ("SERVER", "DOCKER_HOST", "MAKEFLAGS", "MAKELEVEL")}
        env |= {"PATH": f"{programs}:{env['PATH']}", "CALLS": str(calls)}
        done = subprocess.run(["make", *args], cwd=tmp_path, env=env, input=typed, capture_output=True, text=True, timeout=20)
        assert not (tmp_path / "stolen").exists()
        return done.returncode, done.stdout + done.stderr, calls.read_text().splitlines()

    make.settings = tmp_path / ".env.prod"
    return make


@pytest.mark.parametrize("line", ["SERVER=ana@192.0.2.10", "SERVER='ana@192.0.2.10'", 'SERVER="ana@192.0.2.10"  \r'])
def test_the_production_commands_go_to_the_server_in_the_settings(computer, line):
    computer.settings.write_text(f"DEEPSEEK_API_KEY={SECRET}\n{line}\nNHEWW_ADDRESS=example.duckdns.org\n")
    for command in (["deploy"], ["prod-status"], ["prod-logs"], ["prod-login", "NAME=Ana"], ["backup"]):
        code, shown, calls = computer(*command)
        assert code == 0, shown
        assert calls[0].startswith("ssh ") and "ana@192.0.2.10" in calls[0]  # opened before Docker needs it
        docker = [call for call in calls if call.startswith("docker ")]
        assert docker and all(call.startswith("docker host=ssh://ana@192.0.2.10 args=") for call in docker)
        assert "192.0.2.10" not in shown and "sk-" not in shown


def test_the_server_on_the_command_line_wins(computer):
    computer.settings.write_text("SERVER=ana@192.0.2.10\n")
    _, _, calls = computer("prod-status", "SERVER=bruno@192.0.2.20")
    assert calls and all("ana@" not in call for call in calls) and "host=ssh://bruno@192.0.2.20" in calls[-1]


def test_what_is_typed_reaches_the_command_on_the_server(computer):
    computer.settings.write_text("SERVER=ana@192.0.2.10\n")
    _, _, calls = computer("prod-login", "NAME=Ana", typed="girassol amarelo\n")
    assert calls[-2].endswith('nheww login Ana') and calls[-1] == "typed: girassol amarelo"


def test_without_a_server_it_says_where_to_put_it(computer):
    computer.settings.write_text("#SERVER=ana@192.0.2.10\nNHEWW_SERVER=x\n")
    code, shown, calls = computer("deploy")
    assert code != 0 and "SERVER=user@your-server" in shown and ".env.prod" in shown and calls == []


def test_only_the_proxy_is_open_and_both_containers_are_locked_down(tmp_path):
    if not (shutil.which("docker") and (ROOT / "compose.prod.yaml").exists()):
        pytest.skip("needs Docker Compose, though no Docker running")
    shutil.copy(ROOT / "compose.prod.yaml", tmp_path)
    settings = tmp_path / ".env.prod"
    compose = ["docker", "compose", "--env-file", ".env.prod", "-f", "compose.prod.yaml", "config", "--format", "json"]

    def config() -> subprocess.CompletedProcess:
        return subprocess.run(compose, cwd=tmp_path, capture_output=True, text=True, timeout=20)

    settings.write_text("DEEPSEEK_API_KEY=x\n")
    assert "put the address of the app in .env.prod" in config().stderr
    settings.write_text("DEEPSEEK_API_KEY=x\nNHEWW_ADDRESS=example.duckdns.org\nSERVER=ana@192.0.2.10\n")
    answer = config()
    assert answer.returncode == 0, answer.stderr
    assert "192.0.2.10" not in answer.stdout
    services = json.loads(answer.stdout)["services"]
    assert sorted(port["published"] for service in services.values() for port in service.get("ports", [])) == ["443", "80"]
    assert "ports" not in services["nheww"]
    for service in services.values():
        assert service["read_only"] and service["cap_drop"] == ["ALL"] and "cap_add" not in service
        assert service["security_opt"] == ["no-new-privileges:true"]
        assert service["pids_limit"] and service["mem_limit"] and service["restart"] == "always"
    assert services["proxy"]["environment"] == {"NHEWW_ADDRESS": "example.duckdns.org"}
