// The list of categorias that the casa keeps, in the Painel, and what can be done to one of them.
//
// Merging two has no undo. Whoever does it is told how many lançamentos move, and that number goes
// along: when it is another one by then nothing is done, and they decide on the new one.
import type { ComponentChildren } from "preact";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "preact/hooks";
import {
  addCategory,
  categories,
  changeCategory,
  mergeCategory,
  Refused,
  removeCategory,
  unfit,
  words,
} from "./api";
import type { Categories, Category, MergeOffer } from "./api-types";
import { cotasFollow } from "./cotas";
import { Field } from "./field";
import type { Panel } from "./painel";

const LONGEST_NAME = 60;
const LONGEST_DESCRIPTION = 200;

const lancamentos = (count: number) =>
  `${count.toLocaleString("pt-BR")} lançamento${count === 1 ? "" : "s"}`;

/** All that has it, also what counts nowhere: the excluded, which can come back, the pending, and the fixos. */
const all = ({ entries, others, fixos }: Category) => entries + others + fixos;

const things = ({ entries, others, fixos }: Category) =>
  [
    entries + others > 0 && lancamentos(entries + others),
    fixos > 0 && `${fixos} fixo${fixos === 1 ? "" : "s"}`,
  ]
    .filter(Boolean)
    .join(" e ");
/** What moves, as a name for it. */
const named = ({ entries, others, fixos }: Category) =>
  !fixos ? "os lançamentos" : entries + others ? "os lançamentos e os fixos" : "os fixos";

/** Why it was not done. */
export const why = (problem: unknown) =>
  problem instanceof Refused && problem.status === 0
    ? "Sem conexão com o nheww. Tente de novo quando ela voltar."
    : words(problem);

/** What merging one into another does, for whoever is about to do it. */
function whatMoves(source: Category, into: Category): string {
  const { others } = source;
  const count = source.entries + others;
  let what = `${source.name} não tem lançamentos`;
  if (all(source)) what = `${things(source)} ${all(source) === 1 ? "vai" : "vão"} para ${into.name}`;
  if (others === 1) what += count === 1 && !source.fixos ? " (pendente ou excluído)" : " (1 está pendente ou excluído)";
  if (others > 1) what += ` (${others} estão pendentes ou excluídos)`;
  return `${what}. ${source.name} sai da lista.${cotasFollow(source, into)} Não dá para desfazer.`;
}

// --- the list ----------------------------------------------------------------------------------------

export function CategoryList({ panel }: { panel: Panel }) {
  const { seen } = panel.categories;
  const [open, setOpen] = useState<number | "new">(); // the id of the one in the dialog
  const [done, setDone] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);

  const show = (which: number | "new") => {
    setDone("");
    setOpen(which);
  };
  const close = () => {
    setOpen(undefined);
    // The one it was opened from is not on the list any more.
    if (document.activeElement === document.body) heading.current?.focus({ preventScroll: true });
  };
  return (
    <>
      <h1 tabIndex={-1} ref={heading}>
        Categorias
      </h1>
      <p class="note">O nheww só usa estas categorias. Quando nenhuma serve, ele pergunta.</p>
      <p class="done" role="status">
        {done}
      </p>
      {seen ? (
        <>
          <button type="button" class="main" onClick={() => show("new")}>
            Nova categoria
          </button>
          <ul class="kept-list" aria-label="Categorias">
            {seen.categories.map((one) => (
              <li key={one.id}>
                <button type="button" onClick={() => show(one.id)}>
                  <b>{one.name}</b>{" "}
                  <span class="note">{one.entries ? lancamentos(one.entries) : "Nenhum lançamento"}</span>{" "}
                  {one.description && <span class="note">{one.description}</span>}
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : (
        !panel.categories.problem && <p class="note">Carregando…</p>
      )}
      {open !== undefined && seen && (
        <CategoryDialog
          one={open === "new" ? null : seen.categories.find(({ id }) => id === open)}
          list={seen.categories}
          onList={(list, said) => {
            panel.categories.take(list);
            setDone(said);
          }}
          onClose={close}
        />
      )}
    </>
  );
}

interface DialogProps {
  one: Category | null | undefined; // as it is now; null: a new one; undefined: it is gone
  list: Category[];
  onList: (list: Categories, said: string) => void; // it was done, and this is the list now
  onClose: () => void;
}

function CategoryDialog({ one, list, onList, onClose }: DialogProps) {
  const [step, setStep] = useState<"edit" | "merge" | "remove">("edit");
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const id = useId();
  useLayoutEffect(() => dialog.current!.showModal(), []);
  useLayoutEffect(() => heading.current!.focus(), [step]); // not a field, as in edit.tsx

  const close = () => dialog.current!.close(); // the focus goes back to where it was
  const finish = (now: Categories, said = "") => {
    onList(now, said);
    close();
  };
  const verb = step === "merge" ? "Juntar" : "Remover";
  let title = "Nova categoria";
  if (one !== null) title = step === "edit" || !one ? "Editar categoria" : `${verb} ${one.name}${step === "merge" ? " com outra" : ""}`;
  return (
    <dialog ref={dialog} class="edit" aria-labelledby={id} onClose={onClose}>
      <h2 id={id} ref={heading} tabIndex={-1}>
        {title}
      </h2>
      {one === undefined ? (
        <>
          <p role="alert">Esta categoria não está mais na lista.</p>
          <div class="buttons">
            <button type="button" class="main" onClick={close}>
              Fechar
            </button>
          </div>
        </>
      ) : step === "edit" || !one ? (
        <CategoryForm one={one} onDone={finish} onCancel={close}>
          {one && (
            <div class="actions">
              {list.length > 1 && (
                <button type="button" onClick={() => setStep("merge")}>
                  Juntar com outra
                </button>
              )}
              {(list.length > 1 || !all(one)) && (
                <button type="button" class="danger" onClick={() => setStep("remove")}>
                  Remover
                </button>
              )}
            </div>
          )}
        </CategoryForm>
      ) : (
        <Leave one={one} list={list} verb={verb} onDone={finish} onBack={() => setStep("edit")} />
      )}
    </dialog>
  );
}

interface FormProps {
  one: Category | null;
  onDone: (list: Categories) => void;
  onCancel: () => void;
  children: ComponentChildren;
}

function CategoryForm({ one, onDone, onCancel, children }: FormProps) {
  // Only what was typed: the rest is as it is now, also when the other person changes it meanwhile.
  const [typed, setTyped] = useState<{ name?: string; description?: string }>({});
  const [wrong, setWrong] = useState<{ field?: string; error: string }>();
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  const name = typed.name ?? one?.name ?? "";
  const description = typed.description ?? one?.description ?? "";

  async function save(event: Event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setWrong(undefined);
    try {
      const given = { name, description };
      onDone(await (one ? changeCategory(one.id, given) : addCategory(given)));
    } catch (problem) {
      setWrong({ field: unfit(problem), error: why(problem) });
      if (unfit(problem)) input.current?.focus();
      setBusy(false);
    }
  }
  return (
    <form method="post" noValidate onSubmit={save}>
      <Field
        label="Nome"
        value={name}
        onValue={(text) => setTyped({ ...typed, name: text })}
        input={input}
        maxLength={LONGEST_NAME}
        error={wrong?.field ? wrong.error : undefined}
        autocomplete="off"
      />
      <div class="field">
        <label for={id}>O que entra nessa categoria</label>
        <textarea
          id={id}
          rows={3}
          value={description}
          maxLength={LONGEST_DESCRIPTION}
          aria-describedby={`${id}-note`}
          onInput={(event) => setTyped({ ...typed, description: event.currentTarget.value })}
        />
        <p id={`${id}-note`} class="note">
          Ajuda o nheww a escolher a categoria certa.
        </p>
      </div>
      {wrong && !wrong.field && (
        <p class="error" role="alert">
          {wrong.error}
        </p>
      )}
      <div class="buttons">
        <button type="submit" class="main" aria-disabled={busy}>
          {busy ? "Salvando…" : "Salvar"}
        </button>
        <button type="button" onClick={onCancel}>
          Cancelar
        </button>
      </div>
      {children}
    </form>
  );
}

interface LeaveProps {
  one: Category;
  list: Category[];
  verb: "Juntar" | "Remover";
  onDone: (list: Categories, said: string) => void;
  onBack: () => void;
}

/** One goes off the list, and what it has goes to another. Only one that has nothing just goes. */
function Leave({ one, list, verb, onDone, onBack }: LeaveProps) {
  const [chosen, setChosen] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const id = useId();
  const plain = verb === "Remover" && !all(one);
  const into = list.find((other) => other.id !== one.id && String(other.id) === chosen);

  async function leave() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (plain) onDone(await removeCategory(one.id), `${one.name} saiu da lista.`);
      else if (into) {
        const now = await mergeCategory(one.id, { into: into.id, seen: all(one) });
        const where = all(one) ? ` ${named(one)[0]!.toUpperCase()}${named(one).slice(1)} foram para ${into.name}.` : "";
        onDone(now, `${one.name} saiu da lista.${where}`);
      }
    } catch (problem) {
      setError(why(problem));
      setBusy(false);
    }
  }
  return (
    <div class="leave">
      {plain ? (
        <p>{one.name} não tem lançamentos. Pode tirar da lista sem perder nenhum.{cotasFollow(one, null)}</p>
      ) : (
        <>
          <div class="field">
            <label for={id}>Para onde vão {named(one)}</label>
            <select id={id} value={chosen} onChange={(event) => setChosen(event.currentTarget.value)}>
              <option value="">Escolha a categoria</option>
              {list
                .filter((other) => other.id !== one.id)
                .map((other) => (
                  <option key={other.id} value={other.id}>
                    {other.name}
                  </option>
                ))}
            </select>
          </div>
          <p aria-live="polite">{into && whatMoves(one, into)}</p>
        </>
      )}
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <div class="buttons">
        <button type="button" onClick={onBack}>
          Voltar
        </button>
        <button type="button" class="danger" disabled={!plain && !into} aria-disabled={busy} onClick={leave}>
          {verb}
        </button>
      </div>
    </div>
  );
}

// --- in the conversa -----------------------------------------------------------------------------------

/** The button that nheww places when it is asked to merge two. A person presses it and confirms. */
export function Merge({ offer }: { offer: MergeOffer }) {
  const [asking, setAsking] = useState<{ source: Category; into: Category }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const start = useRef<HTMLButtonElement>(null);
  const stay = useRef<HTMLButtonElement>(null);
  const back = useRef(false);
  const id = useId();
  const open = asking !== undefined;
  useEffect(() => {
    if (open) stay.current?.focus();
    else if (back.current) start.current?.focus();
    back.current = open;
  }, [open]);

  /** How many there are now, which is what the person confirms. */
  async function look() {
    const { categories: list } = await categories();
    const [source, into] = [offer.source, offer.into].map((one) => list.find(({ id }) => id === one));
    // One that is gone changes the message too, and this button goes with it.
    setAsking(source && into && { source, into });
  }

  async function act(what: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await what();
    } catch (problem) {
      setError(why(problem));
      if (problem instanceof Refused && problem.status === 409) await look().catch(() => setAsking(undefined));
    } finally {
      setBusy(false);
    }
  }

  const problem = error && (
    <p class="error" role="alert">
      {error}
    </p>
  );
  if (!asking) {
    return (
      <div class="answers">
        <button type="button" class="main" ref={start} aria-disabled={busy} onClick={() => act(look)}>
          Juntar
        </button>
        {problem}
      </div>
    );
  }
  const { source, into } = asking;
  return (
    <div
      class="leaving"
      role="alertdialog"
      aria-label={`Juntar ${source.name} com ${into.name}?`}
      aria-describedby={id}
      onKeyDown={(event) => event.key === "Escape" && setAsking(undefined)}
    >
      <p id={id}>{whatMoves(source, into)}</p>
      {problem}
      <div>
        <button type="button" class="main" ref={stay} onClick={() => setAsking(undefined)}>
          Não juntar
        </button>
        <button
          type="button"
          class="danger"
          aria-disabled={busy}
          onClick={() => act(() => mergeCategory(source.id, { into: into.id, seen: all(source) }))}
        >
          Juntar
        </button>
      </div>
    </div>
  );
}
