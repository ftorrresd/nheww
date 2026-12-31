"""What a relatório says: one run of the model that only reads (tools._READING_TOOLS), on the text that somebody of the casa
wrote. The program works out the period it is about, and tells it to the model.

It is the same when it comes by itself and when somebody tries it on the page. It writes nothing but that there was a run, which
counts in the limit of the day, and the tools it called; of a try, not even what they were asked."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from . import metas, previstos
from .agent import AgentResult, run_agent
from .config import Settings
from .llm import LLM, OutOfCredits
from .models import User
from .money import Period
from .pending import listed
from .prompts import RELATORIO_PROMPT, build_context
from .relatorios import Every
from .store import Store
from .text import barred, to_html
from .tools import RunState, Toolbox

PENDING_SHOWN = 10


class NothingSaid(Exception):
    """The model came to no answer."""


@dataclass(frozen=True)
class Asked:
    asks: str
    every: Every
    about: Period
    writer: User
    at: datetime  # when it comes, on the casa's clock: what "hoje" means in it
    trying: bool = False


def _part(asked: Asked, entries: int) -> str:
    about, name = asked.about, asked.writer.name
    days = f"{about.first} to {about.last}" if about.first != about.last else f"{about.first}"
    count = f"{entries} entries" if entries > 1 else "1 entry" if entries else "no entries"
    return "\n".join(
        [
            "# The relatório",
            f'It comes every {asked.every}. {name} wrote its text ("eu" in it is {name}):',
            *barred(asked.asks),
            f'Its period, unless the text names another: {days} (for get_figures, "{about.text}"). The'
            f" ledger has {count} in it.",
        ]
    )


async def tell(store: Store, settings: Settings, llm: LLM, asked: Asked) -> str:
    """-> what it says, as light HTML. Raises OutOfCredits, NothingSaid, and whatever the model's client raises."""
    run = RunState(
        thread_id=None,
        user=asked.writer,
        written_at=asked.at,
        reads_only=True,
        unkept=asked.trying,
    )
    users = await store.people()
    toolbox = Toolbox(store, settings, run, users)
    today = asked.at.date()
    pending = await store.pending_entries()
    context = build_context(
        now=asked.at,
        currency=settings.currency,
        user=None,
        users=users,
        categories=await store.list_categories(),
        notes=await store.list_notes(),
        transcript=(),
        transactions=(),
        counterparties=await store.counterparty_habits(asked.asks),
        part=_part(asked, toolbox.ahead.of(asked.about, today).recorded.entries),
        pending=listed(pending, set(), PENDING_SHOWN),
        pending_count=len(pending),
        fixos=previstos.told(store.db, today),
        metas=metas.metas(store.db, today),
        cards=toolbox.cartoes.all(),
        contas=toolbox.contas.all(),
    )
    result, error = AgentResult(text=""), None
    try:
        result = await run_agent(
            llm, RELATORIO_PROMPT, context, toolbox, max_steps=settings.max_steps
        )
        text = to_html(result.text)
        if result.exhausted or not text:
            error = "step limit reached" if result.exhausted else "nothing said"
            raise NothingSaid
        return text
    except OutOfCredits:
        error = "out of credits"
        raise
    except Exception as exc:
        error = error or type(exc).__name__
        raise
    finally:
        await store.add_run(
            None,
            steps=result.steps,
            tool_calls=toolbox.calls,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            error=error,
            relatorio=True,
        )
