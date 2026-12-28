import { useEffect, useRef } from "preact/hooks";

/** The heading of a page. It takes the focus when the page opens, so that a screen reader says
 * where one is and the next Tab starts there. */
export function Title({ children }: { children: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    document.title = `${children} · nheww`;
    heading.current?.focus();
  }, [children]);
  return (
    <h1 ref={heading} tabIndex={-1}>
      {children}
    </h1>
  );
}
