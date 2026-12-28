import { useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Chat } from "./chat";

const LONGEST = 10_000; // LONGEST_MESSAGE in web/wire.py

/** A computer, or anything else with a mouse: there Enter sends. On a phone Enter breaks the line,
 * and the button sends. */
const hasMouse = matchMedia("(hover: hover) and (pointer: fine)");

/** The text bar. */
export function Writing({ chat, onWrite }: { chat: Chat; onWrite: () => void }) {
  const [text, setText] = useState(chat.kept.draft);
  const [error, setError] = useState("");
  const field = useRef<HTMLTextAreaElement>(null);
  const ready = text.trim() !== "";

  function put(next: string) {
    setText(next);
    setError("");
    chat.kept.draft = next;
  }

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

  function key(event: KeyboardEvent) {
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
      <textarea
        ref={field}
        rows={1}
        aria-label="Mensagem"
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? "writing-error" : undefined}
        placeholder="Mensagem"
        value={text}
        onInput={(event) => put(event.currentTarget.value)}
        onKeyDown={key}
      />
      {ready && (
        // Pressing it leaves the focus, and so the keyboard, where they are.
        <button type="submit" aria-label="Enviar" onMouseDown={(event) => event.preventDefault()}>
          <svg aria-hidden="true" viewBox="0 0 24 24" width="22" height="22">
            <path d="M3.5 20.5L21.5 12 3.5 3.5v6.6L15 12 3.5 13.9z" />
          </svg>
        </button>
      )}
    </form>
  );
}
