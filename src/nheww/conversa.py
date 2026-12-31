"""How nheww writes in the conversa: the one interface between the engine and what people see.

What is written goes into the messages table, as one item of a sequence everyone in the casa
shares (migrations/0001_schema.sql). A change to an item (a question answered, an entry
corrected) is made by the store together with whatever caused it, and takes the next number of
the same sequence; `Store.conversa` reads items by it.

`person` is whom an item is for, or who did what it tells; None when it is for everyone.
"""

from __future__ import annotations

import html
from datetime import datetime
from typing import Any, Protocol

from .models import Opens, OutDownload, OutFixo, OutForm, OutRemoval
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
        notice: bool = False,
    ) -> int:
        """Something nheww says. `text` is light HTML (text.to_html). A `notice` comes from the
        program, not from the assistant: it is no part of what the model reads as said."""
        ...

    async def show_entry(
        self,
        entry_id: int,
        done: str,
        *,
        person: int,
        thread_id: int | None = None,
        whole: bool = True,
    ) -> int:
        """An entry of the ledger and what `person` did to it ("registrado"), or asked nheww to
        do and only a person can ("a excluir"). It is a
        reference: people always see the entry as it is now. Of a purchase in parcelas it is one
        item for all of them, or, not `whole`, for that parcela alone."""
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
        pending: int | None = None,
        told_at: datetime | None = None,
        reply_to: int | None = None,
        new_category: str | None = None,
    ) -> int:
        """A question, with the options that can be tapped. It may be `about` an entry, which
        is shown with it unless `show` is False (the item before already does).

        With a `draft` it holds up an entry that is not recorded yet: the item is the line of a new
        pending entry, of which the draft is what is known, and `told_at` when it was told. With
        `pending` it asks again about one, whose line shows this question from now on, and what
        the draft corrects; then it is an item to be seen only as a reply (`reply_to`).

        `new_category`: the name of a categoria that one of the options creates."""
        ...

    async def offer_merge(
        self, source: int, target: int, *, person: int, thread_id: int | None = None
    ) -> int:
        """The button that merges a categoria into another, for anyone to press and confirm."""
        ...

    async def offer_fixo(self, offer: OutFixo, *, person: int, thread_id: int | None = None) -> int:
        """The button that creates, changes or ends a fixo, for anyone to press."""
        ...

    async def show_change(
        self, line: str, opens: Opens, *, person: int, thread_id: int | None = None
    ) -> int:
        """What was created or changed, in a line (light HTML) that opens the form of it."""
        ...

    async def offer_removal(
        self, offer: OutRemoval, *, person: int, thread_id: int | None = None
    ) -> int:
        """The button that removes something of the casa's, for anyone to press and confirm."""
        ...

    async def show_form(self, form: OutForm, *, person: int, thread_id: int | None = None) -> int:
        """The line that opens the form of something, for what is written only there."""
        ...

    async def offer_download(
        self,
        offer: OutDownload,
        *,
        person: int,
        thread_id: int | None = None,
        reply_to: int | None = None,
    ) -> int:
        """What can be downloaded, in words, with the link that does it."""
        ...

    async def show_file(
        self,
        attachment_id: int,
        caption: str,
        *,
        person: int,
        thread_id: int,
    ) -> int:
        """A file that was sent before, again. `caption` is light HTML."""
        ...

    async def working(self, person: int, on: bool) -> None:
        """nheww started (or stopped) working on what `person` sent. It is no item of the
        conversa and is kept nowhere: when the program ends, so does this."""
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
        notice: bool = False,
    ) -> int:
        return await self.store.add_message(
            kind="notice" if notice else "text",
            text=text,
            user_id=person,
            thread_id=thread_id,
            reply_to=reply_to,
        )

    async def show_entry(
        self,
        entry_id: int,
        done: str,
        *,
        person: int,
        thread_id: int | None = None,
        whole: bool = True,
    ) -> int:
        return await self.store.add_message(
            kind="entry",
            transaction_id=entry_id,
            whole=whole,
            done=done,
            user_id=person,
            thread_id=thread_id,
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
        pending: int | None = None,
        told_at: datetime | None = None,
        reply_to: int | None = None,
        new_category: str | None = None,
    ) -> int:
        return await self.store.add_question(
            thread_id,
            text,
            options,
            user_id=person,
            about=about,
            show=show,
            draft=draft,
            pending=pending,
            told_at=told_at,
            reply_to=reply_to,
            new_category=new_category,
        )

    async def offer_merge(
        self, source: int, target: int, *, person: int, thread_id: int | None = None
    ) -> int:
        return await self.store.offer_merge(source, target, user_id=person, thread_id=thread_id)

    async def offer_fixo(self, offer: OutFixo, *, person: int, thread_id: int | None = None) -> int:
        return await self.store.offer_fixo(
            offer.what,
            offer.month,
            offer.said,
            fixo=offer.fixo,
            terms=offer.terms,
            user_id=person,
            thread_id=thread_id,
        )

    async def show_change(
        self, line: str, opens: Opens, *, person: int, thread_id: int | None = None
    ) -> int:
        return self.store.add_opening(
            line, opens, kind="notice", user_id=person, thread_id=thread_id
        )

    async def offer_removal(
        self, offer: OutRemoval, *, person: int, thread_id: int | None = None
    ) -> int:
        said = html.escape(offer.said, quote=False)
        return self.store.add_opening(
            said, offer.of, removing=True, user_id=person, thread_id=thread_id
        )

    async def show_form(self, form: OutForm, *, person: int, thread_id: int | None = None) -> int:
        said = html.escape(form.said, quote=False)
        return self.store.add_opening(said, form.of, user_id=person, thread_id=thread_id)

    async def offer_download(
        self,
        offer: OutDownload,
        *,
        person: int,
        thread_id: int | None = None,
        reply_to: int | None = None,
    ) -> int:
        return self.store.add_download(
            offer.said, offer.asked, user_id=person, thread_id=thread_id, reply_to=reply_to
        )

    async def show_file(
        self,
        attachment_id: int,
        caption: str,
        *,
        person: int,
        thread_id: int,
    ) -> int:
        return await self.store.add_message(
            kind="file",
            attachment_id=attachment_id,
            text=caption,
            user_id=person,
            thread_id=thread_id,
        )

    async def working(self, person: int, on: bool) -> None:
        self.store.news.working(person, on)
