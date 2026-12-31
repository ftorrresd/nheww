// The list of categorias that the casa keeps, a place of the menu, and what can be done to one of them.
//
// Merging two and removing one have no undo. Whoever does it is told how many lançamentos move or lose it, and those
// numbers go along: when they are others by then nothing is done, and they decide on the new ones.
import type { ComponentChildren } from "preact";
import { useEffect, useId, useRef, useState } from "preact/hooks";
import {
  addCategory,
  categories,
  changeCategory,
  mergeCategory,
  Refused,
  removeCategory,
  unfit,
  why,
} from "./api";
import type { Categories, Category, Held, MergeOffer } from "./api-types";
import { cotasFollow } from "./cotas";
import { Field } from "./field";
import { Frame, Gone, Listed, type OpenedProps } from "./form";
import { CategoryIcon } from "./icons";
import type { Panel } from "./painel";

const LONGEST_NAME = 60;
const LONGEST_DESCRIPTION = 200;

const lancamentos = (count: number) =>
  `${count.toLocaleString("pt-BR")} lançamento${count === 1 ? "" : "s"}`;

/** All that has it, also what counts nowhere: the excluded, which can come back, the pending, and the fixos. */
const all = ({ entries, others, fixos }: Held) => entries + others + fixos;

const things = ({ entries, others, fixos }: Held) =>
  [
    entries + others > 0 && lancamentos(entries + others),
    fixos > 0 && `${fixos} fixo${fixos === 1 ? "" : "s"}`,
  ]
    .filter(Boolean)
    .join(" e ");
const capital = (text: string) => text[0]!.toUpperCase() + text.slice(1);
/** What moves, as a name for it. */
const named = ({ entries, others, fixos }: Held) =>
  !fixos ? "os lançamentos" : entries + others ? "os lançamentos e os fixos" : "os fixos";

/** "3 lançamentos vão para Mercado (1 está pendente ou excluído)." */
function move(held: Held, into: Category): string {
  const { others } = held;
  let what = `${things(held)} ${all(held) === 1 ? "vai" : "vão"} para ${into.name}`;
  if (others === 1) what += all(held) === 1 ? " (pendente ou excluído)" : " (1 está pendente ou excluído)";
  if (others > 1) what += ` (${others} estão pendentes ou excluídos)`;
  return `${what}.`;
}

/** What merging one into another does, for whoever is about to do it. */
function whatMoves(source: Category, into: Category): string {
  const what = all(source) ? move(source, into) : `${source.name} não tem lançamentos.`;
  return `${what} ${source.name} sai da lista.${cotasFollow(source, into)} Não dá para desfazer.`;
}

/** What removing one does, before anybody chooses where the rest goes. */
function whatLeaves(one: Category): string {
  const { lose, need } = one.leaving;
  const [losing, needing] = [all(lose), all(need)];
  if (needing) {
    const rest = losing ? ` Mais ${things(lose)} só ${losing === 1 ? "deixa" : "deixam"} de ter ${one.name}.` : "";
    return `${things(need)} ${needing === 1 ? "ficaria" : "ficariam"} sem categoria.${rest}`;
  }
  if (!losing) return `${one.name} não tem nenhum lançamento.${cotasFollow(one, null)}`;
  const what = losing === 1 ? "deixa de ter essa categoria. O resto dele não muda." : "deixam de ter essa categoria. O resto deles não muda.";
  return `${things(lose)} ${what} ${one.name} sai da lista.${cotasFollow(one, null)} Não dá para desfazer.`;
}

/** And once somebody chose. */
function whatGoes(one: Category, into: Category): string {
  const cotas = cotasFollow(one, into, all(one.leaving.lose) > 0);
  return `${move(one.leaving.need, into)} ${one.name} sai da lista.${cotas} Não dá para desfazer.`;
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
                  <CategoryIcon of={one.name} />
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

/** The form of one that a line of the conversa is about (opening.tsx). */
export function CategoryOpened({ panel, id, remove, onClose }: OpenedProps) {
  return (
    <Listed all={panel.categories} onClose={onClose}>
      {({ seen, close }) => (
        <CategoryDialog
          one={seen.categories.find((one) => one.id === id)}
          list={seen.categories}
          first={remove ? "remove" : "edit"}
          onList={(list) => panel.categories.take(list)}
          onClose={close}
        />
      )}
    </Listed>
  );
}

interface DialogProps {
  one: Category | null | undefined; // as it is now; null: a new one; undefined: it is gone
  list: Category[];
  first?: "edit" | "remove"; // the step it opens at
  onList: (list: Categories, said: string) => void; // it was done, and this is the list now
  onClose: () => void;
}

function CategoryDialog({ one, list, first = "edit", onList, onClose }: DialogProps) {
  const [step, setStep] = useState<"edit" | "merge" | "remove">(first);
  const dialog = useRef<HTMLDialogElement>(null);

  const close = () => dialog.current!.close(); // the focus goes back to where it was
  const finish = (now: Categories, said = "") => {
    onList(now, said);
    close();
  };
  const verb = step === "merge" ? "Juntar" : "Remover";
  let title = "Nova categoria";
  if (one !== null) title = step === "edit" || !one ? "Editar categoria" : `${verb} ${one.name}${step === "merge" ? " com outra" : ""}`;
  return (
    <Frame {...{ dialog, title, onClose }} step={step}>
      {one === undefined ? (
        <Gone said="Esta categoria não está mais na lista." onClose={close} />
      ) : step === "edit" || !one ? (
        <CategoryForm one={one} onDone={finish} onCancel={close}>
          {one && (
            <div class="actions">
              {list.length > 1 && (
                <button type="button" onClick={() => setStep("merge")}>
                  Juntar com outra
                </button>
              )}
              {(list.length > 1 || !all(one.leaving.need)) && (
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
    </Frame>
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

/** One goes off the list, and what it has goes to another. Of one that is removed only what would have none goes
 * there, and nobody chooses when nothing would. */
function Leave({ one, list, verb, onDone, onBack }: LeaveProps) {
  const [chosen, setChosen] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const id = useId();
  const removing = verb === "Remover";
  const { need, lose } = one.leaving;
  const plain = removing && !all(need);
  const going: Held = removing ? need : one;
  const into = list.find((other) => other.id !== one.id && String(other.id) === chosen);

  async function leave() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (removing && (plain || into)) {
        const now = await removeCategory(one.id, { into: plain ? null : into!.id, seen: one.leaving });
        const what = all(lose) ? "O que ficaria sem categoria foi" : `${capital(named(need))} foram`;
        onDone(now, `${one.name} saiu da lista.${plain ? "" : ` ${what} para ${into!.name}.`}`);
      } else if (into) {
        const now = await mergeCategory(one.id, { into: into.id, seen: all(one) });
        const where = all(one) ? ` ${capital(named(one))} foram para ${into.name}.` : "";
        onDone(now, `${one.name} saiu da lista.${where}`);
      }
    } catch (problem) {
      setError(why(problem));
      setBusy(false);
    }
  }
  return (
    <div class="leave">
      {removing && <p aria-live="polite">{whatLeaves(one)}</p>}
      {!plain && (
        <>
          <div class="field">
            <label for={id}>Para onde vão {named(going)}</label>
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
          <p aria-live="polite">{into && (removing ? whatGoes : whatMoves)(one, into)}</p>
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
