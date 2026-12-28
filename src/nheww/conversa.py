"""How nheww writes in the conversa: the one interface between the engine and what people see.

What is written goes into the messages table, as one item of a sequence everyone in the casa
shares (migrations/0003_one_conversa.sql). A change to an item (a question answered, an entry
corrected) is made by the store together with whatever caused it, and takes the next number of
the same sequence; `Store.conversa` reads items by it.

`person` is whom an item is for, or who did what it tells; None when it is for everyone.
"""

from __future__ import annotations

from typing import Any, Protocol

from .store import Store


class Conversa(Protocol):
    """Every method that writes returns the new item's place in the conversa."""

    async def say(
        self,
        text: str,
        *,
        person: int | None = None,
        thread_id: int | None = None,
        reply_to: int | None = None,
        standing: str | None = None,
        notice: bool = False,
    ) -> int:
        """Something nheww says. `text` is light HTML (text.to_html). `standing` is how its
        subject stands, shown under it. A `notice` comes from the program, not from the
        assistant: it is no part of what the model reads as said."""
        ...

    async def show_entry(
        self, entry_id: int, done: str, *, person: int, thread_id: int | None = None
    ) -> int:
        """An entry of the ledger and what `person` did to it ("registrado"). It is a
        reference: people always see the entry as it is now."""
        ...

    async def ask(
        self,
        text: str,
        options: list[str],
        *,
        person: int,
        thread_id: int,
        about: int | None = None,
        show: bool = True,
        draft: dict[str, Any] | None = None,
        reply_to: int | None = None,
        standing: str | None = None,
    ) -> int:
        """A question, with the options that can be tapped. It may be `about` an entry, which
        is shown with it unless `show` is False (the item before already does), or hold up one
        that is not recorded yet, of which `draft` is what is known."""
        ...

    async def show_file(
        self,
        attachment_id: int,
        caption: str,
        *,
        person: int,
        thread_id: int,
        standing: str | None = None,
    ) -> int:
        """A file that was sent before, again. `caption` is light HTML."""
        ...

    async def working(self, person: int, on: bool) -> None:
        """nheww started (or stopped) working on what `person` sent."""
        ...


class StoredConversa:
    """The conversa of the running program."""

    def __init__(self, store: Store) -> None:
        self.store = store

    async def say(
        self,
        text: str,
        *,
        person: int | None = None,
        thread_id: int | None = None,
        reply_to: int | None = None,
        standing: str | None = None,
        notice: bool = False,
    ) -> int:
        return await self.store.add_message(
            kind="notice" if notice else "text",
            text=text,
            user_id=person,
            thread_id=thread_id,
            reply_to=reply_to,
            standing=standing,
        )

    async def show_entry(
        self, entry_id: int, done: str, *, person: int, thread_id: int | None = None
    ) -> int:
        return await self.store.add_message(
            kind="entry", transaction_id=entry_id, done=done, user_id=person, thread_id=thread_id
        )

    async def ask(
        self,
        text: str,
        options: list[str],
        *,
        person: int,
        thread_id: int,
        about: int | None = None,
        show: bool = True,
        draft: dict[str, Any] | None = None,
        reply_to: int | None = None,
        standing: str | None = None,
    ) -> int:
        return await self.store.add_question(
            thread_id,
            text,
            options,
            user_id=person,
            about=about,
            show=show,
            draft=draft,
            reply_to=reply_to,
            standing=standing,
        )

    async def show_file(
        self,
        attachment_id: int,
        caption: str,
        *,
        person: int,
        thread_id: int,
        standing: str | None = None,
    ) -> int:
        return await self.store.add_message(
            kind="file",
            attachment_id=attachment_id,
            text=caption,
            user_id=person,
            thread_id=thread_id,
            standing=standing,
        )

    async def working(self, person: int, on: bool) -> None:
        """Nobody can be watching yet: showing it comes with the live conversa (#8)."""
