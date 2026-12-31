"""The command (see __init__.py)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from nheww.config import Settings
from nheww.llm import DeepSeek
from tests.examples import results
from tests.examples.by_phone import Played
from tests.examples.cases import EXAMPLES
from tests.examples.example import Example
from tests.examples.runner import run

LAST = Path("last")


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m tests.examples",
        description="Tries the examples on the model that is configured (.env). It spends credits.",
        epilog="It ends with 0 when every example held or is known not to, 1 when one did not, "
        "and 2 when it could not run them.",
    )
    parser.add_argument("names", nargs="*", metavar="NAME", help="the examples to run (default: all)")
    parser.add_argument("--times", type=int, default=1, metavar="N", help="run each one N times")
    parser.add_argument("--jobs", type=int, default=8, metavar="N", help="conversas at the same time (8)")
    parser.add_argument("--against", nargs="?", type=Path, const=LAST, metavar="FILE", help="compare with an earlier result (default: the last one)")
    parser.add_argument("--list", action="store_true", help="list the examples and run none")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("OLD", "NEW"), help="compare two results and run none")
    args = parser.parse_args(argv)
    if args.times < 1 or args.jobs < 1:
        parser.error("--times and --jobs are at least 1")
    return args


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    connect: Callable[[Settings], Any] = DeepSeek,
    examples: Sequence[Example | Played] = EXAMPLES,
) -> int:
    args = _arguments(argv)
    if args.list:
        for example in examples:
            print(f"{example.name}\n    {example.about}" + (f"\n    Known not to hold: {example.known}" if example.known else ""))
        return 0
    try:
        if args.compare:
            old, new = (json.loads(path.read_text(encoding="utf-8")) for path in args.compare)
            print(results.told_compared(results.compare(old, new)))
            return 0
        against = results.last() if args.against == LAST else args.against
        if args.against and against is None:
            return _fail("There is no earlier result to compare with.")
        earlier = json.loads(against.read_text(encoding="utf-8")) if against else None
    except (OSError, ValueError) as exc:
        return _fail(f"Could not read the result: {exc}")
    if unknown := set(args.names) - {example.name for example in examples}:
        return _fail(f"No such example: {', '.join(sorted(unknown))}. See --list.")
    chosen = [example for example in examples if not args.names or example.name in args.names]

    if settings is None:
        try:
            settings = Settings()
        except ValidationError as exc:  # its text would quote the values
            fields = ", ".join(str(error["loc"][0]) for error in exc.errors())
            return _fail(f"Invalid configuration: {fields}. See .env.example.")
    key = settings.deepseek_api_key
    if not key:
        return _fail("DEEPSEEK_API_KEY is not set: the examples need the real model. Put it in .env.")

    def say(text: str) -> None:
        print(results.hide(text, key), flush=True)

    # The engine logs what the runner reports in its own words.
    logging.basicConfig(handlers=[logging.NullHandler()])

    async def work() -> dict[str, Any]:
        llm = connect(settings)
        try:
            return await run(
                chosen, settings, llm, times=args.times, jobs=args.jobs,
                done=lambda example, one: say(
                    f"{'could not run' if one['broken'] else 'held' if one['held'] else 'did not hold':<13} "
                    f"{example.name}  ({one['calls']} calls, {one['seconds']:.0f} s)"
                ),
            )
        finally:
            if close := getattr(llm, "close", None):
                await close()

    say(f"{len(chosen)} examples, {args.times} time(s) each, on {settings.agent_model}")
    try:
        result = asyncio.run(work())
    except KeyboardInterrupt:
        return _fail("\nInterrupted: nothing was kept.")
    result["commit"] = results.commit()
    path = results.save(result, key)

    groups = results.sort(result)
    for name in [example.name for example in chosen] if args.names else groups["failed"]:
        say("\n" + results.story(name, result["examples"][name], all_of_them=bool(args.names)))
    say("\n" + results.told(result))
    if earlier is not None:
        say(f"\nCompared with {against}:\n" + results.told_compared(results.compare(earlier, result)))
    say(f"Kept in {path}")
    if result["stopped"]:
        return _fail(f"Stopped before the end. {result['stopped']}")
    return 2 if groups["broken"] else 1 if groups["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
