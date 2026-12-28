import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Chat } from "./chat";

const AT_THE_END = 60; // pixels from it that still count

/** Where the person is in the conversa, and staying there. At the end, new messages are followed.
 * Anywhere else the message being read stays where it is on the screen, whatever is added above
 * or below it, whatever changes its height, and however much room the keyboard leaves.
 *
 * `list` is what scrolls. In it, an element with `data-place` is an item of the conversa, and the
 * one with the class "unread" the mark before the first unread message. */
export function useScroll(chat: Chat) {
  const list = useRef<HTMLDivElement>(null);
  const at = useRef({ end: true, row: null as HTMLElement | null, top: 0, room: 0, height: 0 });
  const opening = useRef(-1);
  const [away, setAway] = useState(false);

  /** Take note of where the person is. Hidden, the page stays where they left it. */
  const note = useCallback(() => {
    const box = list.current;
    if (!box || document.hidden) return;
    const bottom = box.scrollTop + box.clientHeight;
    const end = box.scrollHeight - bottom < AT_THE_END;
    const rows = [...box.querySelectorAll<HTMLElement>("li")];
    const row = rows.find((one) => one.offsetTop + one.offsetHeight > box.scrollTop) ?? null;
    at.current = {
      end,
      row,
      top: row ? row.offsetTop - box.scrollTop : 0,
      room: box.clientHeight,
      height: box.scrollHeight,
    };
    setAway(!end);

    for (const one of rows.reverse()) {
      const place = Number(one.dataset.place);
      if (!place || one.offsetTop + one.offsetHeight > bottom + 8) continue;
      chat.seen(place);
      break;
    }
    // Before the first messages are drawn the list is empty, which is not being at the top of it.
    const drawn = rows.some((one) => one.dataset.place);
    if (chat.open && drawn && box.scrollTop < box.clientHeight * 1.5) void chat.older();
  }, [chat]);

  const go = useCallback(
    (top: number) => {
      const box = list.current!;
      // Setting it, even to what it is, stops a finger's scroll on some phones.
      if (Math.abs(box.scrollTop - top) >= 1) box.scrollTop = top;
      note();
    },
    [note],
  );

  const toEnd = useCallback(() => {
    at.current.end = true;
    const box = list.current;
    if (box) go(box.scrollHeight - box.clientHeight);
  }, [go]);

  const stay = useCallback(() => {
    if (!list.current || document.hidden) return;
    const { end, row, top } = at.current;
    if (end) toEnd();
    else if (row?.isConnected) go(row.offsetTop - top);
    else note();
  }, [go, note, toEnd]);

  /** The person may have scrolled. If the sizes changed as well, where they were comes first: the
   * browser tells of a scroll before it tells of the new sizes, and may have scrolled by itself. */
  const look = useCallback(() => {
    const box = list.current;
    const same = box?.clientHeight === at.current.room && box.scrollHeight === at.current.height;
    if (same) note();
    else stay();
  }, [note, stay]);

  // After every render, before it is painted.
  useLayoutEffect(() => {
    if (document.hidden) return;
    const opened = opening.current !== chat.openings;
    opening.current = chat.openings;
    const mark = list.current?.querySelector<HTMLElement>(".unread");
    if (opened && at.current.end && mark) go(mark.offsetTop - 8);
    else stay();
  });

  // The keyboard, a rotated phone, a text field that grew, a font that arrived.
  useEffect(() => {
    const box = list.current!;
    const sizes = new ResizeObserver(stay);
    sizes.observe(box);
    for (const child of box.children) sizes.observe(child);
    return () => sizes.disconnect();
  }, [stay]);

  return { list, away, look, toEnd };
}
