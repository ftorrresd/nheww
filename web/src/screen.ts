import type { RefObject } from "preact";
import { useEffect, useState } from "preact/hooks";

const TYPED = "textarea, select, input:not([type=checkbox], [type=radio])";
const KEYBOARD = 120; // px: no bar of a browser that comes and goes is as high

/** Keep an element that fills the screen on the part of it the keyboard leaves. Android makes the
 * page smaller by itself (interactive-widget in index.html). An iPhone lays the keyboard over the
 * page, and may push the page up under the top of the screen. While it is there, data-keyboard says so. */
export function useVisibleScreen(element: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const visible = window.visualViewport;
    if (!visible) return;
    const highest = new Map<number, number>(); // the page has been, by its width
    const fit = () => {
      if (!element.current) return; // the page went, and this is only on its way out
      const { style, dataset } = element.current;
      const covered = visible.scale < 1.01 && innerHeight - visible.height > 100;
      style.height = covered ? `${visible.height}px` : "";
      style.top = covered ? `${visible.offsetTop}px` : "";
      // Zoomed in, a finger moves the page in every direction.
      if (visible.scale > 1.01) dataset.zoomed = "";
      else delete dataset.zoomed;
      highest.set(innerWidth, Math.max(highest.get(innerWidth) ?? 0, innerHeight));
      const shrunk = highest.get(innerWidth)! - innerHeight > KEYBOARD && finger.matches && !!document.activeElement?.matches(TYPED);
      if (covered || shrunk) dataset.keyboard = "";
      else delete dataset.keyboard;
      if (visible.scale < 1.01 && visible.height < 340) dataset.low = "";
      else delete dataset.low;
    };
    fit();
    visible.addEventListener("resize", fit);
    visible.addEventListener("scroll", fit);
    return () => {
      visible.removeEventListener("resize", fit);
      visible.removeEventListener("scroll", fit);
    };
  }, [element]);
}

/** The same for a form, which is at the foot of the screen: on an iPhone it goes on top of the keyboard. */
export function useAboveKeyboard(form: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const visible = window.visualViewport;
    if (!visible) return;
    const fit = () => {
      const covered = visible.scale < 1.01 ? innerHeight - visible.height - visible.offsetTop : 0;
      form.current?.style.setProperty("--covered", `${covered > KEYBOARD ? covered : 0}px`);
      form.current?.style.setProperty("--over", `${covered > KEYBOARD ? visible.offsetTop : 0}px`);
    };
    fit();
    visible.addEventListener("resize", fit);
    visible.addEventListener("scroll", fit);
    return () => {
      visible.removeEventListener("resize", fit);
      visible.removeEventListener("scroll", fit);
    };
  }, [form]);
}

const finger = matchMedia("(pointer: coarse)");

// The same width is in styles/shell.css.
const broad = matchMedia("(min-width: 941px)");

/** Is there room for the rail? Without it there are tabs, and a menu (shell.tsx). */
export function useRail(): boolean {
  const [there, setThere] = useState(broad.matches);
  useEffect(() => {
    const changed = () => setThere(broad.matches);
    changed();
    broad.addEventListener("change", changed);
    return () => broad.removeEventListener("change", changed);
  }, []);
  return there;
}
