// Something over the whole app, with a way out of it: a picture opened large, the camera. It is
// put beside the page and not inside it, so that touches in it are not touches on a message.
import { type ComponentChildren, render } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";

/** `content` is given what closes it. Esc and an Android phone's "back" close it too. */
export function overlay(label: string, content: (close: () => void) => ComponentChildren) {
  const place = document.body.appendChild(document.createElement("div"));
  const gone = () => {
    render(null, place);
    place.remove();
  };
  render(<Overlay {...{ label, content, gone }} />, place);
}

interface Props {
  label: string;
  content: (close: () => void) => ComponentChildren;
  gone: () => void;
}

function Overlay({ label, content, gone }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close(); // the focus goes back to where it was
  useLayoutEffect(() => dialog.current!.showModal(), []);
  return (
    <dialog ref={dialog} class="overlay" aria-label={label} onClose={gone}>
      <button type="button" class="close" aria-label="Fechar" onClick={close}>
        <svg aria-hidden="true" viewBox="0 0 20 20" width="20" height="20">
          <path d="M4 4l12 12M16 4L4 16" />
        </svg>
      </button>
      {content(close)}
    </dialog>
  );
}
