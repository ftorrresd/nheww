import type { RefObject } from "preact";
import { useEffect, useState } from "preact/hooks";

/** Keep an element that fills the screen on the part of it the keyboard leaves. Android makes the
 * page smaller by itself (interactive-widget in index.html). An iPhone lays the keyboard over the
 * page, and may push the page up under the top of the screen. */
export function useVisibleScreen(element: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const visible = window.visualViewport;
    if (!visible) return;
    const fit = () => {
      if (!element.current) return; // the page went, and this is only on its way out
      const { style, dataset } = element.current;
      const covered = visible.scale < 1.01 && innerHeight - visible.height > 100;
      style.height = covered ? `${visible.height}px` : "";
      style.top = covered ? `${visible.offsetTop}px` : "";
      // Zoomed in, a finger moves the page in every direction.
      if (visible.scale > 1.01) dataset.zoomed = "";
      else delete dataset.zoomed;
      if (covered) dataset.keyboard = "";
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

// The same width is in styles/shell.css.
const broad = matchMedia("(min-width: 851px)");

/** Is there room for the rail? Without it, what is in it is a menu (shell.tsx). */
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
