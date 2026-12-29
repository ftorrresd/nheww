"""The atalho of an iPhone in "Sua conta". In a real browser, like test_browser.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from tests.phones import IPHONE
from tests.test_atalho import SHORTCUTS, form
from tests.test_browser import (  # noqa: F401
    COMPUTER,
    PHONE,
    accessible,
    casa,
    chromium,
    dev,
    enter,
    go,
    new_page,
    playwright,
)
from tests.test_browser_notifications import able, allowed
from tests.test_installed import hide

pytestmark = pytest.mark.browser
SHOTS = os.environ.get("NHEWW_SHOTS")  # a folder, to look at the pages
SAFARI = {**PHONE, "user_agent": IPHONE}
IPAD = {"viewport": {"width": 1024, "height": 768}, "has_touch": True, "user_agent": IPHONE.replace("iPhone; CPU iPhone OS 18_7 like Mac OS X", "Macintosh; Intel Mac OS X 10_15_7")}


async def shot(page: Page, name: str) -> None:
    """The whole section, however long it is."""
    if SHOTS:
        size = page.viewport_size
        await page.set_viewport_size({"width": size["width"], "height": 2400})
        await section(page).screenshot(path=Path(SHOTS) / f"{name}.png")
        await page.set_viewport_size(size)


def section(page: Page):
    return page.locator("section", has=page.get_by_role("heading", name="Atalho do iPhone"))


async def account(page: Page) -> None:
    await go(page, "Sua conta")
    await expect(page.get_by_role("heading", name="Aparelhos conectados")).to_be_visible()


async def share(casa, code: str, text: str = "cafe") -> str:
    phone = casa.phone(SHORTCUTS, authorization=code)
    del phone.headers["origin"]
    return (await phone.post("/atalho", **form(b"Pix de 45,00 para Sabor Mineiro", text, "pix.txt"))).text


async def test_a_person_makes_a_code_copies_it_and_sends_with_it(casa, new_page):
    page = await new_page(**SAFARI, permissions=["clipboard-read", "clipboard-write"])
    await enter(page)
    await account(page)
    here = section(page)
    await here.get_by_role("button", name="Criar código").click()
    code = await here.locator("code").nth(2).inner_text()
    for what, text in (("endereço", f"{casa.site}/atalho"), ("chave", "Authorization"), ("código", code)):
        button = here.get_by_role("button", name=f"Copiar {what}")
        await button.click()
        await expect(button).to_have_text("Copiado")
        assert await page.evaluate("navigator.clipboard.readText()") == text
    assert len(await here.get_by_role("listitem").all()) > 5
    assert await share(casa, code) == "Recebido"

    # The code is shown that one time.
    await go(page, "Conversa")
    await expect(page.get_by_role("link", name="pix.txt")).to_be_visible()
    await account(page)
    await expect(here).to_contain_text("Último uso em")
    assert code not in await page.content()


async def test_another_code_takes_the_place_of_the_one_before_after_a_question(casa, new_page):
    page = await new_page(**SAFARI)
    await enter(page)
    await account(page)
    here = section(page)
    await here.get_by_role("button", name="Criar código").click()
    first = await here.locator("code").nth(2).inner_text()
    await here.get_by_role("button", name="Já montei o atalho").click()
    another = here.get_by_role("button", name="Criar outro código")
    await another.click()
    await expect(here.get_by_role("button", name="Cancelar")).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(another).to_be_focused()
    assert await share(casa, first) == "Recebido"
    await another.click()
    await expect(here.get_by_role("alertdialog")).to_contain_text("O código de agora deixa de valer")
    await here.get_by_role("button", name="Criar outro", exact=True).click()
    await expect(here.locator("code").nth(2)).not_to_have_text(first)
    assert "não vale mais" in await share(casa, first)
    assert await share(casa, await here.locator("code").nth(2).inner_text(), "outro") == "Recebido"
    await expect(here).to_contain_text("troque só o código")


async def test_every_device_of_the_person_shows_it_and_turns_it_off(casa, new_page):
    iphone, computer = await new_page(**SAFARI), await new_page(**COMPUTER)
    await enter(iphone)
    await enter(computer)
    await account(computer)
    await expect(section(computer)).to_have_count(0)  # nothing to do here without an iPhone
    await account(iphone)
    await section(iphone).get_by_role("button", name="Criar código").click()
    code = await section(iphone).locator("code").nth(2).inner_text()

    await computer.reload()
    here = section(computer)
    await expect(here).to_contain_text("ainda não usado")
    await expect(here.get_by_role("button", name="Criar")).to_have_count(0)
    off = here.get_by_role("button", name="Desativar atalho")
    await off.click()
    await expect(here.get_by_role("button", name="Cancelar")).to_be_focused()
    await here.get_by_role("button", name="Cancelar").click()
    await expect(off).to_be_focused()
    await off.click()
    await here.get_by_role("button", name="Desativar", exact=True).click()
    await expect(here).to_contain_text("Atalho desativado. O código dele não vale mais.")
    assert "não vale mais" in await share(casa, code)
    await computer.reload()
    await expect(computer.get_by_role("heading", name="Aparelhos conectados")).to_be_visible()
    await expect(here).to_have_count(0)


async def test_an_ipad_has_it_too(casa, new_page):
    page = await new_page(**IPAD)
    await page.add_init_script("Object.defineProperty(navigator, 'maxTouchPoints', { get: () => 5 })")
    await page.reload()
    await enter(page)
    await account(page)
    await expect(section(page).get_by_role("button", name="Criar código")).to_be_visible()


async def test_a_code_that_cannot_be_copied_or_made_is_said_so(casa, new_page):
    page = await new_page(**SAFARI)
    await page.add_init_script("navigator.clipboard.writeText = () => Promise.reject(new Error())")
    await page.reload()
    await enter(page)
    await account(page)
    here = section(page)
    await expect(here.get_by_role("button", name="Criar código")).to_be_visible()
    await page.context.set_offline(True)
    await here.get_by_role("button", name="Criar código").click()
    await expect(here.get_by_role("alert")).to_contain_text("Veja se você está com internet")
    await page.context.set_offline(False)
    await here.get_by_role("button", name="Criar código").click()
    await here.get_by_role("button", name="Copiar código").click()
    await expect(here).to_contain_text("Não deu para copiar. Segure o texto e toque em Copiar.")
    assert await page.evaluate("getSelection().toString()") == await here.locator("code").nth(2).inner_text()


async def test_the_steps_are_those_of_the_guide(casa, new_page):
    guide = Path(__file__).parents[1] / "docs" / "INSTALAR.md"
    if not guide.exists():
        pytest.skip("needs the repository")
    steps = guide.read_text(encoding="utf-8").split("#### Montar o atalho")[1].split("**Não passe")[0].split("São estes os passos:")[1]
    page = await new_page(**SAFARI)
    await enter(page)
    await account(page)
    await section(page).get_by_role("button", name="Criar código").click()
    names = section(page).locator(".steps strong:not(.copied strong)")
    await expect(names).to_have_text(re.findall(r"\*\*(.+?)\*\*", " ".join(steps.split())))
    await expect(section(page).locator(".steps > li")).to_have_count(len(re.findall(r"^\d+\.", steps, re.MULTILINE)))


async def test_the_steps_can_be_seen_again_without_another_code(casa, new_page):
    page = await new_page(**SAFARI, permissions=["clipboard-read", "clipboard-write"])
    await enter(page)
    await account(page)
    here = section(page)
    await here.get_by_role("button", name="Criar código").click()
    code = await here.locator("code").nth(2).inner_text()
    steps = await here.locator(".steps > li").count()
    await here.get_by_role("button", name="Já montei o atalho").click()
    see = here.get_by_role("button", name="Ver os passos")
    await expect(see).to_have_attribute("aria-expanded", "false")
    await see.click()
    await expect(here.locator(".steps > li")).to_have_count(steps)
    await expect(here.locator("code")).to_have_text([f"{casa.site}/atalho", "Authorization"])
    await expect(here).to_contain_text("Se já está no atalho, deixe como está. Se você ainda não colou, toque em Criar outro código.")
    assert code not in await page.content()
    await here.get_by_role("button", name="Esconder os passos").click()
    await expect(here.locator(".steps")).to_have_count(0)
    await expect(here.get_by_role("button", name="Ver os passos")).to_be_focused()
    assert await share(casa, code) == "Recebido"  # it is the same one


# --- notifications, before the code (#71) ---------------------------------------------------------


async def on_the_home_screen(casa, page: Page, answer: str = "granted", *, blocked: bool = False):
    """The section, in the app that is installed on an iPhone. -> what it is notified of."""
    await page.context.add_init_script("Object.defineProperty(navigator, 'standalone', { get: () => true })")
    if blocked:
        await page.evaluate("localStorage.setItem('fake-permission', 'denied')")
    browser = await able(casa, page, answer)
    await enter(page)
    await account(page)
    await expect(section(page).get_by_role("button", name="Criar código")).to_be_visible()
    return browser


async def test_notifications_are_offered_before_the_code_and_then_tell_what_came_of_a_file(casa, new_page):
    page = await new_page(**SAFARI)
    browser = await on_the_home_screen(casa, page)
    here = section(page)
    await here.get_by_role("button", name="Ativar notificações").click()
    await expect(here.locator(".notify")).to_have_text("Pronto. Este aparelho vai avisar o que foi registrado de cada arquivo.")
    await expect(here.locator(".notify")).to_be_focused()
    await expect(page.get_by_role("button", name="Desativar neste aparelho")).to_be_visible()
    await casa.notifications.idle()
    assert len(browser.told) == 1
    # They are on: at the next opening there is nothing to offer.
    await page.reload()
    await expect(here.get_by_role("button", name="Criar código")).to_be_visible()
    await expect(here.locator(".notify")).to_have_count(0)


async def test_the_code_is_made_without_notifications_too(casa, new_page):
    page = await new_page(**SAFARI)
    await on_the_home_screen(casa, page)
    await section(page).get_by_role("button", name="Criar código").click()
    await expect(section(page).locator("code")).to_have_count(3)
    assert casa.db.value("SELECT count(*) FROM push_subscriptions") == 0


async def test_they_are_offered_before_another_code_too(casa, new_page):
    page = await new_page(**SAFARI)
    await on_the_home_screen(casa, page)
    here = section(page)
    await here.get_by_role("button", name="Criar código").click()
    await here.get_by_role("button", name="Já montei o atalho").click()
    await expect(here.get_by_role("button", name="Criar outro código")).to_be_visible()
    await here.get_by_role("button", name="Ativar notificações").click()
    await expect(here.locator(".notify")).to_contain_text("Pronto.")
    await page.reload()
    await expect(here.get_by_role("button", name="Criar outro código")).to_be_visible()
    await expect(here.locator(".notify")).to_have_count(0)


async def test_whoever_blocked_them_reads_how_to_allow_them(casa, new_page):
    page = await new_page(**SAFARI)
    await on_the_home_screen(casa, page, "denied")
    here = section(page)
    await here.get_by_role("button", name="Ativar notificações").click()
    await expect(here).to_contain_text("As notificações estão bloqueadas neste aparelho.")
    await expect(here.get_by_role("listitem")).to_have_count(3)
    await expect(here.get_by_role("button", name="Criar código")).to_be_visible()
    await allowed(page)
    await hide(page, True)
    await hide(page, False)
    await expect(here.locator(".notify")).to_contain_text("Pronto.")


async def test_in_safari_it_says_that_the_app_has_to_be_installed_first(casa, new_page):
    page = await new_page(**SAFARI)
    await enter(page)
    await account(page)
    await expect(section(page)).to_contain_text("é preciso instalar o nheww na Tela de Início")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
@pytest.mark.parametrize("blocked", [False, True], ids=["off", "blocked"])
async def test_how_the_offer_looks_and_that_it_is_accessible(casa, new_page, screen, scheme, blocked):
    page = await new_page(**{**screen, "user_agent": IPHONE}, color_scheme=scheme)
    await on_the_home_screen(casa, page, blocked=blocked)
    of = f"{'blocked' if blocked else 'off'}-{'phone' if screen is PHONE else 'computer'}-{scheme}"
    await accessible(page, "Sua conta", screen, scheme)
    await shot(page, f"notify-{of}")
    await section(page).get_by_role("button", name="Criar código").click()
    await section(page).get_by_role("button", name="Já montei o atalho").click()
    await expect(section(page).get_by_role("button", name="Criar outro código")).to_be_visible()
    await accessible(page, "Sua conta", screen, scheme)
    await shot(page, f"another-{of}")
    await section(page).get_by_role("button", name="Ver os passos").click()
    await accessible(page, "Sua conta", screen, scheme)
    await shot(page, f"again-{of}")
    if not blocked:
        await section(page).get_by_role("button", name="Ativar notificações").click()
        await expect(section(page)).to_contain_text("Pronto.")
        await shot(page, f"notify-on-{of}")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_how_it_looks_and_that_it_is_accessible(casa, new_page, screen, scheme):
    of = f"{'phone' if screen is PHONE else 'computer'}-{scheme}"
    page = await new_page(**{**screen, "user_agent": IPHONE}, color_scheme=scheme)
    await enter(page)
    await account(page)
    here = section(page)
    await expect(here.get_by_role("button", name="Criar código")).to_be_visible()
    await shot(page, f"none-{of}")
    await here.get_by_role("button", name="Criar código").click()
    await expect(here.locator("code")).to_have_count(3)
    await accessible(page, "Sua conta", screen, scheme)
    await shot(page, f"code-{of}")
    if SHOTS:
        await page.screenshot(path=Path(SHOTS) / f"screen-{of}.png")
    await share(casa, await here.locator("code").nth(2).inner_text())
    await page.reload()
    await expect(here).to_contain_text("Último uso em")
    await shot(page, f"used-{of}")
    await here.get_by_role("button", name="Desativar atalho").click()
    await accessible(page, "Sua conta", screen, scheme)
    await shot(page, f"asking-{of}")
