// What a finger does on a message. Every gesture on the messages is told apart here, in one place,
// because they begin the same way: a finger comes down, and only what it does next says whether
// the person is scrolling, sliding the message, selecting its text or holding it.
import type { RefObject } from "preact";
import { useEffect, useRef } from "preact/hooks";

const UNDECIDED = 8; // pixels a finger moves before it means anything
const REPLIES = 56; // pixels a message has to be slid to be replied to
const FARTHEST = 72;
const EDGE = 30; // pixels from the side of the screen, where the browser's "back" begins
const HELD = 400; // ms; a finger that rested this long before moving is selecting text

interface Touch {
  pointer: number;
  row: HTMLElement;
  place: number;
  x: number;
  y: number;
  since: number;
  /** How far the message was slid; null until the finger showed that this is what it does. */
  slid: number | null;
}

/** The gestures on the messages inside `list`: an element with `data-place` is one.
 *
 * Scrolling belongs to the browser (`touch-action` in the style sheet): when it takes a touch for
 * a scroll it cancels the pointer, and so ends whatever was going on here. */
export function useGestures(list: RefObject<HTMLElement | null>, onReply: (place: number) => void) {
  const reply = useRef(onReply);
  reply.current = onReply;

  useEffect(() => {
    const box = list.current!;
    let touch: Touch | null = null;
    let slidAt = -Infinity;

    /** The touch is over, or is something else's. The message goes back to its place. */
    function end() {
      if (touch) {
        delete touch.row.dataset.sliding;
        touch.row.style.removeProperty("--slid");
      }
      touch = null;
    }

    function down(event: PointerEvent) {
      end(); // a second finger: the page is being zoomed
      const row = (event.target as Element).closest<HTMLElement>("[data-place]");
      const zoomed = (window.visualViewport?.scale ?? 1) > 1.01;
      if (!row || !event.isPrimary || event.pointerType === "mouse" || zoomed) return;
      if (event.clientX < EDGE) return;
      touch = {
        pointer: event.pointerId,
        row,
        place: Number(row.dataset.place),
        x: event.clientX,
        y: event.clientY,
        since: event.timeStamp,
        slid: null,
      };
    }

    function move(event: PointerEvent) {
      if (!touch || event.pointerId !== touch.pointer) return;
      const x = event.clientX - touch.x;
      const y = event.clientY - touch.y;
      if (touch.slid === null) {
        if (Math.hypot(x, y) <= UNDECIDED) return;
        const held = event.timeStamp - touch.since > HELD;
        const selecting = getSelection()?.isCollapsed === false;
        // In doubt it is a scroll: a slide is clearly sideways.
        if (x < 1.5 * Math.abs(y) || held || selecting) return end();
        touch.row.dataset.sliding = "";
      }
      touch.slid = Math.max(0, Math.min(FARTHEST, x));
      touch.row.style.setProperty("--slid", String(touch.slid));
    }

    function up(event: PointerEvent) {
      if (!touch || event.pointerId !== touch.pointer) return;
      const { place, slid } = touch;
      end();
      if (slid === null) return;
      slidAt = event.timeStamp;
      // Right here: a phone opens the keyboard only for what the finger itself did.
      if (slid >= REPLIES) reply.current(place);
    }

    /** Letting go of a message that was slid presses nothing in it. */
    function click(event: MouseEvent) {
      if (event.timeStamp - slidAt > 100) return; // another touch, not this one
      event.preventDefault();
      event.stopPropagation();
    }

    const off = new AbortController();
    const { signal } = off;
    box.addEventListener("pointerdown", down, { signal });
    box.addEventListener("pointermove", move, { signal });
    box.addEventListener("pointerup", up, { signal });
    box.addEventListener("pointercancel", end, { signal });
    box.addEventListener("contextmenu", end, { signal }); // the browser took it for a hold
    box.addEventListener("click", click, { signal, capture: true });
    return () => off.abort();
  }, [list]);
}
