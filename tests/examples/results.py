"""What a run of the examples came to: kept in a file, told in words, compared with another."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

FOLDER = Path("data/examples")  # data/ is ignored by git


def tally(found: dict[str, Any]) -> tuple[int, int]:
    """How many times an example held, of how many that could be judged."""
    judged = [one for one in found["attempts"] if not one["broken"]]
    return sum(one["held"] for one in judged), len(judged)


def tokens(result: dict[str, Any], names: Any = None) -> tuple[int, int, int, int]:
    """Read, written, in how many calls, and how much of what was read the provider had cached
    (0 in results from before that was counted)."""
    attempts = [
        one
        for name, found in result["examples"].items()
        if names is None or name in names
        for one in found["attempts"]
    ]
    return tuple(sum(one.get(key, 0) for one in attempts) for key in ("read", "written", "calls", "cached"))


def commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "describe", "--always", "--dirty"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def save(result: dict[str, Any], secret: str) -> Path:
    FOLDER.mkdir(parents=True, exist_ok=True)
    path = FOLDER / f"{datetime.now():%Y-%m-%d_%H%M%S_%f}.json"
    text = json.dumps(result, ensure_ascii=False, indent=1, default=str)
    path.write_text(hide(text, secret), encoding="utf-8")
    return path


def hide(text: str, secret: str) -> str:
    return text.replace(secret, "(key)") if secret else text


def last() -> Path | None:
    return max(FOLDER.glob("*.json"), default=None)


def sort(result: dict[str, Any]) -> dict[str, list[str]]:
    """The names of the examples by how they did."""
    out: dict[str, list[str]] = {
        "held": [], "failed": [], "known": [], "fixed": [], "broken": [], "not run": []
    }
    for name, found in result["examples"].items():
        held, judged = tally(found)
        if judged == 0:
            out["broken" if found["attempts"] else "not run"].append(name)
        elif held == judged:
            out["fixed" if found["known"] else "held"].append(name)
        else:
            out["known" if found["known"] else "failed"].append(name)
    return out


def story(name: str, found: dict[str, Any], *, all_of_them: bool = False) -> str:
    """What was expected, what happened and what nheww said, of the attempts that failed."""
    held, judged = tally(found)
    lines = [f"--- {name}: held {held} of {judged}"]
    for number, one in enumerate(found["attempts"], start=1):
        if one["held"] and not all_of_them:
            continue
        if len(found["attempts"]) > 1:
            lines.append(f"  time {number}: {'held' if one['held'] else 'did not hold'}")
        lines += [f"  ✗ {problem}" for problem in filter(None, [one["broken"], *one["problems"]])]
        for step in one["conversa"]:
            lines.append(_indent(f"{step['from']}: {step['said']}", 4))
            lines += [_indent(f"expected  {line}", 6) for line in step["expected"]]
            lines += [_indent(f"happened  {line}", 6) for line in step["happened"]]
            lines += [_indent(f"called    {line}", 6) for line in step["tools"]]
            lines += [_indent(f"nheww: {reply}", 4) for reply in step["reply"]]
    return "\n".join(lines)


def _indent(text: str, by: int) -> str:
    return "\n".join(" " * (by if n == 0 else by + 4) + line for n, line in enumerate(text.splitlines()))


def told(result: dict[str, Any]) -> str:
    """The run in a few lines."""
    groups = sort(result)

    def listed(title: str, names: list[str], why: bool = False) -> list[str]:
        if not names:
            return []
        out = [f"{title}: {len(names)}"]
        for name in names:
            held, judged = tally(result["examples"][name])
            known = f"  ({result['examples'][name]['known']})" if why else ""
            out.append(f"  {name}  {held} of {judged}{known}")
        return out

    read, written, calls, cached = tokens(result)
    out = [f"Held every time: {len(groups['held'])} of {len(result['examples'])}"]
    out += listed("Did not hold every time", groups["failed"])
    out += listed("Known not to hold", groups["known"], why=True)
    out += listed("Marked as known not to hold, and now hold (take the mark away)", groups["fixed"], why=True)
    out += [f"Could not run: {name}  ({result['examples'][name]['attempts'][-1]['broken']})" for name in groups["broken"]]
    if groups["not run"]:
        out.append(f"Not run: {len(groups['not run'])}")
    out.append(
        f"{_number(read)} tokens read ({_number(cached)} of them cached), {_number(written)} written, in {_number(calls)} calls to "
        f"{result['model']} ({result['reasoning_effort']}); {result['seconds']:.0f} s"
    )
    return "\n".join(out)


def compare(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """What got better and what got worse, of the examples that both runs judged."""
    better: dict[str, tuple[str, str]] = {}
    worse: dict[str, tuple[str, str]] = {}
    same = []
    for name, found in new["examples"].items():
        (held, judged), (had, of) = tally(found), tally(old["examples"].get(name, {"attempts": []}))
        if not judged or not of:
            continue
        if held * of == had * judged:
            same.append(name)
        else:
            into = better if held * of > had * judged else worse
            into[name] = (f"{had} of {of}", f"{held} of {judged}")
    both = {*better, *worse, *same}
    was, now = tokens(old, both), tokens(new, both)
    return {
        "better": better, "worse": worse, "same": len(same),
        "read": (was[0], now[0]), "written": (was[1], now[1]),
        "only one": len(old["examples"].keys() ^ new["examples"].keys()),
    }


def told_compared(found: dict[str, Any]) -> str:
    def listed(title: str, names: dict[str, tuple[str, str]]) -> list[str]:
        return [f"{title}: {len(names)}", *(f"  {name}  {was} -> {now}" for name, (was, now) in names.items())]

    out = [*listed("Better", found["better"]), *listed("Worse", found["worse"]), f"The same: {found['same']}"]
    if found["only one"]:
        out.append(f"In only one of the two, left out: {found['only one']}")
    for what in ("read", "written"):
        was, now = found[what]
        out.append(f"Tokens {what}, in the examples of both: {_number(was)} -> {_number(now)}")
    return "\n".join(out)


def _number(value: int) -> str:
    return f"{value:,}"
