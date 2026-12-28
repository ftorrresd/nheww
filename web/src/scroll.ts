import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Chat } from "./chat";

const AT_THE_END = 60; // pixels from it that still count
const ABOVE_THE_GOAL = 160; // pixels, so that what came before it is seen as well

/** Where the person is in the conversa, and staying there. At the end, new messages are followed.
 * Anywhere else the message being read stays where it is on the screen, whatever is added above
 * or below it, whatever changes its height, and however much room the keyboard leaves. Going to
 * one message (`chat.goal`) is the only other way to move.
 *
 * `list` is what scrolls. In it, an element with `data-place` is an item of the conversa, and the
 * one with the class "unread" the mark before the first unread message. */
export function useScroll(chat: Chat) {
  const list = useRef<HTMLDivElement>(null);
  const at = useRef({ end: true, row: null as HTMLElement | null, top: 0, room: 0, height: 0 });
  const opening = useRef(-1);
  const goal = useRef(chat.goal);
  const [away, setAway] = useState(false);

  /** Take note of where the person is. Hidden, the page stays where they left it. */
  const note = useCallback(() => {
    const box = list.current;
    if (!box || document.hidden) return;
    const bottom = box.scrollTop + box.clientHeight;
    const left = box.scrollHeight - bottom;
    const end = left < AT_THE_END && !chat.inPast;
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

    // The form over the page (a dialog) hides the messages.
    const covered = document.querySelector("dialog:modal") !== null;
    for (const one of covered ? [] : rows.reverse()) {
      const place = Number(one.dataset.place);
      if (!place || one.offsetTop + one.offsetHeight > bottom + 8) continue;
      chat.seen(place);
      break;
    }
    // Before the first messages are drawn the list is empty, which is not being at the top of it. Nor
    // is the message one is going to on the page yet.
    const drawn = rows.some((one) => one.dataset.place) && chat.goal === goal.current;
    if (chat.open && drawn && box.scrollTop < box.clientHeight * 1.5) void chat.older();
    if (chat.inPast && drawn && left < box.clientHeight * 1.5) void chat.newer();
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

  const bottom = useCallback(() => {
    const box = list.current;
    if (box) go(box.scrollHeight - box.clientHeight);
  }, [go]);

  /** To the newest message, from anywhere. */
  const toEnd = useCallback(() => {
    chat.leavePast();
    at.current.end = true;
    bottom();
    at.current.end = true; // also when the newest are only on their way to the page
  }, [chat, bottom]);

  const stay = useCallback(() => {
    // The person just came back: the next render goes to what they missed. Following it to the end
    // first would take all of it for read.
    if (!list.current || document.hidden || opening.current !== chat.openings) return;
    const { end, row, top } = at.current;
    if (end) bottom();
    else if (row?.isConnected) go(row.offsetTop - top);
    else note();
  }, [chat, go, note, bottom]);

  /** The person may have scrolled. If the sizes changed as well, where they were comes first: the
   * browser tells of a scroll before it tells of the new sizes, and may have scrolled by itself. */
  const look = useCallback(() => {
    const box = list.current;
    const same = box?.clientHeight === at.current.room && box.scrollHeight === at.current.height;
    if (same && opening.current === chat.openings) note();
    else stay();
  }, [chat, note, stay]);

  // After every render, before it is painted.
  useLayoutEffect(() => {
    if (document.hidden) return;
    const opened = opening.current !== chat.openings;
    opening.current = chat.openings;
    const wanted = chat.goal !== goal.current && chat.goal;
    goal.current = chat.goal;
    const row = wanted && list.current?.querySelector<HTMLElement>(`[data-place="${wanted.place}"]`);
    if (row) {
      go(row.offsetTop - Math.min(ABOVE_THE_GOAL, list.current!.clientHeight / 4));
      row.focus({ preventScroll: true }); // a screen reader goes there too
      return;
    }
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
