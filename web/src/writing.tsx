import type { RefObject } from "preact";
import { useLayoutEffect, useState } from "preact/hooks";
import { Attach, Tray } from "./attach";
import { RecordingBar, RecordingSaid, Talk, useRecorder } from "./audio";
import { Calling, useCalling } from "./calling";
import type { Chat } from "./chat";
import { brief, lookOf } from "./quote";

const LONGEST = 10_000; // LONGEST_MESSAGE in web/wire.py

/** A computer, or anything else with a mouse: there Enter sends. On a phone Enter breaks the line,
 * and the button sends. */
const hasMouse = matchMedia("(hover: hover) and (pointer: fine)");

interface Props {
  chat: Chat;
  field: RefObject<HTMLTextAreaElement | null>;
  onWrite: () => void;
}

/** The text bar. */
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
    setText(next);
    setError("");
    recorder.forgetWhatWasSaid();
    chat.kept.draft = next;
  }

  function write(next: string) {
    put(next);
    if (next.trim() && chat.connected) chat.mineDoing.tells("writing");
  }
  const calling = useCalling(chat, field, text, write);

  // As high as its text, up to what the style sheet allows.
  useLayoutEffect(() => {
    const { style } = field.current!;
    style.height = "auto";
    style.height = `${field.current!.scrollHeight}px`;
  }, [text]);

  // A message the program did not accept.
  useLayoutEffect(() => {
    if (!chat.returned) return;
    setText(chat.kept.draft);
    setError(chat.returned.error);
  }, [chat.returned]);

  function send(event: Event) {
    event.preventDefault();
    field.current!.focus(); // on a phone the keyboard stays open
    if (!ready) return;
    if (text.length > LONGEST) {
      const much = (text.length - LONGEST).toLocaleString("pt-BR");
      setError(`A mensagem passa do tamanho máximo em ${much} caracteres. Divida-a em duas.`);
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
              <svg aria-hidden="true" viewBox="0 0 20 20" width="16" height="16">
                <path d="M4 4l12 12M16 4L4 16" />
              </svg>
            </button>
          </div>
        )}
        <Tray chat={chat} onEmpty={() => field.current!.focus()} />
        {recording && <RecordingBar recorder={recorder} />}
        <div class="line-of-text" hidden={recording}>
          <textarea
            ref={field}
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
          <Attach chat={chat} camera={!text} onProblem={setError} />
        </div>
      </div>
      {!something || recording ? (
        <Talk recorder={recorder} onSent={onWrite} />
      ) : (
        // Pressing it leaves the focus, and so the keyboard, where they are.
        <button
          type="submit"
          class="round"
          aria-label="Enviar"
          aria-disabled={!ready}
          onMouseDown={(event) => event.preventDefault()}
        >
          <svg aria-hidden="true" viewBox="0 0 24 24" width="22" height="22" class="full">
            <path d="M3.5 20.5L21.5 12 3.5 3.5v6.6L15 12 3.5 13.9z" />
          </svg>
        </button>
      )}
    </form>
  );
}
