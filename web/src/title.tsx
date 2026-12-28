import { useEffect, useRef } from "preact/hooks";

/** The heading of a page. It takes the focus when the page opens, so that a screen reader says
 * where one is and the next Tab starts there. `shown`: false while another page lies over this one. */
export function Title({ children, shown = true }: { children: string; shown?: boolean }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (!shown) return;
    document.title = `${children} · nheww`;
    heading.current?.focus();
  }, [children, shown]);
  return (
    <h1 ref={heading} tabIndex={-1}>
      {children}
    </h1>
  );
}
