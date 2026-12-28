import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Chat } from "./chat";

const AT_THE_END = 60; // pixels from it that still count
const NEAR = 1.5; // screens from an end, where the next round is asked for
const PAUSE = 200; // ms between two times of scrolling; in one, the events come closer together
const ABOVE_THE_GOAL = 160; // pixels, so that what came before it is seen as well

/** Where what a row says begins. The name above it goes away when the message before it, by the same
 * person, arrives, and what is being read has to stay. */
function topOf(row: HTMLElement): number {
  const said = row.querySelector(".bubble > :not(strong)");
  if (!said) return row.offsetTop;
  return row.offsetTop + said.getBoundingClientRect().top - row.getBoundingClientRect().top;
}

/** Where the person is in the conversa, and staying there. At the end, new messages are followed.
 * Anywhere else the first message on the screen stays where it is on the screen, whatever is added above
 * or below it, whatever changes its height, and however much room the keyboard leaves. Going to
 * one message (`chat.goal`) is the only other way to move.
 *
 * More messages come one round at a time, and only because the person scrolls that way near that end, or
 * was brought there: to the first unread message, or to one they went to. Whatever else moves or draws
 * the page asks for nothing, unless there is nothing to scroll. A round that failed is asked for again the next time they scroll.
 *
 * `list` is what scrolls. In it, an element with `data-place` is an item of the conversa, and the
 * one with the class "unread" the mark before the first unread message. */
export function useScroll(chat: Chat) {
  const list = useRef<HTMLDivElement>(null);
  const at = useRef({
    end: true,
    row: null as HTMLElement | null,
    top: 0,
    room: 0,
    height: 0,
    scrolled: 0,
  });
  const times = useRef({ now: 0, last: -Infinity }); // of scrolling
  // In which of them each way was asked for in vain
  const failed = useRef({ older: null as number | null, newer: null as number | null });
  const opening = useRef(-1);
  const goal = useRef(chat.goal);
  const [away, setAway] = useState(false);

  /** Ask for the next round, when that end is near. */
  const more = useCallback(
    (way: "older" | "newer") => {
      const box = list.current;
      // The message one is going to may not be on the page yet, nor the first ones.
      if (!box?.querySelector("[data-place]") || chat.goal !== goal.current) return;
      if (!chat.open || chat.hidden || (way === "newer" && !chat.inPast)) return;
      const left = box.scrollHeight - box.scrollTop - box.clientHeight;
      if ((way === "older" ? box.scrollTop : left) >= box.clientHeight * NEAR) return;
      const time = times.current.now;
      if (failed.current[way] === time) return;
      void chat[way]().then((well) => {
        if (well === null) return;
        failed.current[way] = well ? null : time;
        fill();
      });
    },
    [chat],
  );

  /** With nothing to scroll, the next round comes by itself. */
  const fill = useCallback(() => {
    const box = list.current;
    if (!box || box.scrollHeight > box.clientHeight) return;
    if (failed.current.older === null) more("older");
    if (failed.current.newer === null) more("newer");
  }, [more]);

  /** The person scrolls, or tries to at an end, where nothing moves. */
  const scrolls = useCallback(
    (way: "older" | "newer") => {
      const moment = performance.now();
      if (moment - times.current.last > PAUSE) times.current.now++;
      times.current.last = moment;
      more(way);
    },
    [more],
  );

  /** Take note of where the person is. Hidden, the page stays where they left it. */
  const note = useCallback(() => {
    const box = list.current;
    if (!box || chat.hidden) return;
    const bottom = box.scrollTop + box.clientHeight;
    const left = box.scrollHeight - bottom;
    const end = left < AT_THE_END && !chat.inPast;
    const rows = [...box.querySelectorAll<HTMLElement>("li")];
    // A message, and not a day or the line that says more are loading: these stay where they are, at the
    // top, when older ones come between them and the message.
    const messages = rows.filter((one) => one.matches("[data-place], [data-sending]"));
    const row =
      messages.find((one) => one.offsetTop + one.offsetHeight > box.scrollTop) ?? null;
    at.current = {
      end,
      row,
      top: row ? topOf(row) - box.scrollTop : 0,
      room: box.clientHeight,
      height: box.scrollHeight,
      scrolled: box.scrollTop,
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
    fill();
  }, [chat, fill]);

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
    if (!list.current || chat.hidden || opening.current !== chat.openings) return;
    const { end, row, top } = at.current;
    if (end) bottom();
    else if (row?.isConnected) go(topOf(row) - top);
    else note();
  }, [chat, go, note, bottom]);

  /** The person may have scrolled. If the sizes changed as well, where they were comes first: the
   * browser tells of a scroll before it tells of the new sizes, and may have scrolled by itself. */
  const look = useCallback(() => {
    const box = list.current;
    const same = box?.clientHeight === at.current.room && box.scrollHeight === at.current.height;
    if (!same || opening.current !== chat.openings) return stay();
    const far = box.scrollTop - at.current.scrolled;
    note();
    if (Math.abs(far) >= 1) scrolls(far < 0 ? "older" : "newer");
  }, [chat, note, stay, scrolls]);

  // After every render, before it is painted.
  useLayoutEffect(() => {
    if (chat.hidden) return;
    const opened = opening.current !== chat.openings;
    if (opened) failed.current = { older: null, newer: null };
    opening.current = chat.openings;
    const wanted = chat.goal !== goal.current && chat.goal;
    goal.current = chat.goal;
    const row = wanted && list.current?.querySelector<HTMLElement>(`[data-place="${wanted.place}"]`);
    if (row) {
      go(row.offsetTop - Math.min(ABOVE_THE_GOAL, list.current!.clientHeight / 4));
      row.focus({ preventScroll: true }); // a screen reader goes there too
      more("older");
      more("newer");
      return;
    }
    const mark = list.current?.querySelector<HTMLElement>(".unread");
    if (opened && at.current.end && mark) {
      go(mark.offsetTop - 8);
      more("older");
    } else stay();
  });

  // The keyboard, a rotated phone, a text field that grew, a font that arrived.
  useEffect(() => {
    const box = list.current!;
    const sizes = new ResizeObserver(stay);
    sizes.observe(box);
    for (const child of box.children) sizes.observe(child);
    return () => sizes.disconnect();
  }, [stay]);

  // At an end nothing moves, and the browser tells of no scroll.
  useEffect(() => {
    const box = list.current!;
    const off = new AbortController();
    const how = { signal: off.signal, passive: true };
    const tries = (down: number) => {
      const left = box.scrollHeight - box.scrollTop - box.clientHeight;
      if (down < 0 && box.scrollTop < 1) scrolls("older");
      if (down > 0 && left < 1) scrolls("newer");
    };
    let finger = 0;
    const touched = (event: TouchEvent) => {
      finger = event.touches[0]!.clientY;
    };
    const moved = (event: TouchEvent) => {
      const down = finger - event.touches[0]!.clientY;
      if (Math.abs(down) < 8) return; // it may only be pressing
      touched(event);
      tries(down);
    };
    const keys: Record<string, number> = { ArrowUp: -1, PageUp: -1, Home: -1, ArrowDown: 1, PageDown: 1, End: 1 };
    const key = (event: KeyboardEvent) => {
      if (!event.defaultPrevented) tries(keys[event.key] ?? 0);
    };
    box.addEventListener("wheel", (event) => tries(event.deltaY), how);
    box.addEventListener("touchstart", touched, how);
    box.addEventListener("touchmove", moved, how);
    box.addEventListener("keydown", key, how);
    return () => off.abort();
  }, [scrolls]);

  return { list, away, look, toEnd };
}
