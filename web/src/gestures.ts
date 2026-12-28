// What a finger does on a message. Every gesture on the messages is told apart here, in one place,
// because they begin the same way: a finger comes down, and only what it does next says whether
// the person is scrolling, sliding the message or holding it. The right button of a mouse is here too.
import type { RefObject } from "preact";
import { useEffect, useRef } from "preact/hooks";

const UNDECIDED = 8; // pixels a finger moves before it means anything
const REPLIES = 56; // pixels a message has to be slid to be replied to
const FARTHEST = 72;
const EDGE = 30; // pixels from the side of the screen, where the browser's "back" begins
const HELD = 450; // ms a finger rests; phones take some 500 for a hold of their own

const ROW = "[data-place], [data-sending]";

interface Touch {
  pointer: number;
  row: HTMLElement;
  x: number;
  y: number;
  slides: boolean;
  held: ReturnType<typeof setTimeout>;
  /** How far the message was slid; null until the finger showed that this is what it does. */
  slid: number | null;
}

/** The gestures on the messages inside `list`: an element with `data-place` is one, and one with
 * `data-sending` waits to be sent. A deleted one has nothing to be done with.
 *
 * `onOptions` is told of a message that is held (true) or pressed with the right button (false), and
 * answers whether it has any.
 *
 * Scrolling belongs to the browser (`touch-action` in the style sheet): when it takes a touch for
 * a scroll it cancels the pointer, and so ends whatever was going on here. */
export function useGestures(
  list: RefObject<HTMLElement | null>,
  onReply: (place: number) => void,
  onOptions: (row: HTMLElement, held: boolean) => boolean,
) {
  const reply = useRef(onReply);
  reply.current = onReply;
  const options = useRef(onOptions);
  options.current = onOptions;

  useEffect(() => {
    const box = list.current!;
    let touch: Touch | null = null;
    let slidAt = -Infinity;

    /** The touch is over, or is something else's. The message goes back to its place. */
    function end() {
      if (touch) {
        clearTimeout(touch.held);
        delete touch.row.dataset.sliding;
        touch.row.style.removeProperty("--slid");
      }
      touch = null;
    }

    function hold(row: HTMLElement) {
      end();
      options.current(row, true);
    }

    function down(event: PointerEvent) {
      end(); // a second finger: the page is being zoomed
      const row = (event.target as Element).closest<HTMLElement>(ROW);
      const zoomed = (window.visualViewport?.scale ?? 1) > 1.01;
      if (!row || !event.isPrimary || event.pointerType === "mouse" || zoomed) return;
      touch = {
        pointer: event.pointerId,
        row,
        x: event.clientX,
        y: event.clientY,
        slides: event.clientX >= EDGE && row.dataset.place !== undefined && !row.matches(".deleted"),
        held: setTimeout(hold, HELD, row),
        slid: null,
      };
    }

    function move(event: PointerEvent) {
      if (!touch || event.pointerId !== touch.pointer) return;
      const x = event.clientX - touch.x;
      const y = event.clientY - touch.y;
      if (touch.slid === null) {
        if (Math.hypot(x, y) <= UNDECIDED) return;
        clearTimeout(touch.held);
        const selecting = getSelection()?.isCollapsed === false;
        // In doubt it is a scroll: a slide is clearly sideways.
        if (x < 1.5 * Math.abs(y) || !touch.slides || selecting) return end();
        touch.row.dataset.sliding = "";
      }
      touch.slid = Math.max(0, Math.min(FARTHEST, x));
      touch.row.style.setProperty("--slid", String(touch.slid));
    }

    function up(event: PointerEvent) {
      if (!touch || event.pointerId !== touch.pointer) return;
      const { slid } = touch;
      const place = Number(touch.row.dataset.place);
      end();
      if (slid === null) return;
      slidAt = event.timeStamp;
      // Right here: a phone opens the keyboard only for what the finger itself did.
      if (slid >= REPLIES) reply.current(place);
    }

    /** The right button, the menu key of a keyboard, and Android's own idea of a hold. */
    function menu(event: MouseEvent) {
      if (touch) {
        event.preventDefault(); // the browser was faster
        return touch.slid === null ? hold(touch.row) : undefined;
      }
      const at = event.target as Element;
      const row = at.closest<HTMLElement>(ROW);
      // What the browser has for a link, and for words that are selected, is worth more.
      if (!row || at.closest("a") || getSelection()?.isCollapsed === false) return;
      if (options.current(row, false)) event.preventDefault();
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
    box.addEventListener("contextmenu", menu, { signal });
    box.addEventListener("click", click, { signal, capture: true });
    return () => {
      end();
      off.abort();
    };
  }, [list]);
}
