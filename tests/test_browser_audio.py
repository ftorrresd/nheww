"""Recording audio in the app, with a simulated microphone. In a real browser, like test_browser.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import cmath
import io
import re
import wave
from array import array
from statistics import median

import pytest
from playwright.async_api import Locator, Page, expect

from nheww.models import Attachment, Inbound
from tests.helpers import FakeLLM
from tests.sounds import wav
from tests.test_browser import (  # noqa: F401
    AXE,
    COMPUTER,
    PHONE,
    SHOTS,
    bruno,
    bubbles,
    casa,
    chromium,
    dev,
    enter,
    field,
    new_page,
    playwright,
    replying,
    stored,
)
from tests.test_browser_ticks import show, status
from tests.test_files import upload
from tests.test_installed import installed, opened_again

pytestmark = pytest.mark.browser

QUIET = '{"kind": "talk"}'

# A microphone that hears `mic.speak(seconds)` at once, so that nobody waits for two minutes. The
# permission is `mic.answer`, and `mic.track` is what the browser gives.
MICROPHONE = """
window.mic = { asked: 0, open: 0, answer: async () => {} };
(navigator.mediaDevices ?? {}).getUserMedia = async () => {
    mic.asked++;
    await mic.answer();
    const { stream } = new AudioContext().createMediaStreamDestination();
    [mic.track] = stream.getAudioTracks();
    mic.open++;
    const stop = mic.track.stop.bind(mic.track);
    mic.track.stop = () => { mic.open--; stop(); };
    return stream;
};
window.AudioWorkletNode = class {
    constructor(context) {
        const { sampleRate } = context, node = new GainNode(context);
        node.port = {};
        const hear = (data) => node.port.onmessage?.({ data });
        setInterval(() => hear(new Float32Array(0)), 500);
        mic.speak = (seconds, loud = 0.3) => {
            for (let left = Math.round(seconds * sampleRate); left > 0; left -= 4096) {
                hear(new Float32Array(Math.min(left, 4096)).map((_, n) => loud * Math.sin(n / 9)));
            }
        };
        return node;
    }
};
"""


@pytest.fixture
async def llm(casa) -> FakeLLM:
    casa.llm = FakeLLM()
    casa.llm.routes = [QUIET] * 20
    casa.llm.transcript = "pega pão na volta"
    await casa.restart()
    return casa.llm


async def with_microphone(new_page, **options) -> Page:
    page = await new_page(**options)
    await page.context.add_init_script(MICROPHONE)
    await page.reload()
    await enter(page)
    return page


def microphone(page: Page) -> Locator:
    return page.get_by_role("button", name="Gravar um áudio")


def send(page: Page) -> Locator:
    return page.get_by_role("button", name="Enviar áudio")


def cancel(page: Page) -> Locator:
    return page.get_by_role("button", name="Cancelar")


def clock(page: Page) -> Locator:
    return page.get_by_role("timer", name="Tempo gravado")


async def speak(page: Page, seconds: float, loud: float = 0.3) -> None:
    await expect(clock(page)).to_be_visible()
    await page.evaluate("([seconds, loud]) => mic.speak(seconds, loud)", [seconds, loud])


async def finger(page: Page):
    """A finger on the microphone. -> what moves it by so much, and what lifts it."""
    box = await microphone(page).bounding_box()
    x, y = box["x"] + 24, box["y"] + 24
    touches = await page.context.new_cdp_session(page)

    async def touch(kind: str, dx: float = 0, dy: float = 0) -> None:
        points = [] if kind == "touchEnd" else [{"x": x + dx, "y": y + dy}]
        await touches.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

    async def move(dx: float, dy: float) -> None:
        for part in (0.3, 0.6, 1):
            await touch("touchMove", dx * part, dy * part)

    await touch("touchStart")
    return move, lambda: touch("touchEnd")


async def hold(page: Page) -> None:
    """Longer than a tap."""
    await page.wait_for_timeout(330)


async def test_holding_records_and_letting_go_sends(casa, llm, bruno, new_page):
    page = await with_microphone(new_page)
    assert await page.evaluate("mic.asked") == 0
    _, lift = await finger(page)
    await speak(page, 7.2)
    await expect(clock(page)).to_have_text("0:07")
    await expect(page.get_by_text("Deslize para cancelar")).to_be_visible()
    await hold(page)
    await lift()
    await expect(bubbles(page)).to_have_text(["pega pão na volta"])
    await expect(page.get_by_role("img", name="Áudio transcrito")).to_be_visible()
    await expect(clock(page)).to_have_count(0)
    await expect(microphone(page)).to_be_visible()
    assert await page.evaluate("mic.open") == 0  # its light is off
    [heard] = llm.audio
    with wave.open(io.BytesIO(heard)) as file:
        assert (file.getframerate(), file.getnchannels(), file.getsampwidth()) == (16000, 1, 2)
        assert abs(file.getnframes() / 16000 - 7.2) < 0.01
    [item] = (await bruno.get("/api/conversa")).json()["items"]
    assert (item["author"]["name"], item["text"]) == ("Ana", "pega pão na volta")


async def test_sliding_to_the_side_cancels_and_a_little_does_not(casa, llm, new_page):
    page = await with_microphone(new_page)
    move, lift = await finger(page)
    await speak(page, 3)
    await move(-50, 0)
    await expect(clock(page)).to_be_visible()
    await move(-120, 0)
    await expect(clock(page)).to_have_count(0)
    await lift()
    await expect(field(page)).to_be_visible()
    assert await page.evaluate("mic.open") == 0
    # The next one is another one.
    _, lift = await finger(page)
    await speak(page, 2)
    await hold(page)
    await lift()
    await expect(bubbles(page)).to_have_count(1)
    assert [len(a) for a in llm.audio] == [44 + 2 * 32000]


async def test_sliding_up_goes_on_without_the_finger_which_sends_nothing_when_lifted(casa, llm, new_page):
    page = await with_microphone(new_page)
    move, lift = await finger(page)
    await speak(page, 2)
    await move(0, -90)
    await expect(send(page)).to_be_visible()
    await move(0, 0)  # back over the button, which sends now
    await hold(page)
    await lift()
    await speak(page, 3.3)
    await expect(clock(page)).to_have_text("0:05")
    await send(page).tap()
    await expect(bubbles(page)).to_have_count(1)


async def test_with_taps(casa, llm, new_page):
    page = await with_microphone(new_page)
    await microphone(page).tap()
    await speak(page, 4)
    await cancel(page).tap()
    await expect(clock(page)).to_have_count(0)
    assert await page.evaluate("mic.open") == 0
    await microphone(page).tap()
    await speak(page, 5)
    await expect(send(page)).to_be_visible()
    await send(page).tap()
    await expect(bubbles(page)).to_have_count(1)
    assert [len(a) for a in llm.audio] == [44 + 5 * 32000]


async def test_with_the_keyboard(casa, llm, new_page):
    page = await with_microphone(new_page, **COMPUTER)
    await microphone(page).focus()
    await page.keyboard.press("Enter")
    await speak(page, 3)
    await expect(page.locator(".recording-said")).to_have_text("Gravando.")
    await expect(send(page)).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(clock(page)).to_have_count(0)
    await expect(microphone(page)).to_be_focused()
    # A key that stays down repeats: it does not send what it has just begun.
    await page.keyboard.down("Enter")
    await speak(page, 3)
    await page.keyboard.down("Enter")
    await expect(clock(page)).to_be_visible()
    await page.keyboard.up("Enter")
    await page.keyboard.press("Tab")
    await page.keyboard.press("Shift+Tab")
    await page.keyboard.press("Shift+Tab")
    await expect(cancel(page)).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(microphone(page)).to_be_focused()
    await page.keyboard.press("Space")
    await speak(page, 2)
    await page.keyboard.press("Space")
    await expect(bubbles(page)).to_have_count(1)


async def test_the_microphone_gives_its_place_to_the_send_button(casa, new_page):
    page = await with_microphone(new_page)
    await expect(microphone(page)).to_be_visible()
    await field(page).fill("oi")
    await expect(microphone(page)).to_have_count(0)
    await page.get_by_role("button", name="Enviar").click()
    await expect(microphone(page)).to_be_visible()


async def test_a_refused_microphone_is_explained_and_can_be_tried_again(casa, llm, new_page):
    page = await with_microphone(new_page, **COMPUTER)
    await page.evaluate("void (mic.answer = async () => { throw new DOMException('', 'NotAllowedError'); })")
    await microphone(page).click()
    await expect(page.get_by_role("alert")).to_contain_text("Para permitir, clique no ícone ao lado do endereço")
    await expect(field(page)).to_be_visible()
    await field(page).fill("então escrevo")
    await expect(page.get_by_role("alert")).to_have_count(0)
    await page.get_by_role("button", name="Enviar").click()
    await page.evaluate("void (mic.answer = async () => {})")
    await microphone(page).click()
    await speak(page, 2)
    await send(page).click()
    await expect(bubbles(page)).to_have_count(2)


async def test_a_finger_that_was_lifted_while_the_browser_asked_records_nothing(casa, new_page):
    page = await with_microphone(new_page)
    await page.evaluate("void (mic.answer = () => new Promise((done) => { mic.allow = done; }))")
    _, lift = await finger(page)
    await hold(page)
    await lift()
    await page.evaluate("mic.allow()")
    await expect(page.get_by_role("alert")).to_contain_text("o microfone está liberado")
    await expect(clock(page)).to_have_count(0)
    assert await page.evaluate("mic.open") == 0
    # After a tap it goes on: nobody has to hold anything.
    await microphone(page).tap()
    await expect(page.get_by_text("Ligando o microfone…")).to_be_visible()
    await page.evaluate("mic.allow()")
    await expect(clock(page)).to_be_visible()


async def test_it_warns_and_stops_by_itself_at_two_minutes(casa, llm, new_page):
    page = await with_microphone(new_page)
    await microphone(page).tap()
    await speak(page, 100)
    await expect(page.get_by_text("Faltam")).to_have_count(0)
    await speak(page, 6)
    await expect(page.get_by_text("Faltam 14 s", exact=True)).to_be_visible()
    await expect(page.locator(".recording-said")).to_have_text("Faltam 15 segundos.")
    await speak(page, 30)
    await expect(page.get_by_role("alert")).to_contain_text("chegou a 2 minutos")
    assert await page.evaluate("mic.open") == 0
    assert llm.audio == []  # the person decides
    await send(page).tap()
    await expect(bubbles(page)).to_have_count(1)
    assert [len(a) for a in llm.audio] == [44 + int(119.5 * 32000)]


async def test_a_finger_that_still_holds_at_two_minutes_sends_when_lifted(casa, llm, new_page):
    page = await with_microphone(new_page)
    _, lift = await finger(page)
    await speak(page, 125)
    await expect(page.get_by_role("alert")).to_contain_text("Solte para enviar")
    assert llm.audio == []
    await hold(page)
    await lift()
    await expect(bubbles(page)).to_have_count(1)


@pytest.mark.parametrize("how", ["the app is left", "a call takes the microphone", "the Painel is opened"])
async def test_what_was_recorded_when_it_stops_by_itself_waits_for_the_person(casa, llm, new_page, how):
    page = await with_microphone(new_page)
    await microphone(page).tap()
    await speak(page, 4)
    if how == "the app is left":
        await show(page, "hidden")
        await show(page, "visible")
    elif how == "the Painel is opened":
        await page.evaluate("location.hash = '#/painel'")
        await expect(page.get_by_role("heading", name="Conversa")).to_have_count(0)
        await page.go_back()
    else:
        await page.evaluate("mic.track.dispatchEvent(new Event('mute'))")
    await expect(page.get_by_role("alert")).to_contain_text("A gravação parou")
    assert await page.evaluate("mic.open") == 0 and llm.audio == []
    await expect(page.get_by_role("button", name="Descartar")).to_be_visible()
    await send(page).tap()
    await expect(bubbles(page)).to_have_count(1)


async def test_a_slip_and_a_microphone_that_hears_nothing_send_nothing(casa, llm, new_page):
    page = await with_microphone(new_page)
    _, lift = await finger(page)
    await speak(page, 0.2)
    await hold(page)
    await lift()
    await expect(page.get_by_role("alert")).to_contain_text("Segure o botão enquanto fala")
    await microphone(page).tap()
    await speak(page, 3, loud=0)
    await send(page).tap()
    await expect(page.get_by_role("alert")).to_contain_text("não captou nenhum som")
    await expect(page.locator(".message")).to_have_count(0)


async def test_without_a_connection_it_waits_survives_closing_the_app_and_is_sent_once(casa, llm, bruno, new_page):
    page = await with_microphone(new_page)
    await installed(page)
    await page.context.set_offline(True)
    await microphone(page).tap()
    await speak(page, 65)
    await send(page).tap()
    await expect(page.get_by_text("Áudio, 1:05")).to_be_visible()
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_be_visible()
    await stored(page)
    page = await opened_again(page)
    await expect(page.get_by_text("Áudio, 1:05")).to_be_visible()
    # It records without internet after being closed, too.
    await microphone(page).tap()
    await expect(clock(page)).to_be_visible()
    await cancel(page).tap()

    lost = 0

    async def lose_the_first(route):
        nonlocal lost
        lost += route.request.method == "POST"
        if route.request.method == "POST" and lost == 1:
            await route.fetch()
            await casa.engine.idle()  # by now it was transcribed, and erased
            return await route.abort()
        await route.continue_()

    await page.route("**/api/conversa", lose_the_first)
    await page.context.set_offline(False)
    await expect(bubbles(page)).to_have_text(["pega pão na volta"], timeout=15_000)
    await expect(page.get_by_role("img", name="Esperando para enviar")).to_have_count(0)
    assert len((await bruno.get("/api/conversa")).json()["items"]) == 1
    assert len(llm.audio) == 1 and list(casa.files.folder.iterdir()) == []


async def test_what_becomes_of_an_audio_is_seen_and_said(casa, llm, bruno, new_page):
    page = await with_microphone(new_page)
    name = (await upload(bruno, wav(12))).json()["file"]
    await casa.store.receive(Inbound(2, key="message-1", attachments=[Attachment("voice", name, duration=12)]))
    row, log = page.locator(".message"), page.get_by_role("log")
    await expect(row).to_contain_text("Áudio, 0:12Transcrevendo…")
    await expect(log).to_have_text("Bruno: Áudio, 0:12. Transcrevendo…")
    llm.perception_error = RuntimeError("503")
    await casa.engine.drain()
    await expect(row).to_contain_text("Vou tentar de novo")
    await expect(log).to_have_text("Bruno: Áudio, 0:12. Transcrevendo…")
    casa.pass_time(minutes=2)
    llm.perception_error = None
    await casa.engine.drain()
    await expect(bubbles(page)).to_have_text(["pega pão na volta"])
    await expect(log).to_have_text("Bruno: pega pão na volta")
    # Quoted and answered like what was written.
    await page.get_by_role("button", name="Responder a Bruno: pega pão na volta").focus()
    await page.keyboard.press("Enter")
    await expect(replying(page)).to_contain_text("pega pão na volta")
    await page.evaluate("document.activeElement.blur()")
    llm.transcript = ""
    await microphone(page).tap()
    await speak(page, 2)
    await send(page).tap()
    mine = page.locator(".message.mine")
    await expect(mine).to_contain_text("Não deu para entender este áudio.")
    await expect(mine.locator(".quote")).to_contain_text("pega pão na volta")
    await expect(page.locator(".message").last).to_contain_text("⚠️ Não entendi nada neste áudio. Grave de novo")


async def test_the_others_see_who_is_recording(casa, llm, bruno, new_page):
    page = await with_microphone(new_page)
    await bruno.post("/api/conversa/doing", json={"what": "recording"})
    await expect(status(page).first).to_have_text("Bruno está gravando áudio…")
    async with page.expect_request("**/api/conversa/doing") as told:
        await microphone(page).tap()
        await speak(page, 1)
    assert (await told.value).post_data_json == {"what": "recording"}


async def test_what_a_real_microphone_hears_arrives_as_it_sounded(casa, llm, new_page):
    """Through the browser's own audio, with nothing simulated but the voice: a tone of 440 Hz, and one of
    15,000 Hz, which 16,000 samples a second cannot have and which would come back as 1,000 Hz."""
    page = await new_page()
    await page.add_init_script("""
        navigator.mediaDevices.getUserMedia = async () => {
            const context = new AudioContext(), out = context.createMediaStreamDestination();
            for (const tone of [440, 15000]) {
                const voice = new OscillatorNode(context, { frequency: tone }), loud = new GainNode(context, { gain: 0.3 });
                voice.connect(loud).connect(out);
                voice.start();
            }
            return out.stream;
        };""")
    await page.reload()
    await enter(page)
    await microphone(page).tap()
    await expect(clock(page)).to_have_text(re.compile("0:0[1-9]"))
    await send(page).tap()
    await expect(bubbles(page)).to_have_count(1)
    with wave.open(io.BytesIO(llm.audio[0])) as file:
        samples = array("h", file.readframes(file.getnframes()))[4000:12000]  # half a second

    def loudness(tone: int) -> float:
        """In most of its parts of 50 ms: a busy computer drops some samples of a live sound."""
        turns = [cmath.exp(-2j * cmath.pi * tone * n / 16000) / 400 / 32767 for n in range(800)]
        parts = [samples[at : at + 800] for at in range(0, len(samples), 800)]
        return median(abs(sum(s * turn for s, turn in zip(part, turns, strict=True))) for part in parts)

    assert 0.28 < loudness(440) < 0.32 and loudness(1000) < 0.005


# --- how it looks ---------------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["light", "dim", "dark"])
@pytest.mark.parametrize("screen", [PHONE, COMPUTER], ids=["phone", "computer"])
async def test_recording_is_accessible(casa, llm, bruno, new_page, screen, scheme):
    page = await with_microphone(new_page, **screen, color_scheme=scheme)
    for number, (seconds, heard) in enumerate([(12, "gastei 32 na padaria, no débito"), (4, None), (9, ""), (75, "later")]):
        name = (await upload(bruno, wav(seconds))).json()["file"]
        person = 1 + number % 2
        place = (await casa.store.receive(Inbound(person, key=f"message-{number}", attachments=[Attachment("voice", name, duration=seconds)]))).message_id
        if heard is not None:
            await casa.store.heard(place, "later" if heard == "later" else "heard" if heard else "nothing", heard if heard != "later" else None)
    await expect(page.locator(".message")).to_have_count(4)

    async def check(name: str) -> None:
        await page.evaluate(AXE.read_text(encoding="utf-8"))
        found = await page.evaluate("axe.run()")
        assert [(v["id"], [n["html"] for n in v["nodes"]]) for v in found["violations"]] == [], name
        small = "[...document.querySelectorAll('a:not(.text a), button, textarea')].filter(e => e.offsetParent && e.offsetHeight < 44).map(e => e.outerHTML)"
        assert await page.evaluate(small) == []
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/audio-{name}-{'phone' if screen is PHONE else 'computer'}-{scheme}.png")
        await page.set_viewport_size({"width": 320, "height": 568})
        assert await page.evaluate("document.documentElement.scrollWidth") == 320, name
        await page.set_viewport_size(screen["viewport"])
        if screen is COMPUTER:  # the Painel comes back beside the conversa, and moves the microphone
            await expect(page.get_by_role("region", name="Painel")).to_be_visible()

    await check("messages")
    box = await microphone(page).bounding_box()
    await page.mouse.move(box["x"] + 24, box["y"] + 24)
    await page.mouse.down()
    await speak(page, 7)
    await page.mouse.move(box["x"], box["y"] + 20)
    await check("holding")
    await page.mouse.move(box["x"], box["y"] - 80)
    await expect(send(page)).to_be_visible()
    await page.mouse.up()
    await expect(cancel(page)).to_be_visible()
    await check("hands-free")
    await speak(page, 100)
    await expect(page.get_by_text("Faltam 13 s")).to_be_visible()
    await check("warning")
    await speak(page, 20)
    await expect(page.get_by_role("alert")).to_be_visible()
    await check("stopped")
    await page.get_by_role("button", name="Descartar").click()
    await page.evaluate("void (mic.answer = async () => { throw new DOMException('', 'NotAllowedError'); })")
    await microphone(page).click()
    await expect(page.get_by_role("alert")).to_contain_text("Para permitir")
    await check("refused")
