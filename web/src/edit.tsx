// The form to correct a lançamento, in a dialog over the page.
//
// It holds the lançamento as it is now (`base`) and, apart from it, only what the person typed. When
// somebody else changes the lançamento meanwhile, the fields that were not touched follow, and the
// ones that were keep what was typed, beside what it became: the person says which one stays before
// anything is saved.
import type { ComponentChildren } from "preact";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "preact/hooks";
import { choices, correct, entryDetail, now, restore, unfit } from "./api";
import type { Choices, EntryCorrection, EntryDetail } from "./api-types";
import { roles, whyNot } from "./entry";

type Name =
  | "amount"
  | "date"
  | "counterparty"
  | "category"
  | "method"
  | "installments"
  | "person"
  | "description";
type Values = Record<Name, string>;

const NEW = "+"; // the choice that is no category: a name of only this is not one

const values = (detail: EntryDetail): Values => ({
  amount: detail.entry.amount,
  date: detail.entry.date,
  counterparty: detail.entry.counterparty,
  category: detail.entry.category ?? "",
  method: detail.method_code,
  installments: String(detail.installments ?? ""),
  person: String(detail.person_id ?? ""),
  description: detail.description,
});

/** Is it the same thing, written another way? "50" and "50,00" are. */
function same(name: Name, one: string, other: string): boolean {
  const plain = (text: string) =>
    name === "amount"
      ? Number(text.replace(/^R\$/i, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", "."))
      : text.trim();
  return plain(one) === plain(other);
}

interface Props {
  number: number;
  /** The one the page last heard of: when it changes, the form looks again. */
  revision?: number;
  onClose: () => void;
}

export function EditEntry({ number, revision, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [base, setBase] = useState<EntryDetail>();
  const [offer, setOffer] = useState<Choices>();
  const [begun, setBegun] = useState<EntryDetail>(); // as it was when the form opened
  const [error, setError] = useState("");

  useLayoutEffect(() => {
    dialog.current!.showModal();
    heading.current!.focus(); // not a field: on a phone that would open the keyboard at once
  }, []);

  /** An answer that was overtaken by a newer one is of no use. */
  const learn = (detail: EntryDetail) =>
    setBase((had) => (had && had.entry.revision > detail.entry.revision ? had : detail));

  async function load() {
    setError("");
    try {
      const [detail, all] = await Promise.all([entryDetail(number), choices()]);
      learn(detail);
      setBegun((had) => had ?? detail);
      setOffer(all);
    } catch (problem) {
      setError(whyNot(problem));
    }
  }
  useEffect(() => void load(), []);
  useEffect(() => {
    if (!base || !revision || revision <= base.entry.revision) return;
    entryDetail(number).then(learn, () => {}); // saving says what is wrong, if it still is
  }, [revision]);

  const close = () => dialog.current!.close(); // the focus goes back to where it was
  return (
    <dialog ref={dialog} class="edit" aria-labelledby="editing" onClose={onClose}>
      <h2 id="editing" ref={heading} tabIndex={-1}>
        Editar lançamento
      </h2>
      {base && begun && offer ? (
        <Form base={base} begun={begun} offer={offer} onLearn={learn} onDone={close} />
      ) : (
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
              <button type="button" class="main" onClick={load}>
                Tentar de novo
              </button>
            )}
            <button type="button" onClick={close}>
              Cancelar
            </button>
          </div>
        </>
      )}
    </dialog>
  );
}

interface FormProps {
  base: EntryDetail;
  begun: EntryDetail;
  offer: Choices;
  onLearn: (detail: EntryDetail) => void;
  onDone: () => void;
}

function Form({ base, begun, offer, onLearn, onDone }: FormProps) {
  const [typed, setTyped] = useState<Partial<Values>>({});
  const [kept, setKept] = useState<Partial<Values>>({}); // what it became, and the person did not want
  const [wrong, setWrong] = useState<{ field?: string; error: string }>();
  const [naming, setNaming] = useState(false); // a new category
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);

  const [is, was] = [values(base), values(begun)];
  const value = { ...is, ...typed };
  const names = Object.keys(is) as Name[];
  const toSave = (now: Values) =>
    names.filter((name) => !same(name, typed[name] ?? now[name], now[name]));
  /** Typed here, and changed by someone else to something else. */
  const disputed = toSave(is).filter((name) => is[name] !== was[name] && kept[name] !== is[name]);

  const type = (name: Name) => (text: string) => {
    setTyped((had) => ({ ...had, [name]: text }));
    if (wrong?.field === name) setWrong(undefined);
  };

  function useTheirs(name: Name) {
    setTyped(({ [name]: _, ...rest }) => rest);
    if (name === "category") setNaming(false);
  }

  async function save(event: Event) {
    event.preventDefault();
    if (busy || base.entry.excluded) return;
    if (disputed.length) {
      setWrong({ error: "Escolha antes o que fica em cada campo que também mudou." });
      form.current!.querySelector<HTMLElement>(".theirs button")?.focus();
      return;
    }
    const changed = toSave(is);
    if (value.method !== "credit_card" && is.installments && !changed.includes("installments")) {
      changed.push("installments"); // only credit has parcelas
    }
    if (!changed.length) return onDone();
    setBusy(true);
    setWrong(undefined);
    try {
      await correct(base.entry.number, correction(base.entry.revision, value, changed));
      onDone();
    } catch (problem) {
      const latest = now(problem);
      if (latest) {
        // Also when the answer to the first attempt was lost: then there is nothing left to save.
        if (!toSave(values(latest)).length && !latest.entry.excluded) return onDone();
        onLearn(latest);
      } else {
        const field = unfit(problem);
        setWrong({ field, error: whyNot(problem) });
        if (field) form.current!.querySelector<HTMLElement>(`[name=${field}]`)?.focus();
      }
    } finally {
      setBusy(false);
    }
  }

  async function undo() {
    try {
      onLearn(await restore(base.entry.number));
    } catch (problem) {
      setWrong({ error: whyNot(problem) });
    }
  }

  const field = (name: Name, label: string) => ({
    name,
    label,
    error: wrong?.field === name ? wrong.error : undefined,
    theirs: disputed.includes(name) ? said(name, is, offer) : undefined,
    onTheirs: () => useTheirs(name),
    onMine: () => setKept((had) => ({ ...had, [name]: is[name] })),
  });
  const input = (name: Name) => ({
    name,
    value: value[name],
    onInput: (event: { currentTarget: HTMLInputElement }) => type(name)(event.currentTarget.value),
  });
  const select = (name: Name) => ({
    name,
    value: value[name],
    onChange: (event: { currentTarget: HTMLSelectElement }) =>
      type(name)(event.currentTarget.value),
  });
  // Not what this person did themselves: bringing it back, below.
  const latest = base.history.at(-1);
  const meanwhile =
    base.entry.revision !== begun.entry.revision && latest?.done !== "restaurado";
  const { person, counterparty } = roles(base.entry.kind);
  const list = useId();
  const changer = latest?.person ?? "Alguém";
  return (
    <form ref={form} method="post" noValidate onSubmit={save}>
      {meanwhile && (
        <div class="meanwhile" role="alert">
          {base.entry.excluded ? (
            <>
              <p>
                {changer} excluiu este lançamento enquanto você editava. O que você escreveu continua
                aqui. Para salvar, desfaça antes a exclusão.
              </p>
              <button type="button" onClick={undo}>
                Desfazer a exclusão
              </button>
            </>
          ) : (
            <p>
              {changer} mudou este lançamento enquanto você editava. O que você escreveu continua
              aqui, e o resto é como está agora.
            </p>
          )}
        </div>
      )}
      <Labelled {...field("amount", "Valor em reais")}>
        {(more) => <input {...more} {...input("amount")} inputMode="decimal" autocomplete="off" />}
      </Labelled>
      <Labelled {...field("date", "Data")}>
        {(more) => <input {...more} {...input("date")} type="date" required />}
      </Labelled>
      <Labelled {...field("counterparty", counterparty)}>
        {(more) => (
          <input {...more} {...input("counterparty")} list={list} maxLength={80} autocomplete="off" />
        )}
      </Labelled>
      <datalist id={list}>
        {offer.counterparties.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
      <Labelled {...field("category", "Categoria")}>
        {(more) => (
          <>
            <select
              {...(naming ? { id: more.id } : { ...more, name: "category" })}
              value={naming ? NEW : value.category}
              onChange={({ currentTarget }) => {
                const isNew = currentTarget.value === NEW;
                setNaming(isNew);
                type("category")(isNew ? "" : currentTarget.value);
              }}
            >
              {!is.category && <option value="">Sem categoria</option>}
              {options(offer.categories, is.category).map((name) => (
                <option key={name}>{name}</option>
              ))}
              <option value={NEW}>Nova categoria…</option>
            </select>
            {naming && (
              <input
                {...input("category")}
                aria-invalid={more["aria-invalid"]}
                aria-describedby={more["aria-describedby"]}
                aria-label="Nome da nova categoria"
                placeholder="Nome da nova categoria"
                maxLength={60}
                autocomplete="off"
              />
            )}
          </>
        )}
      </Labelled>
      <Labelled {...field("method", "Pagamento")}>
        {(more) => (
          <select {...more} {...select("method")}>
            {offer.methods.map(({ code, name }) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>
        )}
      </Labelled>
      {value.method === "credit_card" && (
        <Labelled {...field("installments", "Parcelas")}>
          {(more) => (
            <select {...more} {...select("installments")}>
              <option value="">À vista</option>
              {options(times, is.installments).map((number) => (
                <option key={number} value={number}>
                  {number}x
                </option>
              ))}
            </select>
          )}
        </Labelled>
      )}
      <Labelled {...field("person", person)}>
        {(more) => (
          <select {...more} {...select("person")}>
            {!is.person && <option value="">Não informado</option>}
            {offer.people.map(({ id, name }) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        )}
      </Labelled>
      <Labelled {...field("description", "Descrição")}>
        {(more) => <input {...more} {...input("description")} maxLength={200} autocomplete="off" />}
      </Labelled>
      {wrong && !wrong.field && (
        <p class="error" role="alert">
          {wrong.error}
        </p>
      )}
      <div class="buttons">
        <button type="submit" class="main" aria-disabled={busy || base.entry.excluded}>
          {busy ? "Salvando…" : "Salvar"}
        </button>
        <button type="button" onClick={onDone}>
          Cancelar
        </button>
      </div>
    </form>
  );
}

const times = Array.from({ length: 23 }, (_, i) => String(i + 2));

/** The usual ones, and the one it has even if that is not among them. */
const options = (usual: string[], own: string) =>
  !own || usual.includes(own) ? usual : [own, ...usual];

function correction(revision: number, value: Values, changed: Name[]): EntryCorrection {
  const { installments, person, method, ...texts } = value;
  const all = {
    ...texts,
    method: method as EntryCorrection["method"],
    installments: method === "credit_card" && installments ? Number(installments) : null,
    person: Number(person),
  };
  return { revision, ...Object.fromEntries(changed.map((name) => [name, all[name]])) };
}

/** What a field of the lançamento says, for people. */
function said(name: Name, now: Values, { methods, people }: Choices): string {
  const text = now[name];
  if (name === "amount") return `R$ ${text}`;
  if (name === "date") return text.split("-").reverse().join("/");
  if (name === "method") return methods.find(({ code }) => code === text)?.name ?? text;
  if (name === "person") return people.find(({ id }) => String(id) === text)?.name ?? "não informado";
  if (name === "installments") return text ? `${text}x` : "à vista";
  return text;
}

interface LabelledProps {
  name: Name;
  label: string;
  error?: string;
  theirs?: string; // what somebody else made of it while the person was typing something else
  onTheirs: () => void;
  onMine: () => void;
  children: (more: {
    id: string;
    "aria-invalid"?: boolean;
    "aria-describedby"?: string;
  }) => ComponentChildren;
}

function Labelled({ name, label, error, theirs, onTheirs, onMine, children }: LabelledProps) {
  const id = useId();
  const note = `${id}-note`;
  return (
    <div class="field" data-field={name}>
      <label for={id}>{label}</label>
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": error || theirs !== undefined ? note : undefined,
      })}
      {error && (
        <p id={note} class="error" role="alert">
          {error}
        </p>
      )}
      {theirs !== undefined && (
        <div class="theirs">
          <p id={error ? undefined : note}>Mudou para {theirs}</p>
          <button type="button" onClick={onTheirs} aria-label={`Usar ${theirs}: ${label}`}>
            Usar
          </button>
          <button type="button" onClick={onMine} aria-label={`Manter o meu: ${label}`}>
            Manter o meu
          </button>
        </div>
      )}
    </div>
  );
}
