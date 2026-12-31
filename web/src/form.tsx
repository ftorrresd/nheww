// What the forms of the Painel share: the dialog each is in, what it says until there is something to fill in,
// and what the person typed, over what the thing is now.
//
// When somebody else changes it meanwhile, what was not touched follows, and for what was the person says
// which one stays before anything is saved.
import type { ComponentChildren, RefObject } from "preact";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "preact/hooks";
import { proposedOf, why } from "./api";
import type { Fresh, Proposed } from "./api-types";
import { CHOOSE_FIRST } from "./field";
import { Icon } from "./icons";
import type { Current, Panel } from "./painel";
import { useAboveKeyboard } from "./screen";
import { inTheMiddle } from "./update";

// --- the dialog -----------------------------------------------------------------------------------------------

interface FrameProps {
  dialog: RefObject<HTMLDialogElement | null>;
  title: string;
  step?: unknown; // of what it asks: another one is read out from its title on
  onClose: () => void;
  children: ComponentChildren;
}

export function Frame({ dialog, title, step, onClose, children }: FrameProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useLayoutEffect(() => dialog.current!.showModal(), []);
  useAboveKeyboard(dialog);
  // Not a field: on a phone that would open the keyboard at once.
  useLayoutEffect(() => heading.current!.focus(), [step]);
  return (
    <dialog ref={dialog} class="edit" aria-labelledby={id} onClose={onClose}>
      <div class="head">
        <h2 id={id} ref={heading} tabIndex={-1}>
          {title}
        </h2>
        <button type="button" class="icon" aria-label="Fechar" onClick={() => dialog.current!.close()}>
          <Icon of="close" />
        </button>
      </div>
      {children}
    </dialog>
  );
}

/** Of a form that a line of the conversa opened, to be completed: it begins at the first of these that is empty.
 * `ready`: the fields are there. */
export function useAtEmpty(dialog: RefObject<HTMLDialogElement | null>, ready: boolean, empty: string | undefined) {
  const begun = useRef(false);
  useEffect(() => {
    if (!ready || begun.current) return;
    begun.current = true;
    const field = empty && dialog.current!.querySelector<HTMLElement>(empty);
    if (!field) return;
    field.focus({ preventScroll: true });
    field.scrollIntoView({ block: "center" });
  });
}

/** Until there is something to fill in: what went wrong, and what can be done about it. */
export function Loading({ error, onRetry, onClose }: { error: string; onRetry: () => void; onClose: () => void }) {
  return (
    <>
      {error ? (
        <p class="error" role="alert">
          {error}
        </p>
      ) : (
        <p class="note">Carregando…</p>
      )}
      <div class="buttons">
        {error && (
          <button type="button" class="main" onClick={onRetry}>
            Tentar de novo
          </button>
        )}
        <button type="button" onClick={onClose}>
          Cancelar
        </button>
      </div>
    </>
  );
}

export const whyOf = (problem: unknown) => (problem ? why(problem) : "");

/** What the form was about is there no more. */
export const Gone = ({ said, onClose }: { said: string; onClose: () => void }) => (
  <>
    <p role="alert">{said}</p>
    <div class="buttons">
      <button type="button" class="main" onClick={onClose}>
        Fechar
      </button>
    </div>
  </>
);

/** All there are, for as long as a form about them is open. -> as they are, and as they were when it opened. */
export function useAsBegun<T extends Fresh>(all: Current<T>) {
  const [begun, setBegun] = useState<T>();
  const { seen, behind } = all;
  useLayoutEffect(() => {
    all.want("all");
    return () => all.want(null);
  }, []);
  useEffect(() => {
    if (!begun && seen && !behind) setBegun(seen);
  });
  return { begun, seen };
}

/** What opens the form of something that a line of the conversa is about. */
export interface OpenedProps {
  panel: Panel;
  id: number;
  remove: boolean; // at the step that removes it
  onClose: () => void;
}

interface ListedProps<T extends Fresh> {
  all: Current<T>;
  onClose: () => void;
  children: (list: { seen: T; close: () => void }) => ComponentChildren;
}

/** A form that is most often opened from the list it is on, and here from elsewhere: it waits for that list. */
export function Listed<T extends Fresh>({ all, onClose, children }: ListedProps<T>) {
  const from = useRef(document.activeElement);
  const dialog = useRef<HTMLDialogElement>(null);
  const { begun, seen } = useAsBegun(all);
  const close = () => {
    // The dialog that waited is gone, and with it where the focus was.
    if (from.current?.isConnected) (from.current as HTMLElement).focus({ preventScroll: true });
    onClose();
  };
  if (begun && seen) return <>{children({ seen, close })}</>;
  return (
    <Frame dialog={dialog} title="Editar" onClose={close}>
      <Loading error={whyOf(all.problem)} onRetry={all.retry} onClose={() => dialog.current!.close()} />
    </Frame>
  );
}

/** What an extrato says of the conta or the cartão that a new form is for. Nothing keeps it. `file`: undefined, and there is nothing to wait for. */
export function useProposed(file: number | undefined) {
  const [says, setSays] = useState<Proposed>();
  const [problem, setProblem] = useState<unknown>();
  const [tries, setTries] = useState(0);
  useEffect(() => {
    if (file === undefined) return;
    let here = true;
    setProblem(undefined);
    proposedOf(file).then(
      (found) => here && setSays(found),
      (refused) => here && setProblem(refused),
    );
    return () => {
      here = false;
    };
  }, [file, tries]);
  return { says, problem, waits: file !== undefined && !says, retry: () => setTries((n) => n + 1) };
}

/** Above the form that came filled in. */
export const FilledIn = ({ file }: { file: string }) => (
  <p class="note">Já preenchi com o que está em {file}. Confira e complete o que faltar.</p>
);

// --- what was typed ---------------------------------------------------------------------------------------------

/** Is it the same, written another way? "50" and "50,00" are. */
export const same = (name: string, one: string, other: string) =>
  ["amount", "limit"].includes(name) ? sameAmount(one, other) : one.trim() === other.trim();

export const sameAmount = (one: string, other: string) => plain(one) === plain(other);
const plain = (text: string) =>
  text.trim() &&
  Number(text.trim().replace(/^R\$/i, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", "."));

interface TheirsProps {
  label: string;
  said: string; // what somebody else made of it
  id?: string;
  onTheirs: () => void;
  onMine: () => void;
}

/** Under a field that both changed. */
export const Theirs = ({ label, said, id, onTheirs, onMine }: TheirsProps) => (
  <div class="theirs">
    <p id={id}>Mudou para {said}</p>
    <button type="button" onClick={onTheirs} aria-label={`Usar ${said}: ${label}`}>
      Usar
    </button>
    <button type="button" onClick={onMine} aria-label={`Manter o meu: ${label}`}>
      Manter o meu
    </button>
  </div>
);

interface Wrong {
  field?: string;
  error: string;
}

/** What the person typed, over how it is now (`is`) and how it was when the form opened (`was`). `what` the form is
 * about: the app does not change to a new version under it. */
export function useTyped<N extends string>(
  what: string,
  is: Record<N, string>,
  was: Record<N, string>,
  before: Partial<Record<N, string>> = {},
) {
  type Values = Record<N, string>;
  const [typed, setTyped] = useState<Partial<Values>>(before);
  const [kept, setKept] = useState<Partial<Values>>({}); // what it became, and the person did not want
  const [wrong, setWrong] = useState<Wrong>();
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const value = { ...is, ...typed } as Values;
  const changed = (Object.keys(is) as N[]).filter((name) => !same(name, value[name], is[name]));
  /** Typed here, and changed by someone else to something else. */
  const disputed = changed.filter((name) => is[name] !== was[name] && kept[name] !== is[name]);
  const editing = changed.length > 0;
  useEffect(() => {
    inTheMiddle(what, editing);
    return () => inTheMiddle(what, false);
  }, [editing]);
  useLayoutEffect(() => {
    if (wrong?.field) form.current!.querySelector<HTMLElement>("[aria-invalid=true]")?.focus();
  }, [wrong]);
  return {
    ...{ value, changed, disputed, wrong, setWrong, busy, setBusy, form },
    type: (name: N) => (text: string) => {
      setTyped((had) => ({ ...had, [name]: text }));
      setWrong((had) => (had?.field === name ? undefined : had));
    },
    errorOf: (name: N) => (wrong?.field === name ? wrong.error : undefined),
    /** Nothing is saved before the person says what stays in each of the disputed ones. */
    settled(): boolean {
      if (!disputed.length) return true;
      setWrong({ error: CHOOSE_FIRST });
      form.current!.querySelector<HTMLElement>(".theirs button")?.focus();
      return false;
    },
    theirs(name: N, label: string, said: string) {
      if (!disputed.includes(name)) return null;
      return (
        <Theirs
          {...{ label, said }}
          onTheirs={() => setTyped(({ [name]: _, ...rest }) => rest as Partial<Values>)}
          onMine={() => setKept((had) => ({ ...had, [name]: is[name] }))}
        />
      );
    },
  };
}
