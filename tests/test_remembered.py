"""What nheww was asked to remember, seen and taken back in the app: over HTTP, and in a real browser."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest
from playwright.async_api import expect

from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    accessible,
    bruno,
    casa,
    chromium,
    dev,
    enter,
    go,
    new_page,
    playwright,
)

pytestmark = pytest.mark.browser


async def notes(phone) -> list[tuple[str, str | None]]:
    return [(one["text"], one["by"]) for one in (await phone.get("/api/notes")).json()["notes"]]


async def test_anyone_takes_back_what_nheww_was_asked_to_remember(casa, bruno):
    assert await notes(bruno) == []
    first = await casa.store.add_note("Mercado é sempre no crédito", 1)
    await casa.store.add_note("O aluguel vence dia 5", 2)
    assert await notes(bruno) == [("O aluguel vence dia 5", "Bruno"), ("Mercado é sempre no crédito", "Ana")]
    assert (await bruno.delete(f"/api/notes/{first}")).status_code == 204
    assert [one["text"] for one in await casa.store.list_notes()] == ["O aluguel vence dia 5"]
    gone = await bruno.delete(f"/api/notes/{first}")
    assert gone.status_code == 404 and gone.json()["error"] == "Isso já foi apagado."


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_it_is_in_the_account_and_goes_after_a_question(casa, new_page, screen, scheme):
    await casa.store.add_note("Mercado é sempre no crédito da Ana, menos a feira de sábado, que é no Pix", 1)
    await casa.store.add_note("O aluguel vence dia 5", 1)
    page = await new_page(**screen, color_scheme=scheme)
    await enter(page)
    await go(page, "Sua conta")
    kept = page.get_by_role("list", name="Memórias").get_by_role("listitem")
    await expect(kept).to_have_count(2)
    await expect(kept.first).to_contain_text("O aluguel vence dia 5")
    await expect(kept.first).to_contain_text("Ana pediu em")
    await kept.first.get_by_role("button", name="Apagar: O aluguel vence dia 5").click()
    question = page.get_by_role("alertdialog", name="Apagar esta memória?")
    await expect(question.get_by_role("button", name="Cancelar")).to_be_focused()
    await accessible(page, "Sua conta", screen, scheme)
    await question.get_by_role("button", name="Cancelar").click()
    await expect(kept.first.get_by_role("button")).to_be_focused()
    await kept.first.get_by_role("button").click()
    await question.get_by_role("button", name="Apagar", exact=True).click()
    await expect(kept).to_have_count(1)
    await expect(page.get_by_text("Memória apagada. O nheww não lembra mais disso.")).to_be_visible()
    await kept.first.get_by_role("button").click()
    await question.get_by_role("button", name="Apagar", exact=True).click()
    await expect(page.get_by_text("Nada por enquanto.")).to_be_visible()
    assert await casa.store.list_notes() == []
