// The cotas of a month in the Painel, and the form of one. What each has used comes from the program
// (cotas.py); here it is put into words, because a colour alone tells nobody that the money is ending.
//
// The form is as the one of a lançamento (edit.tsx): it holds the cota as it is now and, apart from it,
// only what the person typed. When somebody else changes the cota meanwhile, what was not touched follows,
// and for what was the person says which one stays.
import type { ComponentChildren } from "preact";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "preact/hooks";
import { addCota, changeCota, cotaNow, Refused, removeCota, unfit, words } from "./api";
import type { Cotas, CotaShown, CotaTerms, CotaUse, Painel } from "./api-types";
import { lettersOf } from "./field";
import { cameBack, type Panel, positive } from "./painel";
import { monthName } from "./periods";
import { inTheMiddle } from "./update";

/** "5.700": the cents of a limit are most often none. */
const round = (amount: string) => amount.replace(/,00$/, "");

/** The bar, with a small mark for how far the month is (`gone`, of 1000). All it says is in words
 * beside it. */
export function Meter({ use, gone }: { use: CotaUse; gone?: number }) {
  return (
    <span class="meter" aria-hidden="true">
      <span class="used" style={{ width: `${use.size / 10}%` }} />
      {gone !== undefined && <span class="today" style={{ left: `${gone / 10}%` }} />}
    </span>
  );
}

const Reais = () => <span class="hidden">R$ </span>;

/** What is left of one, or how much it was exceeded by. */
function Left({ use, running }: { use: CotaUse; running: boolean }) {
  const { left } = use;
  if (left === "0,00") return <>A cota acabou</>;
  if (left.startsWith("-")) {
    return (
      <>
        <Reais />
        <span>{positive(left)}</span> acima da cota
      </>
    );
  }
  return (
    <>
      {running ? "restam" : "sobraram"} <Reais />
      <span>{left}</span>
    </>
  );
}

interface CotaListProps {
  panel: Panel;
  seen: Painel;
  onEdit: (which: number | "new") => void;
}

/** The part of the Painel with the cotas of the month it shows. */
export function CotaList({ panel, seen, onEdit }: CotaListProps) {
  const { cotas, period, month_gone } = seen;
  const id = useId();
  if (!cotas) return null;
  const { each, outside } = cotas;
  const running = period.state === "running";
  const listOf = (of: string) => `#/painel/${period.text}/${of}`;
  const edit = (which: number | "new") => {
    panel.tellOfCota("");
    onEdit(which);
  };
  const row = (one: CotaShown) => {
    const open = panel.cota === one.id;
    const { state } = one;
    return (
      <li key={one.id} class={running || state === "over" ? state : undefined}>
        <button
          type="button"
          class="cota"
          aria-expanded={open}
          onClick={() => panel.openCota(open ? null : one.id)}
        >
          <span class="name">{one.name}</span>{" "}
          <span class="left">
            <Left use={one} running={running} />
          </span>
          <Meter use={one} gone={running ? month_gone : undefined} />{" "}
          <span class="says">
            {cameBack(one.spent) && "voltou "}
            <Reais />
            {positive(one.spent)} de <Reais />
            {round(one.limit)}
            {running && state === "near" && (
              <>
                , <b class="how">perto do limite</b>
              </>
            )}
          </span>
        </button>
        {open && (
          <div class="links">
            <a class="link" href={listOf(one.of)} data-of={one.of}>
              Ver lançamentos
            </a>
            {running && (
              <button type="button" class="link" onClick={() => edit(one.id)} aria-label={`Editar a cota de ${one.name}`}>
                Editar
              </button>
            )}
          </div>
        )}
      </li>
    );
  };
  return (
    <section class="cotas" aria-labelledby={id}>
      <div class="head">
        <h2 id={id}>Cotas</h2>
        {running && (
          <button type="button" class="link" onClick={() => edit("new")}>
            Nova cota
          </button>
        )}
      </div>
      <p class="done" role="status">
        {panel.said}
      </p>
      {each.length === 0 ? (
        <p class="note">
          Escolha quanto vocês querem gastar por mês em uma ou mais categorias. O nheww avisa quando
          estiver perto do limite.
        </p>
      ) : (
        <>
          {running && <p class="note">O traço mostra em que ponto do mês estamos.</p>}
          <ul aria-label="Cotas">{each.map(row)}</ul>
        </>
      )}
      {outside && (
        <a class="no-cota" href={listOf(outside.of)} data-of={outside.of}>
          <span>Fora das cotas</span>{" "}
          <b>
            {cameBack(outside.amount) && "voltou "}
            <Reais />
            {positive(outside.amount)}
          </b>{" "}
          <span class="note">{outside.name}</span>
        </a>
      )}
    </section>
  );
}

// --- the form ------------------------------------------------------------------------------------------

type Name = "limit" | "categories";
interface Values {
  limit: string;
  categories: number[];
}

const same = {
  limit: (one: string, other: string) => plain(one) === plain(other),
  categories: (one: number[], other: number[]) =>
    one.length === other.length && one.every((id) => other.includes(id)),
};
const plain = (text: string) =>
  text.trim() &&
  Number(text.trim().replace(/^R\$/i, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", "."));

const why = (problem: unknown) =>
  problem instanceof Refused && problem.status === 0
    ? "Sem conexão com o nheww. Tente de novo quando ela voltar."
    : words(problem);

interface DialogProps {
  panel: Panel;
  which: number | "new";
  onClose: (gone: boolean) => void; // `gone`: with its cota, what it was opened from goes too
}

export function CotaDialog({ panel, which, onClose }: DialogProps) {
  const [removing, setRemoving] = useState(false);
  const [begun, setBegun] = useState<Cotas>();
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const removed = useRef(false);
  const id = useId();
  const { seen, behind, problem } = panel.cotas;
  useLayoutEffect(() => {
    dialog.current!.showModal();
    panel.cotas.want("all");
    return () => panel.cotas.want(null);
  }, []);
  useLayoutEffect(() => heading.current!.focus(), [removing]); // not a field, as in edit.tsx
  useEffect(() => {
    if (!begun && seen && !behind) setBegun(seen);
  });

  const close = () => dialog.current!.close(); // the focus goes back to where it was
  const finish = (now: Cotas, said: string) => {
    removed.current = which !== "new" && !find(now);
    panel.tellOfCota(said);
    close();
    panel.cotas.take(now);
  };
  const find = (list: Cotas) => list.cotas.find((one) => one.id === which);
  const now = seen && find(seen);
  const gone = !!begun && which !== "new" && !now;
  if (gone) removed.current = true;
  let title = which === "new" ? "Nova cota" : "Editar cota";
  if (removing && now) title = `Remover a cota de ${now.name}?`;
  return (
    <dialog ref={dialog} class="edit" aria-labelledby={id} onClose={() => onClose(removed.current)}>
      <h2 id={id} ref={heading} tabIndex={-1}>
        {title}
      </h2>
      {!begun || !seen ? (
        <>
          {problem ? (
            <p class="error" role="alert">
              {why(problem)}
            </p>
          ) : (
            <p class="note">Carregando…</p>
          )}
          <div class="buttons">
            {problem && (
              <button type="button" class="main" onClick={panel.cotas.retry}>
                Tentar de novo
              </button>
            )}
            <button type="button" onClick={close}>
              Cancelar
            </button>
          </div>
        </>
      ) : gone ? (
        <>
          <p role="alert">Esta cota não existe mais.</p>
          <div class="buttons">
            <button type="button" class="main" onClick={close}>
              Fechar
            </button>
          </div>
        </>
      ) : (
        <>
          {/* It stays, with what was typed, while the person is asked about removing. */}
          <div hidden={removing}>
            <CotaForm
              list={seen}
              base={now || undefined}
              begun={find(begun)}
              onLearn={(cota) =>
                panel.cotas.take({
                  ...seen,
                  cotas: seen.cotas.map((one) => (one.id === cota.id && one.revision < cota.revision ? cota : one)),
                })
              }
              onDone={finish}
              onCancel={close}
            >
              {now && (
                <div class="actions">
                  <button type="button" class="danger" onClick={() => setRemoving(true)}>
                    Remover
                  </button>
                </div>
              )}
            </CotaForm>
          </div>
          {removing && now && (
            <Removing one={now} today={seen.today} onDone={finish} onBack={() => setRemoving(false)} />
          )}
        </>
      )}
    </dialog>
  );
}

interface FormProps {
  list: Cotas;
  base?: CotaTerms; // as it is now; undefined: a new one
  begun?: CotaTerms; // as it was when the form opened
  onLearn: (cota: CotaTerms) => void;
  onDone: (now: Cotas, said: string) => void;
  onCancel: () => void;
  children: ComponentChildren;
}

function CotaForm({ list, base, begun, onLearn, onDone, onCancel, children }: FormProps) {
  const [typed, setTyped] = useState<Partial<Values>>({});
  const [kept, setKept] = useState<Partial<Values>>({}); // what it became, and the person did not want
  const [wrong, setWrong] = useState<{ field?: string; error: string }>();
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const id = useId();

  const is: Values = { limit: base?.limit ?? "", categories: base?.categories ?? [] };
  const was: Values = { limit: begun?.limit ?? "", categories: begun?.categories ?? [] };
  const there = new Set(list.categories.map((one) => one.id));
  const value: Values = {
    limit: typed.limit ?? is.limit,
    categories: (typed.categories ?? is.categories).filter((one) => there.has(one)),
  };
  const differs = (name: Name, one: Values, other: Values) =>
    name === "limit" ? !same.limit(one.limit, other.limit) : !same.categories(one.categories, other.categories);
  const all: Name[] = ["limit", "categories"];
  const changed = all.filter((name) => typed[name] !== undefined && differs(name, value, is));
  /** Typed here, and changed by someone else to something else. */
  const disputed = changed.filter(
    (name) => base && differs(name, is, was) && (kept[name] === undefined || differs(name, is, { ...is, ...kept })),
  );
  const editing = changed.length > 0;
  useEffect(() => {
    inTheMiddle("cota", editing);
    return () => inTheMiddle("cota", false);
  }, [editing]);

  const type = (what: Partial<Values>) => {
    setTyped((had) => ({ ...had, ...what }));
    if (wrong?.field && wrong.field in what) setWrong(undefined);
  };
  const toggle = (category: number) => {
    const { categories } = value;
    const rest = categories.filter((one) => one !== category);
    type({ categories: rest.length < categories.length ? rest : [...categories, category] });
  };

  async function save(event: Event) {
    event.preventDefault();
    if (busy) return;
    if (disputed.length) {
      setWrong({ error: "Escolha antes o que fica em cada campo que também mudou." });
      form.current!.querySelector<HTMLElement>(".theirs button")?.focus();
      return;
    }
    if (base && !changed.length) return onCancel();
    setBusy(true);
    setWrong(undefined);
    try {
      if (base) {
        const sent = Object.fromEntries(changed.map((name) => [name, value[name]]));
        onDone(await changeCota(base.id, { revision: base.revision, ...sent }), "Cota salva.");
      } else onDone(await addCota(value), "Cota criada.");
    } catch (problem) {
      const latest = cotaNow(problem);
      setBusy(false);
      if (latest) return onLearn(latest);
      const field = unfit(problem);
      setWrong({ field, error: why(problem) });
      if (field) form.current!.querySelector<HTMLElement>(`[name=${field}]:not(:disabled)`)?.focus();
    }
  }

  const theirs = (name: Name, said: string, label: string) =>
    disputed.includes(name) && (
      <div class="theirs">
        <p>Mudou para {said}</p>
        <button
          type="button"
          onClick={() => setTyped(({ [name]: _, ...rest }) => rest)}
          aria-label={`Usar ${said}: ${label}`}
        >
          Usar
        </button>
        <button
          type="button"
          onClick={() => setKept((had) => ({ ...had, [name]: is[name] }))}
          aria-label={`Manter o meu: ${label}`}
        >
          Manter o meu
        </button>
      </div>
    );
  const problem = (name: Name) =>
    wrong?.field === name && (
      <p id={`${id}-${name}`} class="error" role="alert">
        {wrong.error}
      </p>
    );
  const month = monthName(list.today.slice(0, 7));
  // While it is being saved, what the live feed tells of is most likely that.
  const meanwhile = !busy && base && begun && base.revision !== begun.revision;
  return (
    <form ref={form} method="post" noValidate onSubmit={save}>
      {meanwhile && (
        <p class="meanwhile" role="alert">
          {base.changed_by ?? "Alguém"} mudou esta cota enquanto você editava. O que você escreveu continua
          aqui, e o resto é como está agora.
        </p>
      )}
      <div class="field amount-field is-plan" style={{ "--letters": lettersOf(value.limit) }}>
        <label for={id}>Limite por mês em reais</label>
        <input
          id={id}
          name="limit"
          value={value.limit}
          inputMode="decimal"
          placeholder="0,00"
          autocomplete="off"
          maxLength={30}
          aria-invalid={wrong?.field === "limit" || undefined}
          aria-describedby={wrong?.field === "limit" ? `${id}-limit` : `${id}-from`}
          onInput={(event) => type({ limit: event.currentTarget.value })}
        />
        {problem("limit")}
        {theirs("limit", `R$ ${is.limit}`, "Limite por mês")}
        <p id={`${id}-from`} class="note">
          Vale de {month} em diante.{base && " Os meses anteriores ficam como estavam."}
        </p>
      </div>
      <fieldset class="scope" aria-describedby={wrong?.field === "categories" ? `${id}-categories` : undefined}>
        <legend>Categorias</legend>
        {problem("categories")}
        {theirs("categories", base?.name ?? "", "Categorias")}
        {list.categories.map((one) => {
          const other = list.cotas.find((cota) => cota.id !== base?.id && cota.categories.includes(one.id));
          return (
            <label key={one.id} class={other && "taken"}>
              <input
                type="checkbox"
                name="categories"
                checked={value.categories.includes(one.id)}
                disabled={other && !value.categories.includes(one.id)}
                onChange={() => toggle(one.id)}
              />
              <span>
                {one.name}{" "}
                {other && (
                  <span class="note">
                    {other.categories.length === 1 ? "Já tem uma cota" : `Já está na cota de ${other.name}`}
                  </span>
                )}
              </span>
            </label>
          );
        })}
      </fieldset>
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

interface RemovingProps {
  one: CotaTerms;
  today: string;
  onDone: (now: Cotas, said: string) => void;
  onBack: () => void;
}

function Removing({ one, today, onDone, onBack }: RemovingProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [seen] = useState(one.revision); // what the person is deciding on
  async function remove() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      onDone(await removeCota(one.id, { revision: seen }), `A cota de ${one.name} foi removida.`);
    } catch (problem) {
      setError(why(problem));
      setBusy(false);
    }
  }
  return (
    <div class="leave">
      <p>
        Ela deixa de valer em {monthName(today.slice(0, 7))}, e os meses anteriores ficam como estavam. Nenhum
        lançamento muda.
      </p>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <div class="buttons">
        <button type="button" onClick={onBack}>
          Voltar
        </button>
        <button type="button" class="danger" aria-disabled={busy} onClick={remove}>
          Remover
        </button>
      </div>
    </div>
  );
}

/** What happens to the cotas when one categoria goes into another, or off the list. "" if nothing. */
interface InCota {
  name: string;
  cota: { id: number; name: string; alone: boolean } | null;
}
export function cotasFollow(source: InCota, into: InCota | null): string {
  const [from, to] = [source.cota, into?.cota];
  if (!into) return from?.alone ? ` A cota de ${from.name} também acaba.` : "";
  if (from?.id === to?.id) return "";
  if (!to) return ` Na cota de ${from!.name}, ${into.name} entra no lugar.`;
  const ends = from?.alone ? ` A cota de ${from.name} acaba.` : "";
  return ` Os gastos passam a contar na cota de ${to.name}.${ends}`;
}
