// The up arrow in an empty text field: what this person sent, one message further back at each press, and
// the down arrow forward again. What is brought is only text, and is sent as a new message.
import type { RefObject } from "preact";
import { useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Chat, Sent } from "./chat";

const STYLES = ["font", "letterSpacing", "lineHeight", "padding", "wordBreak", "tabSize"] as const;

/** Is the cursor in the first line of the field, or in its last? As they are on the screen, where a long
 * line is several. A field does not tell, so its text is laid out once more, out of sight. */
function lineOf(box: HTMLTextAreaElement): { first: boolean; last: boolean } {
  const copy = document.createElement("div");
  const own = getComputedStyle(box);
  for (const name of STYLES) copy.style[name] = own[name];
  Object.assign(copy.style, {
    position: "fixed",
    visibility: "hidden",
    boxSizing: "border-box",
    width: `${box.clientWidth}px`,
    whiteSpace: "pre-wrap",
    overflowWrap: "break-word",
  });
  // After a line break at the end there is one more line, which needs something in it.
  const text = document.createTextNode(`${box.value}\u200b`);
  copy.append(text);
  document.body.append(copy);
  /** Of the character after a place: at the start of a line that was broken, the one before is on another. */
  const topAt = (place: number) => {
    const range = document.createRange();
    range.setStart(text, place);
    range.setEnd(text, place + 1);
    return range.getBoundingClientRect().top;
  };
  const [top, here, bottom] = [0, box.selectionStart, box.value.length].map(topAt) as [number, number, number];
  copy.remove();
  const half = parseFloat(own.lineHeight) / 2;
  return { first: here - top < half, last: bottom - here < half };
}

/** `put` puts a text in the field, and calls `forget`. */
export function useRecalling(
  chat: Chat,
  field: RefObject<HTMLTextAreaElement | null>,
  text: string,
  put: (text: string) => void,
) {
  const [brought, setBrought] = useState<Sent | null>(null); // it is in the field, as it was sent
  const trip = useRef(0); // what was being fetched is not wanted once the field has something else

  useLayoutEffect(() => {
    const box = field.current!;
    if (!brought) return;
    box.setSelectionRange(box.value.length, box.value.length);
    box.scrollTop = box.scrollHeight;
  }, [brought]);

  function forget() {
    trip.current++;
    setBrought(null);
  }

  function bring(sent: Sent) {
    if (!text) chat.beginsToWrite();
    put(sent.text);
    setBrought(sent);
  }

  /** Pressed again while older ones are on their way, only the last press counts. */
  async function back() {
    let found = chat.sentBefore(brought);
    if (!found) {
      const mine = ++trip.current;
      const more = await chat.olderSent();
      if (!more || mine !== trip.current || document.activeElement !== field.current) return;
      found = chat.sentBefore(brought);
    }
    if (found) bring(found);
  }

  function forward() {
    const found = chat.sentAfter(brought!);
    if (found) bring(found);
    else put("");
  }

  /** -> whether the key was for this. */
  function key(event: KeyboardEvent): boolean {
    const { shiftKey, ctrlKey, altKey, metaKey } = event;
    if (event.isComposing || shiftKey || ctrlKey || altKey || metaKey) return false;
    const up = event.key === "ArrowUp";
    if (!up && event.key !== "ArrowDown") return false;
    if (text && !brought) return false;
    if (!text && !up) return false;
    const box = field.current!;
    if (box.selectionStart !== box.selectionEnd) return false;
    const { first, last } = lineOf(box);
    if (!(up ? first : last)) return false;
    event.preventDefault();
    if (up) void back();
    else forward();
    return true;
  }

  return { brought: brought !== null, forget, key };
}
