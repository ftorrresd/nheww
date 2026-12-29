// The clip and the camera of the text bar, and what was chosen with them, before it is sent.
import { useEffect, useRef, useState } from "preact/hooks";
import { hasCameraApp, takePicture, whyNoPicture } from "./camera";
import type { Chat } from "./chat";
import { size, Thumbnail } from "./attachments";
import { Icon } from "./icons";
import { isApple } from "./install";
import type { Raw } from "./kept";
import { prepare, Unusable } from "./picture";
import { inTheMiddle } from "./update";

export const MOST = 10; // MOST_FILES in web/wire.py

// Only the camera asks for pictures. An iPhone gives its HEIC ones as JPEG when only other formats are asked
// for; an Android phone would hide them. The clip asks for nothing, so that every file can be chosen: what an
// iPhone does with a list that has both is in docs/DESIGN.md, "Pictures and documents".
const PICTURES = isApple ? "image/jpeg,image/png,image/webp" : "image/*";

interface Props {
  chat: Chat;
  onProblem: (why: string) => void;
}

export function Attach({ chat, onProblem }: Props) {
  const files = useRef<HTMLInputElement>(null);
  const photo = useRef<HTMLInputElement>(null);
  const leftTheScreen = useRef(false);

  useEffect(() => {
    const look = () => document.hidden && (leftTheScreen.current = true);
    document.addEventListener("visibilitychange", look);
    return () => {
      document.removeEventListener("visibilitychange", look);
      inTheMiddle("choosing", false);
    };
  }, []);

  const { raw } = chat;
  useEffect(() => {
    if (!raw.length) return;
    chat.raw = [];
    void add(raw);
  }, [raw]);

  async function add(chosen: Raw[]) {
    const problems: string[] = [];
    chat.preparing(chosen.length);
    for (const one of chosen) {
      try {
        // One at a time: a phone has little memory for pictures as large as it takes them.
        const ready = await prepare(one.file);
        if (chat.chosen.length < MOST) chat.attach(ready);
        else problems[0] = `Só cabem ${MOST} arquivos por mensagem. Envie os outros em outra.`;
      } catch (problem) {
        if (!(problem instanceof Unusable)) throw problem;
        problems.push(problem.message);
      } finally {
        chat.kept.letGo(one);
        chat.preparing(-1);
      }
    }
    onProblem(problems.join(" "));
  }

  /** The browser's own window is about to open. On a phone it hides the page, which then must not
   * take that for a good moment to change version. */
  function choose(field: HTMLInputElement) {
    onProblem("");
    inTheMiddle("choosing", true);
    leftTheScreen.current = false;
    field.click();
  }

  function chosen(event: Event) {
    const field = event.currentTarget as HTMLInputElement;
    const found = [...(field.files ?? [])];
    field.value = ""; // so that the same one can be chosen again
    void add(chat.kept.hold(found)).finally(() => inTheMiddle("choosing", false));
  }

  async function nothing(event: Event) {
    inTheMiddle("choosing", false);
    if (event.currentTarget === photo.current) onProblem(await whyNoPicture(leftTheScreen.current));
  }

  const field = { type: "file", hidden: true, onChange: chosen, onCancel: nothing } as const;
  return (
    <>
      <input {...field} ref={files} data-for="files" multiple />
      <button
        type="button"
        class="icon"
        aria-label="Anexar foto ou documento"
        onClick={() => choose(files.current!)}
      >
        <Icon of="clip" size={21} />
      </button>
      {hasCameraApp && (
        <input {...field} ref={photo} data-for="camera" accept={PICTURES} capture="environment" />
      )}
      <button
        type="button"
        class="icon"
        aria-label="Fotografar um comprovante"
        onClick={() => {
          if (photo.current) return choose(photo.current);
          onProblem("");
          takePicture((picture) => void add(chat.kept.hold([picture])));
        }}
      >
        <Icon of="camera" size={21} />
      </button>
    </>
  );
}

/** What goes with the message being written. */
export function Tray({ chat, onEmpty }: { chat: Chat; onEmpty: () => void }) {
  const [said, setSaid] = useState("");
  const { chosen, inPreparation } = chat;
  const list = useRef<HTMLUListElement>(null);
  const what = (n: number) => (chosen[n]!.kind === "image" ? `Foto ${n + 1}` : chosen[n]!.name || "Documento");

  function takeOut(n: number) {
    setSaid(`${what(n)} não vai mais.`);
    chat.takeOut(chosen[n]!);
    if (chosen.length === 1) return onEmpty();
    // The button that was pressed is gone: the next one takes the focus.
    requestAnimationFrame(() => {
      const left = list.current?.querySelectorAll("button");
      left?.[Math.min(n, left.length - 1)]?.focus();
    });
  }

  return (
    <>
      <p class="hidden" aria-live="polite">
        {inPreparation ? "Preparando os arquivos…" : said}
      </p>
      {(chosen.length > 0 || inPreparation > 0) && (
        <ul ref={list} class="tray" aria-label="Vai com a mensagem">
          {chosen.map((file, n) => (
            <li key={file.original} class={file.kind === "image" ? "image" : "document"}>
              <Thumbnail file={file} />
              <span class={file.kind === "image" ? "hidden" : "what"}>
                <b>{what(n)}</b> <span>{size(file.blob.size)}</span>
              </span>
              <button type="button" aria-label={`Tirar ${what(n)}`} onClick={() => takeOut(n)}>
                <Icon of="close" size={14} />
              </button>
            </li>
          ))}
          {Array.from({ length: inPreparation }, (_, n) => (
            <li key={`preparing ${n}`} class="image" aria-hidden="true">
              <span class="paper">…</span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
