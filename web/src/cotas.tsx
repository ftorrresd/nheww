// The cotas of a month in the Painel, and the form of one. What each has used comes from the program
// (cotas.py); here it is put into words, because a colour alone tells nobody that the money is ending.
//
// The form is as the one of a lançamento (edit.tsx): it holds the cota as it is now and, apart from it,
// only what the person typed. When somebody else changes the cota meanwhile, what was not touched follows,
// and for what was the person says which one stays.
import type { ComponentChildren } from "preact";
import { useEffect, useId, useRef, useState } from "preact/hooks";
import { addCota, changeCota, cotaNow, joinCotas, removeCota, unfit, why } from "./api";
import type { CotaOf, Cotas, CotaShown, CotaTerms, CotaUse, JointOf, Painel } from "./api-types";
import { REAIS } from "./amount";
import { CHOOSE_FIRST, changedMeanwhile, Field, lettersOf } from "./field";
import { Frame, Gone, Loading, sameAmount, Theirs, useAsBegun, useTyped, whyOf } from "./form";
import { CategoryIcon, drawingOf, Icon } from "./icons";
import { roomFor } from "./meta";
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

/** What is left of one, or how much it was exceeded by. */
function Left({ use, running }: { use: CotaUse; running: boolean }) {
  const { left } = use;
  if (left === "0,00") return <>A cota acabou</>;
  if (left.startsWith("-")) {
    return (
      <>
        {REAIS}
        <span>{positive(left)}</span> acima da cota
      </>
    );
  }
  return (
    <>
      {running ? "restam" : "sobraram"} {REAIS}
      <span>{left}</span>
    </>
  );
}

/** What the form is of: a cota there is, a new one of categorias, or a new one that joins others. */
export type WhichCota = number | "new" | "join";

/** After "a": "cota de Restaurantes", "cota Lazer". One that joins others has a name of its own. */
const called = (name: string, joint: boolean) => (joint ? `cota ${name}` : `cota de ${name}`);

interface CotaListProps {
  panel: Panel;
  seen: Painel;
  title?: "h1" | "h2"; // the page is of the cotas alone, or not
  onEdit: (which: WhichCota) => void;
}

/** The part of the Painel with the cotas of the month it shows. */
export function CotaList({ panel, seen, title: Title = "h2", onEdit }: CotaListProps) {
  const { cotas, period, month_gone } = seen;
  const id = useId();
  if (!cotas) return null;
  const { each, outside } = cotas;
  const running = period.state === "running";
  const listOf = (of: string) => `#/painel/${period.text}/${of}`;
  const edit = (which: WhichCota) => {
    panel.tellOfCota("");
    onEdit(which);
  };
  const row = (one: CotaShown) => {
    const open = panel.cota === one.id;
    const { state, joins } = one;
    return (
      <li key={one.id} data-tint={drawingOf(one.name)[1]} class={running || state === "over" ? state : undefined}>
        <button
          type="button"
          class="cota"
          aria-expanded={open}
          onClick={() => panel.openCota(open ? null : one.id)}
        >
          {joins.length ? (
            <span class="kind" data-tint={drawingOf(one.name)[1]} aria-hidden="true">
              <Icon of="joint" />
            </span>
          ) : (
            <CategoryIcon of={one.name} />
          )}
          <span class="name" style={{ "--room": roomFor(one.name) }}>
            {one.name}
          </span>{" "}
          <span class="left">
            <Left use={one} running={running} />
          </span>
          <Meter use={one} gone={running ? month_gone : undefined} />{" "}
          <span class="says">
            {cameBack(one.spent) && "voltou "}
            {REAIS}
            {positive(one.spent)} de {REAIS}
            {round(one.limit)}
            {running && state === "near" && (
              <>
                , <b class="how">perto do limite</b>
              </>
            )}
          </span>
          {joins.length > 0 && <span class="joins"> Junta {joins.join(" + ")}</span>}
        </button>
        {open && (
          <div class="links">
            <a class="link" href={listOf(one.of)} data-of={one.of}>
              Ver lançamentos
            </a>
            {running && (
              <button type="button" class="link" onClick={() => edit(one.id)} aria-label={`Editar a ${called(one.name, joins.length > 0)}`}>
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
        <Title id={id} tabIndex={-1}>
          Cotas
        </Title>
        {running && (
          <div class="ways">
            {each.filter((one) => !one.joins.length).length > 1 && (
              <button type="button" class="link" onClick={() => edit("join")}>
                Juntar cotas
              </button>
            )}
            <button type="button" class="link" onClick={() => edit("new")}>
              Nova cota
            </button>
          </div>
        )}
      </div>
      <p class="done" role="status">
        {panel.said}
      </p>
      {each.length === 0 ? (
        <p class="note">
          Escolha quanto vocês querem gastar por mês em uma ou mais categorias. O nheww avisa quando
          chegar perto do limite.
        </p>
      ) : (
        <>
          {running && <p class="note">O traço mostra em que ponto do mês estamos.</p>}
          {cotas.in_two && (
            <p class="note">
              Um gasto que está em duas cotas conta inteiro em cada uma, mas só uma vez no total do mês.
            </p>
          )}
          <ul aria-label="Cotas">{each.map(row)}</ul>
        </>
      )}
      {outside && (
        <a class="no-cota" href={listOf(outside.of)} data-of={outside.of}>
          <span>Fora das cotas</span>{" "}
          <b>
            {cameBack(outside.amount) && "voltou "}
            {REAIS}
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
  limit: sameAmount,
  categories: (one: number[], other: number[]) =>
    one.length === other.length && one.every((id) => other.includes(id)),
};

interface DialogProps {
  panel: Panel;
  which: WhichCota;
  remove?: boolean; // it opens at the question whether to remove it
  onClose: (gone: boolean) => void; // `gone`: with its cota, what it was opened from goes too
}

export function CotaDialog({ panel, which, remove = false, onClose }: DialogProps) {
  const [removing, setRemoving] = useState(remove);
  const dialog = useRef<HTMLDialogElement>(null);
  const removed = useRef(false);
  const { begun, seen } = useAsBegun(panel.cotas);

  const close = () => dialog.current!.close(); // the focus goes back to where it was
  const finish = (now: Cotas, said: string) => {
    removed.current = typeof which === "number" && !find(now);
    panel.tellOfCota(said);
    close();
    panel.cotas.take(now);
  };
  const find = (list: Cotas) => list.cotas.find((one) => one.id === which);
  const now = seen && find(seen);
  const gone = !!begun && typeof which === "number" && !now;
  if (gone) removed.current = true;
  let title = which === "new" ? "Nova cota" : which === "join" ? "Juntar cotas" : "Editar cota";
  if (removing && now) title = `Remover a ${called(now.name, now.cotas.length > 0)}?`;
  const Form = which === "join" || now?.cotas.length ? JointForm : CotaForm;
  return (
    <Frame {...{ dialog, title }} step={removing} onClose={() => onClose(removed.current)}>
      {!begun || !seen ? (
        <Loading error={whyOf(panel.cotas.problem)} onRetry={panel.cotas.retry} onClose={close} />
      ) : gone ? (
        <Gone said="Esta cota não existe mais." onClose={close} />
      ) : (
        <>
          {/* It stays, with what was typed, while the person is asked about removing. */}
          <div hidden={removing}>
            <Form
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
            </Form>
          </div>
          {removing && now && (
            <Removing one={now} list={seen} onDone={finish} onBack={() => setRemoving(false)} />
          )}
        </>
      )}
    </Frame>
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
      setWrong({ error: CHOOSE_FIRST });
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
      <Theirs
        {...{ said, label }}
        onTheirs={() => setTyped(({ [name]: _, ...rest }) => rest)}
        onMine={() => setKept((had) => ({ ...had, [name]: is[name] }))}
      />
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
          {changedMeanwhile(base.changed_by, "esta cota")}
        </p>
      )}
      <div class="field amount-field" style={{ "--letters": lettersOf(value.limit) }}>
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

const cents = (amount: string) => Number(amount.replace(/\D/g, ""));
const inReais = (sum: number) => (sum / 100).toLocaleString("pt-BR", { minimumFractionDigits: 2 });

/** The form of one that joins others. The limit comes after the cotas, because until somebody types one it is what the
 * limits of the chosen ones add up to. */
function JointForm({ list, base, begun, onLearn, onDone, onCancel, children }: FormProps) {
  const values = (one?: CotaTerms) => ({ name: one?.name ?? "", cotas: written(one?.cotas ?? []), limit: one?.limit ?? "" });
  const { value, changed, wrong, setWrong, busy, setBusy, form, type, errorOf, settled, theirs } = useTyped(
    "cota",
    values(base),
    values(begun),
  );
  const [nameInput, limitInput] = [useRef<HTMLInputElement>(null), useRef<HTMLInputElement>(null)];
  const [own, setOwn] = useState(false); // somebody typed a limit
  const id = useId();
  const there = list.cotas.filter((one) => !one.cotas.length);
  const picked = there.filter((one) => value.cotas.split(" ").includes(String(one.id)));
  const sum = inReais(picked.reduce((all, one) => all + cents(one.limit), 0));
  const suggested = !base && !own;
  const limit = suggested ? (picked.length ? sum : "") : value.limit;

  async function save(event: Event) {
    event.preventDefault();
    if (busy || !settled()) return;
    if (base && !changed.length) return onCancel();
    const all = { name: value.name, cotas: picked.map((one) => one.id), limit };
    if (!all.name.trim()) return setWrong({ field: "name", error: "Dê um nome para a cota." });
    // With no cota there is no sum yet, and that is what is missing.
    if (!all.cotas.length) return setWrong({ field: "cotas", error: "Escolha pelo menos duas cotas." });
    setBusy(true);
    setWrong(undefined);
    try {
      if (base) {
        const sent = Object.fromEntries(changed.map((name) => [name, all[name]]));
        onDone(await changeCota(base.id, { revision: base.revision, ...sent }), "Cota salva.");
      } else onDone(await joinCotas(all), "Cota criada.");
    } catch (problem) {
      const latest = cotaNow(problem);
      setBusy(false);
      if (latest) return onLearn(latest);
      setWrong({ field: unfit(problem), error: why(problem) });
    }
  }

  const toggle = (one: CotaTerms) =>
    type("cotas")(written((picked.includes(one) ? picked.filter((other) => other !== one) : [...picked, one]).map((some) => some.id)));
  const month = monthName(list.today.slice(0, 7));
  const meanwhile = !busy && base && begun && base.revision !== begun.revision;
  const about = [picked.length > 1 && !suggested && `As cotas escolhidas somam ${REAIS}${sum}.`, picked.length > 1 && suggested && "É a soma das cotas escolhidas. Mude se quiser."];
  return (
    <form ref={form} method="post" noValidate onSubmit={save}>
      {meanwhile && (
        <p class="meanwhile" role="alert">
          {changedMeanwhile(base.changed_by, "esta cota")}
        </p>
      )}
      <p class="note">
        Uma cota que junta cotas tem nome e limite próprios. As que ela junta continuam com o limite de cada uma.
      </p>
      <Field label="Nome" value={value.name} onValue={type("name")} input={nameInput} maxLength={60} error={errorOf("name")} autocomplete="off" />
      {theirs("name", "Nome", base?.name ?? "")}
      <fieldset class="scope" aria-describedby={errorOf("cotas") ? `${id}-cotas` : undefined}>
        <legend>Cotas</legend>
        {errorOf("cotas") && (
          <p id={`${id}-cotas`} class="error" role="alert">
            {errorOf("cotas")}
          </p>
        )}
        {theirs("cotas", "Cotas", there.filter((one) => base?.cotas.includes(one.id)).map((one) => one.name).join(" + "))}
        {there.map((one, place) => (
          <label key={one.id}>
            <input
              type="checkbox"
              name="cotas"
              checked={picked.includes(one)}
              aria-invalid={(place === 0 && !!errorOf("cotas")) || undefined}
              onChange={() => toggle(one)}
            />
            <span>
              {one.name}{" "}
              <span class="note">
                {REAIS}
                {round(one.limit)} por mês
              </span>
            </span>
          </label>
        ))}
      </fieldset>
      <Field
        label="Limite por mês em reais"
        value={limit}
        onValue={(typed) => {
          setOwn(true);
          type("limit")(typed);
        }}
        input={limitInput}
        look="amount-field"
        hint={[...about, `Vale de ${month} em diante.`, base && "Os meses anteriores ficam como estavam."].filter(Boolean).join(" ")}
        inputMode="decimal"
        placeholder="0,00"
        maxLength={30}
        error={errorOf("limit")}
        autocomplete="off"
      />
      {theirs("limit", "Limite por mês", `R$ ${base?.limit}`)}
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

/** The numbers of some cotas as one value, whatever the order they were chosen in. */
const written = (ids: number[]) => [...ids].sort((one, other) => one - other).join(" ");

interface RemovingProps {
  one: CotaTerms;
  list: Cotas;
  onDone: (now: Cotas, said: string) => void;
  onBack: () => void;
}

function Removing({ one, list, onDone, onBack }: RemovingProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const joint = one.cotas.length > 0;
  const joining = list.cotas.filter((other) => other.cotas.includes(one.id));
  const [seen] = useState(one.revision); // what the person is deciding on
  async function remove() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      onDone(await removeCota(one.id, { revision: seen }), `Você removeu a ${called(one.name, joint)}.`);
    } catch (problem) {
      setError(why(problem));
      setBusy(false);
    }
  }
  return (
    <div class="leave">
      <p>
        Ela deixa de valer em {monthName(list.today.slice(0, 7))}, e os meses anteriores ficam como estavam. Nenhum
        lançamento muda.{joint && " As cotas que ela junta continuam valendo."}
        {leaving(joining.map(({ name, cotas }) => ({ name, alone: cotas.length === 1 })))}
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

/** What becomes of the ones that join a cota when it ends. "" if there are none. */
function leaving(joining: JointOf[]): string {
  const [ending, going] = [true, false].map((alone) => joining.filter((one) => one.alone === alone).map(({ name }) => name));
  const all = (names: string[]) => (names.length > 1 ? `s ${names.slice(0, -1).join(", ")} e ${names.at(-1)}` : ` ${names[0]}`);
  const many = (names: string[], one: string, more: string) => (names.length > 1 ? more : one);
  return [
    going!.length && ` Ela sai da${many(going!, "", "s")} cota${all(going!)}, que ${many(going!, "continua", "continuam")} com as outras.`,
    ending!.length &&
      ` ${many(ending!, "A", "As")} cota${all(ending!)}, que só ${many(ending!, "tinha", "tinham")} ela, também ${many(ending!, "acaba", "acabam")}.`,
  ]
    .filter(Boolean)
    .join("");
}

interface InCota {
  name: string;
  cota: CotaOf | null;
}
/** What happens to the cotas when one categoria goes into another, or off the list. "" if nothing. `some`: only a part of
 * what it has goes to the other. */
export function cotasFollow(source: InCota, into: InCota | null, some = false): string {
  const [from, to] = [source.cota, into?.cota];
  const others = from?.alone ? leaving(from.joined_by) : "";
  if (!into) return from?.alone ? ` A cota de ${from.name} também acaba.${others}` : "";
  if (from?.id === to?.id) return "";
  if (!to) return ` Na cota de ${from!.name}, ${into.name} entra no lugar.`;
  const ends = from?.alone ? ` A cota de ${from.name} acaba.${others}` : "";
  return ` ${some ? `O que vai para ${into.name} passa` : "Os gastos passam"} a contar na cota de ${to.name}.${ends}`;
}
