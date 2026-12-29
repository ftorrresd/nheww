// Something over the whole app, with a way out of it: a picture opened large, the camera, what can
// be done with a message. It is put beside the page and not inside it, so that touches in it are not touches on a message.
import { type ComponentChildren, render } from "preact";
import { useLayoutEffect, useRef } from "preact/hooks";

/** With a `look`, the page shows behind it, darker, and pressing there closes it. `shut` is what that is called;
 * without it the content has a button of its own that closes it. */
interface Through {
  look: string;
  shut?: string;
}

/** `content` is given what closes it. Esc and an Android phone's "back" close it too. */
export function overlay(
  label: string,
  content: (close: () => void) => ComponentChildren,
  through?: Through,
) {
  const place = document.body.appendChild(document.createElement("div"));
  const gone = () => {
    render(null, place);
    place.remove();
  };
  render(<Overlay {...{ label, content, gone, through }} />, place);
}

interface Props {
  label: string;
  content: (close: () => void) => ComponentChildren;
  gone: () => void;
  through?: Through;
}

function Overlay({ label, content, gone, through }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const close = () => dialog.current?.close(); // the focus goes back to where it was
  useLayoutEffect(() => dialog.current!.showModal(), []);
  if (through) {
    return (
      <dialog
        ref={dialog}
        class={through.look}
        aria-label={label}
        onClose={gone}
        onClick={(event) => event.target === dialog.current && close()} // beside what is in it
      >
        {content(close)}
        {through.shut && <button type="button" class="shut" aria-label={through.shut} onClick={close} />}
      </dialog>
    );
  }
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
