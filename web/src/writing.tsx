import type { RefObject } from "preact";
import { useLayoutEffect, useState } from "preact/hooks";
import { Attach, Tray } from "./attach";
import { RecordingBar, RecordingSaid, Talk, useRecorder } from "./audio";
import { Calling, useCalling } from "./calling";
import type { Chat } from "./chat";
import { Icon } from "./icons";
import { brief, lookOf } from "./quote";
import { useRecalling } from "./recalling";

const LONGEST = 10_000; // LONGEST_MESSAGE in web/wire.py

/** A computer, or anything else with a mouse: there Enter sends. On a phone Enter breaks the line,
 * and the button sends. */
const hasMouse = matchMedia("(hover: hover) and (pointer: fine)");

interface Props {
  chat: Chat;
  field: RefObject<HTMLTextAreaElement | null>;
  onWrite: () => void;
}

/** The text field, and what can be sent with it. */
export function Writing({ chat, field, onWrite }: Props) {
  const [text, setText] = useState(chat.kept.draft);
  const [error, setError] = useState("");
  const quoted = chat.reply === null ? null : brief(chat, chat.reply);
  const { chosen, inPreparation } = chat;
  const something = text.trim() !== "" || chosen.length > 0 || inPreparation > 0;
  const ready = something && !inPreparation;
  const recorder = useRecorder(chat);
  const recording = recorder.phase !== "idle";

  function put(next: string) {
    recalling.forget();
    setText(next);
    setError("");
    recorder.forgetWhatWasSaid();
    chat.kept.draft = next;
  }

  function write(next: string) {
    if (!text.trim()) chat.beginsToWrite();
    put(next);
    if (next.trim() && chat.connected) chat.mineDoing.tells("writing");
  }
  const recalling = useRecalling(chat, field, text, put);
  const calling = useCalling(chat, field, text, write, recalling.brought);

  // As high as its text, up to what the style sheet allows.
  useLayoutEffect(() => {
    const { style } = field.current!;
    style.height = "auto";
    style.height = `${field.current!.scrollHeight}px`;
  }, [text]);

  // A message the program did not accept.
  useLayoutEffect(() => {
    if (!chat.returned) return;
    recalling.forget();
    setText(chat.kept.draft);
    setError(chat.returned.error);
  }, [chat.returned]);

  function send(event: Event) {
    event.preventDefault();
    field.current!.focus(); // on a phone the keyboard stays open
    if (!ready) return;
    if (text.length > LONGEST) {
      setError("Esta mensagem é grande demais. Divida em duas.");
      return;
    }
    put("");
    onWrite();
    // Half an emoji, which only a program can put there, could not be sent.
    chat.write(new TextDecoder().decode(new TextEncoder().encode(text.trim())));
  }

  function dropReply() {
    chat.answer(null);
    field.current!.focus();
  }

  function key(event: KeyboardEvent) {
    if (calling.key(event, hasMouse.matches)) return;
    if (hasMouse.matches && recalling.key(event)) return;
    if (event.key === "Escape" && !event.isComposing && quoted) dropReply();
    // While an accent or a word is being composed, Enter belongs to that.
    if (event.key !== "Enter" || event.shiftKey || event.isComposing || !hasMouse.matches) return;
    send(event);
  }

  return (
    <form class="writing" onSubmit={send}>
      {error && (
        <p id="writing-error" class="error" role="alert">
          {error}
        </p>
      )}
      {recorder.problem && (
        <p class="error" role="alert">
          {recorder.problem}
        </p>
      )}
      {recorder.hint && (
        <p class="hint" role="alert">
          {recorder.hint}
        </p>
      )}
      <Calling of={calling} />
      <RecordingSaid recorder={recorder} />
      <p class="from-outside" aria-live="polite">
        {chat.fromOutside && something && "Veio de outro app. Confira antes de enviar."}
      </p>
      <div class="box">
        {quoted && (
          <div class={`replying${lookOf(quoted)}`} role="group" aria-label="Respondendo a">
            <p id="replying">
              <strong>{quoted.name}</strong> <span>{quoted.text}</span>
            </p>
            <button type="button" aria-label="Não responder a esta mensagem" onClick={dropReply}>
              <Icon of="close" size={16} />
            </button>
          </div>
        )}
        <Tray chat={chat} onEmpty={() => field.current!.focus()} />
        {recording && <RecordingBar recorder={recorder} />}
        <textarea
          ref={field}
          hidden={recording}
          rows={1}
          aria-label="Mensagem"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "writing-error" : quoted ? "replying" : undefined}
          placeholder={chosen.length ? "Legenda" : "Mensagem"}
          value={text}
          onInput={(event) => {
            write(event.currentTarget.value);
            calling.look();
          }}
          aria-autocomplete="list"
          {...calling.aria}
          onFocus={calling.look}
          onBlur={calling.left}
          onKeyDown={key}
        />
        <div class="tools">
          <span class="attaching" hidden={recording}>
            <Attach chat={chat} onProblem={setError} />
          </span>
          {(!something || recording) && <Talk recorder={recorder} onSent={onWrite} />}
          {(!recording || recorder.held) && (
            // Pressing it leaves the focus, and so the keyboard, where they are.
            <button
              type="submit"
              class={`round sends${recording ? " out" : ""}`}
              aria-label="Enviar"
              aria-disabled={!ready}
              onMouseDown={(event) => event.preventDefault()}
            >
              <Icon of="send" />
            </button>
          )}
        </div>
      </div>
    </form>
  );
}
