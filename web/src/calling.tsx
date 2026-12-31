// "@" in the text field: who can be called, in a list above it. What is put in the message is only text,
// and what it does is for the program to say (_CALLED in router.py is what calls nheww).
import type { RefObject } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Chat } from "./chat";
import { Avatar, Star } from "./logo";

const ABOVE = 8; // pixels left free between the list and the top of the screen

/** Without accents or capitals. */
const simple = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** Does a part of the name begin with what was typed? It may go on into the next part. */
function fits(name: string, typed: string): boolean {
  const [whole, start] = [simple(name), simple(typed)];
  return whole.startsWith(start) || whole.includes(` ${start}`) || whole.includes(`-${start}`);
}

interface Call {
  start: number; // where the "@" is
  typed: string; // from it to the cursor
  names: string[]; // that fit
}

/** What is being called where the cursor is, if anyone. */
function callAt(text: string, cursor: number, names: string[]): Call | null {
  const start = text.lastIndexOf("@", cursor - 1);
  if (cursor < 1 || start < 0 || (start > 0 && !/\s/.test(text[start - 1]!))) return null;
  const typed = text.slice(start + 1, cursor);
  if (/^\s|\n/.test(typed)) return null;
  // "@Ana " is done, also when there is an Ana Maria.
  if (/\s$/.test(typed) && names.some((name) => simple(name) === simple(typed.trim()))) return null;
  const found = names.filter((name) => fits(name, typed));
  return found.length ? { start, typed, names: found } : null;
}

/** `onWrite` is told of the text once a name is in it. `brought`: the text is one that was sent before, as it
 * was (recalling.ts), and calls nobody new. */
export function useCalling(
  chat: Chat,
  field: RefObject<HTMLTextAreaElement | null>,
  text: string,
  onWrite: (text: string) => void,
  brought: boolean,
) {
  const [cursor, setCursor] = useState<number | null>(null); // null: the person is not in the field
  const [picked, setPicked] = useState<string | null>(null); // with the arrows or the mouse
  // The "@" that is dealt with, for as long as what follows it goes on from this
  const [closed, setClosed] = useState<{ start: number; typed: string } | null>(null);
  const opened = useRef(false);

  const look = () => {
    const box = field.current;
    const here = box && document.activeElement === box && box.selectionStart === box.selectionEnd;
    setCursor(here ? box.selectionStart : null);
  };
  useEffect(() => {
    document.addEventListener("selectionchange", look);
    return () => document.removeEventListener("selectionchange", look);
  }, []);
  useLayoutEffect(() => {
    // Taken away, or changed: one that is written there now is a new one.
    if (closed && !text.startsWith(`@${closed.typed}`, closed.start)) setClosed(null);
  }, [text, closed]);

  const others = chat.people.filter(({ id }) => id !== chat.person.id).map(({ name }) => name);
  const found = cursor === null || brought ? null : callAt(text, cursor, ["nheww", ...others]);
  const done = closed && found?.start === closed.start && found.typed.startsWith(closed.typed);
  const call = done ? null : found;
  const names = call?.names ?? [];
  const chosen = Math.max(0, names.indexOf(picked ?? ""));
  if (call) opened.current = true;

  function pick(name: string) {
    const box = field.current!;
    let end = call!.start + 1 + call!.typed.length;
    // With the cursor in the middle of the name, the rest of it goes too.
    const rest = /^[\p{L}\p{M}\p{N}]*/u.exec(text.slice(end))![0];
    if (fits(name, call!.typed + rest)) end += rest.length;
    const spaced = text[end] === " ";
    box.setRangeText(`@${name}${spaced ? "" : " "}`, call!.start, end, "end");
    const after = box.selectionEnd + (spaced ? 1 : 0);
    box.setSelectionRange(after, after);
    setClosed({ start: call!.start, typed: name });
    setPicked(null);
    setCursor(after);
    onWrite(box.value);
  }

  /** -> whether the key was for the list. `enter`: there Enter picks also without the arrows. */
  function key(event: KeyboardEvent, enter: boolean): boolean {
    const { shiftKey, ctrlKey, altKey, metaKey } = event;
    if (!call || event.isComposing || shiftKey || ctrlKey || altKey || metaKey) return false;
    const way = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (way) setPicked(names[(chosen + way + names.length) % names.length]!);
    else if (event.key === "Tab" || (event.key === "Enter" && (enter || picked))) {
      pick(names[chosen]!);
    } else if (event.key === "Escape") setClosed({ start: call.start, typed: call.typed });
    else return false;
    event.preventDefault();
    return true;
  }

  return {
    names,
    people: chat.people,
    chosen,
    look,
    pick,
    key,
    choose: setPicked,
    left: () => setCursor(null),
    /** What a screen reader says when the list comes, changes and goes. */
    said: call
      ? names.length === 1
        ? "1 nome para chamar"
        : `${names.length} nomes para chamar`
      : opened.current
        ? "Lista de nomes fechada"
        : "",
    /** For the text field: which name is chosen, while the focus stays there. */
    aria: call && {
      "aria-controls": "calling",
      "aria-activedescendant": `calling-${chosen}`,
    },
  };
}

/** The list, over the messages. It has to be inside what it is put above (`.bottom`). */
export function Calling({ of }: { of: ReturnType<typeof useCalling> }) {
  const { names, people, chosen, said, pick, choose } = of;
  const face = (name: string) => {
    const person = people.find((one) => one.name === name);
    return person ? <Avatar of={person} /> : <Star />;
  };
  const list = useRef<HTMLUListElement>(null);
  useLayoutEffect(() => {
    const visible = window.visualViewport;
    const fit = () => {
      const box = list.current;
      if (!box) return;
      const top = visible?.offsetTop ?? 0;
      box.style.maxHeight = `${box.offsetParent!.getBoundingClientRect().top - top - ABOVE}px`;
      box.children[chosen]?.scrollIntoView({ block: "nearest" });
    };
    fit();
    visible?.addEventListener("resize", fit);
    return () => visible?.removeEventListener("resize", fit);
  });
  return (
    <>
      <p class="hidden" aria-live="polite">
        {said}
      </p>
      {names.length > 0 && (
        // Pressing it leaves the focus, and so the keyboard, where they are.
        <ul
          ref={list}
          id="calling"
          class="calling"
          role="listbox"
          aria-label="Quem você quer chamar"
          onMouseDown={(event) => event.preventDefault()}
        >
          {names.map((name, n) => (
            <li
              key={name}
              id={`calling-${n}`}
              role="option"
              aria-selected={n === chosen}
              onMouseMove={() => n !== chosen && choose(name)}
              onClick={() => pick(name)}
            >
              {face(name)}
              {name}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
