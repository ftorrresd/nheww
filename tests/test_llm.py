"""The DeepSeek client, checked against the wire format DeepSeek documents (no network)."""

from __future__ import annotations

import base64
import json

import httpx
import httpx2
import pytest

from nheww.llm import DeepSeek, OutOfCredits, Unacceptable


def chat_reply(message: dict, finish_reason: str = "stop") -> dict:
    return {
        "id": "x", "object": "chat.completion", "created": 1, "model": "deepseek-flash",
        "choices": [{"index": 0, "finish_reason": finish_reason, "message": message}],
        "usage": {"prompt_tokens": 321, "completion_tokens": 45, "total_tokens": 366},
    }


@pytest.fixture
def wire():
    """Captures requests and answers with whatever the test queued."""

    class Wire:
        def __init__(self) -> None:
            self.requests: list[httpx2.Request] = []
            self.replies: list[dict] = []

        def handle(self, request: httpx2.Request) -> httpx2.Response:
            self.requests.append(request)
            return httpx2.Response(200, json=self.replies.pop(0))

        @property
        def body(self) -> dict:
            return json.loads(self.requests[-1].content)

    return Wire()


@pytest.fixture
async def client(settings, wire):
    deepseek = DeepSeek(settings, chat_http=httpx2.AsyncClient(transport=httpx2.MockTransport(wire.handle)))
    yield deepseek
    await deepseek.close()


async def test_chat_sends_thinking_settings_and_tools(client, wire):
    wire.replies.append(chat_reply({"role": "assistant", "content": "Anotei!"}))
    tools = [{"type": "function", "function": {"name": "t", "description": "d", "parameters": {"type": "object", "properties": {}}}}]
    turn = await client.chat([{"role": "user", "content": "oi"}], tools)

    request = wire.requests[-1]
    assert str(request.url) == "https://api.deepseek.com/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-test"
    assert wire.body["model"] == "deepseek-flash"
    assert wire.body["thinking"] == {"type": "enabled"} and wire.body["reasoning_effort"] == "high"
    assert wire.body["tools"] == tools
    assert (turn.content, turn.tool_calls, turn.prompt_tokens, turn.completion_tokens) == ("Anotei!", [], 321, 45)


async def test_tool_calls_and_reasoning_are_kept_for_the_next_request(client, wire):
    wire.replies.append(chat_reply({
        "role": "assistant", "content": None, "reasoning_content": "o usuário gastou 45...",
        "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "record_transaction", "arguments": '{"amount": 45}'}}],
    }, finish_reason="tool_calls"))
    turn = await client.chat([{"role": "user", "content": "paguei 45"}], [])

    assert [(c.id, c.name, c.arguments) for c in turn.tool_calls] == [("call_1", "record_transaction", '{"amount": 45}')]
    # This exact message goes back to DeepSeek on the next request of the loop.
    assert turn.message == {
        "role": "assistant", "content": None, "reasoning_content": "o usuário gastou 45...",
        "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "record_transaction", "arguments": '{"amount": 45}'}}],
    }
    assert "tools" not in wire.body  # none were offered in this call

    wire.replies.append(chat_reply({"role": "assistant", "content": "ok"}))
    history = [{"role": "user", "content": "paguei 45"}, turn.message, {"role": "tool", "tool_call_id": "call_1", "content": "{}"}]
    await client.chat(history, [])
    assert wire.body["messages"][1]["reasoning_content"] == "o usuário gastou 45..."


async def test_thinking_can_be_turned_off(settings, wire):
    settings.reasoning_effort = "off"
    deepseek = DeepSeek(settings, chat_http=httpx2.AsyncClient(transport=httpx2.MockTransport(wire.handle)))
    wire.replies.append(chat_reply({"role": "assistant", "content": "ok"}))
    await deepseek.chat([{"role": "user", "content": "oi"}], [])
    assert wire.body["thinking"] == {"type": "disabled"} and "reasoning_effort" not in wire.body
    await deepseek.close()


async def test_the_router_call_asks_for_a_small_json_answer_without_thinking(client, wire):
    wire.replies.append(chat_reply({"role": "assistant", "content": ' {"thread": 3} \n'}))
    turn = await client.classify("Answer with a JSON object.", "New message: pix")

    assert turn.content == '{"thread": 3}' and turn.tool_calls == []
    assert (turn.prompt_tokens, turn.completion_tokens) == (321, 45)
    assert wire.body["model"] == "deepseek-flash" and wire.body["max_tokens"] == 200
    assert wire.body["response_format"] == {"type": "json_object"}
    assert wire.body["thinking"] == {"type": "disabled"} and "tools" not in wire.body
    assert wire.body["messages"] == [
        {"role": "system", "content": "Answer with a JSON object."},
        {"role": "user", "content": "New message: pix"},
    ]


async def test_payment_required_means_out_of_credits_on_every_kind_of_call(settings):
    """DeepSeek answers 402 "Insufficient Balance" when the account has run dry."""
    broke = {"error": {"message": "Insufficient Balance", "type": "unknown_error", "param": None, "code": "invalid_request_error"}}
    deepseek = DeepSeek(
        settings,
        chat_http=httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: httpx2.Response(402, json=broke))),
        asr_http=httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(402, json=broke))),
    )
    with pytest.raises(OutOfCredits, match="Insufficient Balance"):
        await deepseek.chat([{"role": "user", "content": "oi"}], [])
    with pytest.raises(OutOfCredits):
        await deepseek.classify("Answer with a JSON object.", "ping")
    with pytest.raises(OutOfCredits):
        await deepseek.read_image([b"\x89PNG\r\n\x1a\nfake"], "leia")
    with pytest.raises(OutOfCredits):
        await deepseek.transcribe(b"RIFF-audio-bytes")
    await deepseek.close()


async def test_other_refusals_are_not_mistaken_for_missing_credits(settings):
    bad = {"error": {"message": "Invalid request", "type": "invalid_request_error", "param": None, "code": "invalid_request_error"}}
    deepseek = DeepSeek(
        settings, chat_http=httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: httpx2.Response(400, json=bad)))
    )
    with pytest.raises(Exception) as caught:
        await deepseek.chat([{"role": "user", "content": "oi"}], [])
    assert not isinstance(caught.value, OutOfCredits)
    await deepseek.close()


async def test_receipt_photo_goes_to_the_vision_model_as_a_data_url(client, wire):
    wire.replies.append(chat_reply({"role": "assistant", "content": " TIPO: cupom fiscal \n"}))
    reading = await client.read_image([b"\x89PNG\r\n\x1a\nfake"], "leia o comprovante")

    assert reading == "TIPO: cupom fiscal"
    text, image = wire.body["messages"][0]["content"]
    assert text == {"type": "text", "text": "leia o comprovante"}
    kind, _, payload = image["image_url"]["url"].partition(";base64,")
    assert kind == "data:image/png" and base64.b64decode(payload) == b"\x89PNG\r\n\x1a\nfake"
    assert wire.body["model"] == "deepseek-flash" and wire.body["thinking"] == {"type": "disabled"}


async def test_an_audio_goes_to_deepseek_asr(settings):
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"request_id": "r", "text": " gastei trinta reais ", "duration_ms": 2100})

    deepseek = DeepSeek(settings, asr_http=httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    assert await deepseek.transcribe(b"RIFF-audio-bytes") == "gastei trinta reais"
    [request] = seen
    assert str(request.url) == "https://api.deepseek.com/v1/tools/asr"
    assert request.headers["authorization"] == "Bearer sk-test"
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert b'name="file"; filename="audio.wav"' in request.content and b"RIFF-audio-bytes" in request.content
    await deepseek.close()


async def test_an_audio_that_is_not_taken_is_told_from_a_service_that_fails(settings):
    answers = [400, 413, 503, 504, 429]
    deepseek = DeepSeek(settings, asr_http=httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(answers.pop(0)))))
    for _ in range(2):
        with pytest.raises(Unacceptable):
            await deepseek.transcribe(b"RIFF")
    for _ in range(3):
        with pytest.raises(httpx.HTTPStatusError):
            await deepseek.transcribe(b"RIFF")
    await deepseek.close()
