// The form to correct a lançamento, in a dialog over the page. Empty, it adds one (AddEntry).
//
// It holds the lançamento as it is now (`base`) and, apart from it, only what the person typed. When
// somebody else changes the lançamento meanwhile, the fields that were not touched follow, and the
// ones that were keep what was typed, beside what it became: the person says which one stays before
// anything is saved.
import type { ComponentChildren, JSX } from "preact";
import { useEffect, useId, useRef, useState } from "preact/hooks";
import { addEntry, alikeOf, choices, correct, entryDetail, now, Refused, restore, unfit } from "./api";
import type { Added, BankSays, Choices, Doubt, Entry, EntryCorrection, EntryDetail, MovimentoShown, NewEntry, Previsto } from "./api-types";
import { cartaoChoices, OTHER, onCartao, sentCartao } from "./cartoes";
import { type Editable, roles, whyNot } from "./entry";
import { CHOOSE_FIRST, Chips, changedMeanwhile, lettersOf } from "./field";
import { Filing, MORE_THAN_ONE } from "./filing";
import { stateOf } from "./fixos";
import { Frame, Loading, same, Theirs } from "./form";
import { inOnePiece } from "./links";
import { contaChoices, hasConta, hasTo, sides } from "./moved";
import { fullDay, monthsBetween } from "./periods";

type Name =
  | "kind"
  | "amount"
  | "date"
  | "time"
  | "counterparty"
  | "categories"
  | "method"
  | "cartao"
  | "conta"
  | "to_conta"
  | "installments"
  | "person"
  | "description";
type Values = Record<Name, string>;

const METHODS = ["pix", "debit_card", "credit_card", "cash"]; // have a button of their own
const UNKNOWN = "unknown";

/** The categorias in the text that the form has for each field: one a line, which no name has. */
const linesOf = (names: string[]) => names.join("\n");
const namesIn = (text: string) => text.split("\n").filter((name) => name.trim());

/** The ones that a person wrote here. Any other that is not on the list any more was removed while the form was open. */
const newOnes = (names: string[], offer: Choices, begun: EntryDetail) =>
  names.filter((name) => !offer.categories.includes(name) && !begun.entry.categories.includes(name));

const values = (detail: EntryDetail): Values => ({
  kind: detail.entry.kind,
  amount: detail.entry.amount,
  date: detail.entry.date,
  time: detail.time ?? "",
  counterparty: detail.entry.counterparty,
  categories: linesOf(detail.entry.categories),
  method: detail.method_code,
  cartao: String(detail.cartao_id ?? ""),
  conta: String(detail.conta_id ?? ""),
  to_conta: String(detail.to_conta_id ?? ""),
  installments: String(detail.installments ?? ""),
  person: String(detail.person_id ?? ""),
  description: detail.description,
});

interface Props extends Editable {
  /** The one the page last heard of: when it changes, the form looks again. */
  revision?: number;
  onClose: () => void;
}

/** What the extrato has of the amount. The yields of a month are many movimentos. */
function amountNote({ amount, adds_up }: BankSays, now: string): string {
  if (adds_up > 1) return amount === now ? `Soma de ${adds_up} movimentações do extrato.` : `No extrato, a soma é R$ ${amount}.`;
  return amount === now ? "Este valor veio do extrato." : `No extrato, o valor é R$ ${amount}.`;
}

function dateNote({ date, adds_up }: BankSays, now: string, there: string): string {
  if (adds_up > 1) return date === now ? "É o dia da última movimentação somada." : `No extrato, a última movimentação somada é de ${there}.`;
  return date === now ? "Esta data é a do extrato." : `No extrato, a data é ${there}.`;
}

export function EditEntry({ number, whole: asked, typed, revision, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [base, setBase] = useState<EntryDetail>();
  const [offer, setOffer] = useState<Choices>();
  const [begun, setBegun] = useState<EntryDetail>(); // as it was when the form opened
  const [error, setError] = useState("");
  const [whole, setWhole] = useState(asked); // the purchase, or only this parcela
  const wanted = useRef(whole);

  /** An answer that was overtaken by a newer one is of no use. */
  const learn = (detail: EntryDetail) =>
    setBase((had) => (had && had.entry.revision > detail.entry.revision ? had : detail));

  async function load() {
    setError("");
    try {
      const [detail, all] = await Promise.all([entryDetail(number, whole), choices()]);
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
    entryDetail(number, whole).then(
      (detail) => wanted.current === whole && learn(detail),
      () => {}, // saving says what is wrong, if it still is
    );
  }, [revision]);

  /** -> whether the form is about the other one now. */
  async function choose(other: boolean): Promise<boolean> {
    wanted.current = other;
    const detail = await entryDetail(number, other);
    if (wanted.current !== other) return false;
    setWhole(other);
    setBase(detail);
    setBegun(detail);
    return true;
  }

  const close = () => dialog.current!.close(); // the focus goes back to where it was
  return (
    <Frame {...{ dialog, onClose }} title={whole ? "Editar a compra" : "Editar lançamento"}>
      {base && begun && offer ? (
        <Form
          {...{ base, begun, offer, whole, typed }}
          onLearn={learn}
          onChoose={asked ? undefined : choose}
          onDone={close}
        />
      ) : (
        <Loading error={error} onRetry={load} onClose={close} />
      )}
    </Frame>
  );
}

/** A lançamento that does not exist yet, for the form to begin with. */
const blank = ({ today, now }: Choices, me: number): EntryDetail => ({
  entry: {
    number: 0,
    kind: "expense",
    amount: "",
    counterparty: "",
    categories: [],
    category: null,
    method: null,
    date: today,
    person: null,
    excluded: false,
    edited: false,
    revision: 0,
    done: null,
    receipt: null,
    parcelas: 0,
    whole: false,
    coming: false,
  },
  description: "",
  notes: null,
  method_code: "unknown",
  cartao: null,
  cartao_id: null,
  conta: null,
  conta_id: null,
  conta_filled: false,
  to_conta: null,
  to_conta_id: null,
  to_conta_filled: false,
  fatura: null,
  installments: null,
  person_id: me,
  time: now,
  recorded_at: "", // it will be when it is saved
  restorable_until: null,
  history: [],
  purchase: [],
  unknown_parcelas: [],
  divisible: true,
  kind_stays: false,
  today,
  together: 1,
  bank: null,
  refund_of: null,
  refunds: [],
});

function unfinished(offer: Choices, me: number, { doubt, way, amount, date }: Completing): EntryDetail {
  const empty = blank(offer, me);
  const { kind, method, counterparty } = doubt;
  const entry = { ...empty.entry, kind, amount, date, counterparty: counterparty ?? "" };
  if (doubt.cartao) return { ...empty, entry, method_code: method, cartao_id: doubt.cartao, time: null };
  const side = kind === "transfer" && way === "in" ? { to_conta_id: doubt.conta } : { conta_id: doubt.conta };
  return { ...empty, ...side, entry, method_code: method, time: null };
}

/** What the form does with a lançamento that is being added. */
interface Adding {
  /** Made when the form opened: sent twice with the same one, it is recorded once. */
  key: string;
  onAdded: (what: Added) => void;
  /** It had been recorded with what was typed before, which is not what is typed now. */
  onAlready: (what: Editable) => void;
  completing?: Completing;
}

/** What an extrato has and nobody knew what it was: how much, of which conta and which way it went is the bank's to say. */
export type Completing = Pick<MovimentoShown, "date" | "amount" | "way" | "text"> & {
  doubt: Doubt;
  others: number; // movimentos of the same question
};

interface AddProps extends Omit<Adding, "key" | "completing"> {
  me: number; // the person
  completing?: Completing;
  onClose: () => void;
}

export function AddEntry({ me, completing, onAdded, onAlready, onClose }: AddProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [offer, setOffer] = useState<Choices>();
  const [error, setError] = useState("");
  const [key] = useState(() => crypto.randomUUID());

  async function load() {
    setError("");
    try {
      setOffer(await choices());
    } catch (problem) {
      setError(notAdded(problem));
    }
  }
  useEffect(() => void load(), []);

  const close = () => dialog.current!.close();
  const empty = useRef<EntryDetail>(undefined);
  if (offer) empty.current ??= completing ? unfinished(offer, me, completing) : blank(offer, me);
  const adding: Adding = {
    key,
    completing,
    onAdded: (what) => {
      onAdded(what);
      close();
    },
    onAlready: (what) => {
      close();
      onAlready(what);
    },
  };
  return (
    <Frame {...{ dialog, onClose }} title={completing ? "Completar lançamento" : "Adicionar lançamento"}>
      {offer ? (
        <Form
          {...{ offer, adding }}
          base={empty.current!}
          begun={empty.current!}
          whole={false}
          onLearn={() => {}}
          onDone={close}
        />
      ) : (
        <Loading error={error} onRetry={load} onClose={close} />
      )}
    </Frame>
  );
}

const notAdded = (problem: unknown) =>
  problem instanceof Refused && problem.status === 0
    ? "Sem conexão, não dá para salvar. O que você escreveu continua aqui: tente de novo quando a conexão voltar."
    : whyNot(problem);

const KINDS = [
  ["expense", "Gasto"],
  ["income", "Receita"],
  ["transfer", "Transferência interna"],
  ["refund", "Estorno"],
] as const;
/** What the chosen one is, and whether it counts. */
const WHAT_IT_IS: Record<Entry["kind"], string> = {
  expense: "Dinheiro que saiu para pagar ou comprar alguma coisa. Conta como gasto.",
  income: "Dinheiro que entrou, como o salário ou a parte que um amigo pagou. Conta como receita.",
  transfer: "Dinheiro que só mudou de lugar. Não conta como gasto nem como receita.",
  refund: "Dinheiro que uma loja ou empresa devolveu. Diminui os gastos e não conta como receita.",
};

interface FormProps {
  adding?: Adding; // there is no lançamento yet, and `base` is empty
  typed?: Partial<Values>; // before the form opened
  base: EntryDetail;
  begun: EntryDetail;
  offer: Choices;
  whole: boolean; // it is about the purchase, and not one parcela
  onChoose?: (whole: boolean) => Promise<boolean>;
  onLearn: (detail: EntryDetail) => void;
  onDone: () => void;
}

function Form({ adding, typed: before, base, begun, offer, whole, onChoose, onLearn, onDone }: FormProps) {
  const [typed, setTyped] = useState<Partial<Values>>(before ?? {});
  // Only of one that is being added: later on they are not changed here.
  const [left, setLeft] = useState(""); // parcelas still to be paid; "": all of them
  const [each, setEach] = useState(false); // the amount is the one of each parcela
  const [alike, setAlike] = useState<Entry[]>([]); // it may be one of these
  const seen = useRef<number[]>([]); // the ones the person said it is not
  const [perhaps, setPerhaps] = useState<Previsto[]>([]); // or one of these, which were expected
  const notThese = useRef<Previsto[]>([]);
  const isThis = useRef<Previsto>(undefined); // what the person said it is
  const tried = useRef(new Set<string>()); // what was sent, and nobody knows whether it arrived
  const [kept, setKept] = useState<Partial<Values>>({}); // what it became, and the person saw
  const [wrong, setWrong] = useState<{ field?: string; error: string }>();
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);

  /** What is in the form, over what the lançamento is now. */
  function filled(detail: EntryDetail): Values {
    const now = values(detail);
    const all = { ...now, ...typed };
    if (base.kind_stays) all.kind = now.kind;
    // The one it has says nothing of what it is now, if that has another reason to be of one.
    if (typed.cartao === undefined && cardOf(all) !== cardOf(now)) {
      const only = cardOf(all) === "purchase" && offer.cartoes.length === 1;
      all.cartao = only ? String(offer.cartoes[0]!.id) : "";
    }
    const sides = contasOf(all, detail, typed);
    if (!theBanks) return { ...all, ...sides };
    // One side is the conta of the extrato. The other is another one.
    if (theBanks.doubt.cartao) return { ...all, conta: "", to_conta: "", cartao: String(theBanks.doubt.cartao) };
    const its = String(theBanks.doubt.conta);
    if (all.kind !== "transfer") return { ...all, conta: its, to_conta: "" };
    const other = (id: string) => (id === its ? "" : id);
    return theBanks.way === "in"
      ? { ...all, conta: other(sides.conta), to_conta: its }
      : { ...all, conta: its, to_conta: other(sides.to_conta) };
  }

  const contasOf = (all: Values, detail: EntryDetail, chosen: Partial<Values>) =>
    sides({ ...all, kind: all.kind as Entry["kind"] }, adding ? undefined : detail, chosen, offer);
  /** Did the person choose another than the one that would be there anyway? */
  const chose = (name: "conta" | "to_conta", all: Values, detail: EntryDetail) => {
    const { [name]: mine, ...others } = typed;
    return mine !== undefined && all[name] === mine && mine !== contasOf(all, detail, others)[name];
  };

  const theBanks = adding?.completing;
  const [ofAll, setOfAll] = useState(true); // the same of all that the question is about
  const onFatura = !!theBanks?.doubt.cartao;
  const kinds = onFatura
    ? KINDS.filter(([kind]) => kind === (theBanks!.way === "out" ? "expense" : "refund"))
    : theBanks ? KINDS.filter(([kind]) => kind === "transfer" || (kind === "expense") === (theBanks.way === "out")) : KINDS;
  const [is, was] = [values(base), values(begun)];
  const { bank } = base;
  const value = filled(base);
  const kind = value.kind as Entry["kind"];
  // The hour of now is no hour of another day: that one nobody said yet.
  if (adding && typed.time === undefined && value.date !== is.date) value.time = "";
  // Which cartão: of what is by credit card, and of a transfer that pays a fatura. The only one there is
  // is the one, of what was not by credit card until now.
  const cards = cartaoChoices(offer.cartoes, base);
  const hasCartao = onCartao(kind, value.method) && cards.length > 0 && !onFatura;
  const fresh = kind !== "transfer" && cardOf(value) !== cardOf(is);
  const from = contaChoices(offer, base.conta_id, base.conta);
  const to = contaChoices(offer, base.to_conta_id, base.to_conta);
  const theirs = theBanks && !onFatura && (kind === "transfer" && theBanks.way === "in" ? "to_conta" : "conta");
  const has = {
    conta: theirs !== "conta" && (from.length > 0 || to.length > 0) && hasConta({ kind, method: value.method }),
    to_conta: theirs !== "to_conta" && (from.length > 0 || to.length > 0) && hasTo({ kind, cartao: value.cartao }),
  };
  const unsaid = hasCartao && fresh && !value.cartao;
  const names = Object.keys(is) as Name[];
  // How a purchase is divided can be corrected when all of it is there; and only of all of it.
  const inParts = base.purchase.length > 0;
  const divided =
    !theBanks &&
    kind === "expense" &&
    base.divisible &&
    (whole || !inParts) &&
    (value.method === "credit_card" || is.installments !== "");
  const toSave = (detail: EntryDetail) => {
    const [now, all] = [values(detail), filled(detail)];
    return names.filter((name) => {
      if (name === "conta" || name === "to_conta") return has[name] && chose(name, all, detail);
      return (
        (name !== "installments" || divided) &&
        (name !== "cartao" || hasCartao) &&
        (!same(name, all[name], now[name]) ||
          (name === "cartao" && typed.cartao !== undefined && cardOf(all) !== cardOf(now)))
      );
    });
  };
  /** Typed here, and changed by someone else to something else. */
  const disputed = toSave(base).filter((name) => is[name] !== was[name] && kept[name] !== is[name]);

  const type = (name: Name) => (text: string) => {
    setTyped((had) => ({ ...had, [name]: text }));
    another();
    if (wrong?.field === name) setWrong(undefined);
  };

  function useTheirs(name: Name) {
    setTyped(({ [name]: _, ...rest }) => rest);
    setKept((had) => ({ ...had, [name]: is[name] })); // what is done to it from here on is no dispute
  }

  async function save(event: Event) {
    event.preventDefault();
    if (busy || base.entry.excluded) return;
    if (unsaid) {
      setWrong({ field: "cartao", error: "Escolha o cartão." });
      form.current!.querySelector<HTMLElement>("[name=cartao]")?.focus();
      return;
    }
    if (has.to_conta && value.conta && value.conta === value.to_conta) {
      setWrong({ field: "to_conta", error: "Escolha duas contas diferentes." });
      form.current!.querySelector<HTMLElement>("[name=to_conta]")?.focus();
      return;
    }
    if (adding) return add(adding);
    if (disputed.length) {
      setWrong({ error: CHOOSE_FIRST });
      form.current!.querySelector<HTMLElement>(".theirs button")?.focus();
      return;
    }
    const changed = toSave(base);
    if (!changed.length) return onDone();
    setBusy(true);
    setWrong(undefined);
    try {
      const sent = correction(base.entry.revision, value, changed);
      const its = sent.categories && { new_categories: newOnes(sent.categories, offer, begun) };
      await correct(base.entry.number, { ...sent, ...its, whole });
      onDone();
    } catch (problem) {
      const latest = now(problem);
      if (latest) {
        // Also when the answer to the first attempt was lost: then there is nothing left to save.
        if (!toSave(latest).length && !latest.entry.excluded) return onDone();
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

  const inParcelas = divided && value.installments !== "";
  const remaining = inParcelas && Number(left) < Number(value.installments) ? left : "";

  /** What is in the form is not what the person was asked about any more. */
  function another() {
    setAlike([]);
    setPerhaps([]);
    isThis.current = undefined;
  }

  async function add({ key, onAdded, onAlready }: Adding) {
    const { kind: _, categories, installments, person, method, cartao, conta, to_conta, ...texts } = value;
    const sent: Omit<NewEntry, "seen"> = {
      ...texts,
      key,
      kind,
      categories: namesIn(categories),
      new_categories: newOnes(namesIn(categories), offer, begun),
      method: method as NewEntry["method"],
      ...(hasCartao && { cartao: sentCartao(cartao) }),
      // Not sent, nobody said: nheww fills in the one that is shown.
      doubt: theBanks?.doubt.id ?? null,
      alike: !!theBanks?.others && ofAll,
      ...(has.conta && (theBanks || typed.conta !== undefined) && { conta: sentConta(conta) }),
      ...(has.to_conta && (theBanks || typed.to_conta !== undefined) && { to_conta: sentConta(to_conta) }),
      person: Number(person),
      installments: inParcelas ? Number(installments) : null,
      left: remaining ? Number(remaining) : null,
      each: inParcelas && each,
    };
    const all = JSON.stringify(sent);
    setBusy(true);
    setWrong(undefined);
    setAlike([]);
    setPerhaps([]);
    try {
      const done = await addEntry({
        ...sent,
        seen: seen.current,
        previsto: isThis.current ? which(isThis.current) : null,
        not_previstos: notThese.current.map(which),
      });
      const { detail, new: first } = done;
      tried.current.add(all);
      if (first || tried.current.size === 1) return onAdded(done);
      const { amount, ...others } = value;
      const { number, whole } = detail.entry;
      onAlready({ number, whole, typed: sent.each || remaining ? others : value });
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      if (problem.status === 0 || problem.status >= 500) tried.current.add(all);
      const field = unfit(problem);
      const found = alikeOf(problem);
      if (found) {
        setAlike(found.alike);
        setPerhaps(found.previstos);
      } else {
        // It does not wait any more, somebody said: what comes now is another answer.
        if (problem.status === 409) isThis.current = undefined;
        setWrong({ field, error: notAdded(problem) });
      }
      if (field) form.current!.querySelector<HTMLElement>(`[name=${field}]`)?.focus();
    } finally {
      setBusy(false);
    }
  }

  function addAnyway() {
    seen.current = [...seen.current, ...alike.map(({ number }) => number)];
    void add(adding!);
  }

  function addAs(one: Previsto | undefined) {
    isThis.current = one;
    if (!one) notThese.current = [...notThese.current, ...perhaps];
    void add(adding!);
  }

  async function undo() {
    try {
      onLearn(await restore(base.entry.number, whole));
    } catch (problem) {
      setWrong({ error: whyNot(problem) });
    }
  }

  /** What was typed of the one is not what the other costs, or when it was. */
  async function choose(other: boolean) {
    setWrong(undefined);
    try {
      if (!(await onChoose!(other))) return;
      setTyped(({ amount: _, date: __, time: ___, installments: ____, ...rest }) => rest);
      setKept({});
    } catch (problem) {
      setWrong({ error: whyNot(problem) });
    }
  }
  const over = monthsOver(base, whole, value, toSave(base));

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
  // Not what this person did themselves: bringing it back, below, or what is being saved, which the live
  // feed may tell of before the answer is here.
  const latest = base.history.at(-1);
  const meanwhile =
    !busy && base.entry.revision !== begun.entry.revision && latest?.done !== "restaurado";
  const { person, counterparty } = roles(kind);
  const fits = (method: string) => !theBanks || kind === "transfer" || (method !== "credit_card" && hasConta({ kind, method }));
  const list = useId();
  const changer = latest?.person ?? "Alguém";
  return (
    <form ref={form} method="post" noValidate onSubmit={save}>
      {before && (
        <p class="meanwhile" role="status">
          Este lançamento já estava registrado com o que você escreveu antes. Confira e salve o que
          mudou.
        </p>
      )}
      {meanwhile && (
        <div class="meanwhile" role="alert">
          {base.entry.excluded ? (
            <>
              <p>
                {changer} excluiu este lançamento enquanto você editava. O que você escreveu continua
                aqui. Para salvar, restaure antes o lançamento.
              </p>
              <button type="button" onClick={undo}>
                Restaurar
              </button>
            </>
          ) : (
            <p>
              {changedMeanwhile(latest?.person, "este lançamento")}
            </p>
          )}
        </div>
      )}
      {theBanks ? (
        <p class="the-banks">
          <b>R$&nbsp;{theBanks.amount}</b> {theBanks.way === "in" ? "entrou" : "saiu"} em {fullDay(theBanks.date)}
          <br />
          <span class="note">{onFatura ? "Na fatura" : "No extrato"}: {theBanks.text || "sem descrição"}</span>
        </p>
      ) : (
      <Labelled
        {...field("amount", whole ? (base.unknown_parcelas.length ? `Valor das ${base.entry.parcelas} parcelas em reais` : "Valor da compra em reais") : "Valor em reais")}
        note={bank && amountNote(bank, is.amount)}
        look="amount-field"
        letters={lettersOf(value.amount)}
      >
        {(more) => <input {...more} {...input("amount")} inputMode="decimal" placeholder="0,00" autocomplete="off" />}
      </Labelled>
      )}
      {!!theBanks?.others && (
        <div class="scope">
          <label>
            <input type="checkbox" checked={ofAll} onChange={(event) => setOfAll(event.currentTarget.checked)} />
            {theBanks.others === 1
              ? "Vale também para a outra movimentação desta pergunta"
              : `Vale também para as outras ${theBanks.others.toLocaleString("pt-BR")} movimentações desta pergunta`}
          </label>
        </div>
      )}
      {onChoose && base.entry.parcelas > 1 && (
        <fieldset class="scope">
          <legend>O que você quer mudar?</legend>
          <div class="ones">
            {[false, true].map((all) => (
              <label key={String(all)}>
                <input type="radio" name="whole" checked={whole === all} onChange={() => choose(all)} />
                {all ? `${base.unknown_parcelas.length ? "Todas as registradas" : "A compra toda"} (${base.entry.parcelas} parcelas)` : "Só esta parcela"}
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {!base.kind_stays && !onFatura && (
        <Labelled {...field("kind", "Tipo")} note={WHAT_IT_IS[kind]} group>
          {() => <Chips name="kind" value={kind} options={kinds} onChoose={type("kind")} />}
        </Labelled>
      )}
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
      <Labelled {...field("categories", "Categorias")} note={MORE_THAN_ONE} group>
        {(more) => (
          <Filing
            {...{ more }}
            name="categories"
            value={namesIn(value.categories)}
            usual={offer.categories}
            had={begun.entry.categories}
            canMake
            onChoose={(names) => type("categories")(linesOf(names))}
          />
        )}
      </Labelled>
      {!onFatura && <Labelled {...field("method", "Pagamento")} group>
        {() => (
          <Chips
            name="method"
            value={value.method}
            options={offer.methods.filter(({ code }) => fits(code)).map(({ code, name }) => [code, name] as const)}
            few={[...METHODS.filter(fits), ...(is.method === UNKNOWN ? [] : [is.method])]}
            other="Outro"
            others="Outro pagamento"
            none={is.method === UNKNOWN ? UNKNOWN : undefined}
            onChoose={type("method")}
          />
        )}
      </Labelled>}
      {hasCartao && (
        <Labelled {...field("cartao", kind === "transfer" ? "Paga a fatura de qual cartão? (opcional)" : "Cartão")} group>
          {() => (
            <Chips
              name="cartao"
              value={value.cartao}
              options={kind === "transfer" ? cards : [...cards, [OTHER, "Outro cartão"]]}
              none={kind === "transfer" ? "" : undefined}
              onChoose={type("cartao")}
            />
          )}
        </Labelled>
      )}
      {has.conta && (
        <div class="when-it-was sides">
          <Labelled {...field("conta", kind === "transfer" ? "De" : "Conta")}>
            {(more) => <Contas {...more} {...select("conta")} options={from} />}
          </Labelled>
          {has.to_conta && (
            <Labelled {...field("to_conta", "Para")}>
              {(more) => <Contas {...more} {...select("to_conta")} options={to} />}
            </Labelled>
          )}
        </div>
      )}
      {divided && (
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
      {adding && inParcelas && (
        <>
          <Group label="Esse é o valor">
            <Chips
              value={each ? "each" : ""}
              options={[
                ["", "da compra toda"],
                ["each", "de cada parcela"],
              ]}
              onChoose={(one) => setEach(!!one)}
            />
          </Group>
          <Plain label="Quanto falta pagar">
            {(id) => (
              <select id={id} value={remaining} onChange={(e) => setLeft(e.currentTarget.value)}>
                <option value="">Todas as {value.installments} parcelas</option>
                {Array.from({ length: Number(value.installments) - 1 }, (_, n) => n + 1)
                  .reverse()
                  .map((number) => (
                    <option key={number} value={number}>
                      {number === 1 ? "Falta 1" : `Faltam ${number}`} de {value.installments}
                    </option>
                  ))}
              </select>
            )}
          </Plain>
        </>
      )}
      <Labelled {...field("person", person)} group>
        {() => (
          <Chips
            name="person"
            value={value.person}
            options={offer.people.map(({ id, name }) => [String(id), name] as const)}
            none={is.person ? undefined : ""}
            onChoose={type("person")}
          />
        )}
      </Labelled>
      {/* What says when it was stands side by side where there is room. */}
      <div class="when-it-was">
        {!onFatura && (
        <Labelled
          {...field("date", inParts && whole ? firstDay(base) : remaining ? "Data da próxima parcela" : "Data")}
          note={bank && dateNote(bank, is.date, said("date", { ...is, date: bank.date }, offer))}
        >
          {(more) => <input {...more} {...input("date")} type="date" required />}
        </Labelled>
        )}
        <Labelled {...field("time", "Hora (opcional)")}>
          {(more) => <input {...more} {...input("time")} type="time" />}
        </Labelled>
      </div>
      <Labelled {...field("description", "Descrição")}>
        {(more) => <input {...more} {...input("description")} maxLength={200} autocomplete="off" />}
      </Labelled>
      {wrong && !wrong.field && (
        <p class="error" role="alert">
          {wrong.error}
        </p>
      )}
      {alike.length > 0 && <AlikeOnes {...{ alike, busy }} onAnyway={addAnyway} onNone={onDone} />}
      {perhaps.length > 0 && <PerhapsOnes {...{ perhaps, busy }} today={base.today} onSay={addAs} />}
      <p class="passed" role="status">
        {over && `Os gastos de ${over} também vão mudar.`}
      </p>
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

type ContasProps = JSX.IntrinsicElements["select"] & { options: (readonly [value: string, name: string])[] };

const Contas = ({ options, ...more }: ContasProps) => (
  <select {...more}>
    <option value="">Não informada</option>
    {options.map(([one, name]) => (
      <option key={one} value={one}>
        {name}
      </option>
    ))}
  </select>
);

const sentConta = (value: string) => (value ? Number(value) : null);

const which = ({ fixo, month }: Previsto) => ({ fixo, month });

/** Seen and read out as soon as it is there. */
export function useAttention() {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current!.focus({ preventScroll: true });
    box.current!.scrollIntoView({ block: "nearest" });
  }, []);
  return box;
}

interface PerhapsProps {
  perhaps: Previsto[];
  busy: boolean;
  today: string;
  onSay: (it: Previsto | undefined) => void;
}

/** What was expected may be this, with another amount or on another day: the person says. */
function PerhapsOnes({ perhaps, busy, today, onSay }: PerhapsProps) {
  const box = useAttention();
  const say = (it?: Previsto) => !busy && onSay(it);
  const several = perhaps.length > 1;
  return (
    <div class="meanwhile alike" role="alert" tabIndex={-1} ref={box}>
      <p>{several ? "Parece um destes, que estavam previstos:" : "Parece um fixo que estava previsto:"}</p>
      <ul>
        {perhaps.map((one) => (
          <li key={`${one.fixo} ${one.month}`}>
            <b>
              {one.name}, {one.estimate && "cerca de "}R$&nbsp;{one.amount}
            </b>
            <br />
            {stateOf(one, today)}
            <button
              type="button"
              aria-label={`É esse: ${one.name}, ${stateOf(one, today)}`}
              aria-disabled={busy}
              onClick={() => say(one)}
            >
              É esse
            </button>
          </li>
        ))}
      </ul>
      <button type="button" aria-disabled={busy} onClick={() => say()}>
        {several ? "Não é nenhum desses" : "É outro"}
      </button>
    </div>
  );
}

interface AlikeProps {
  alike: Entry[];
  busy: boolean;
  onAnyway: () => void;
  onNone: () => void;
}

/** What is in the ledger may be the same thing: the person says. */
function AlikeOnes({ alike, busy, onAnyway, onNone }: AlikeProps) {
  const box = useAttention();
  return (
    <div class="meanwhile alike" role="alert" tabIndex={-1} ref={box}>
      <p>
        {alike.length === 1
          ? "Parece que este lançamento já está registrado:"
          : "Parece que este lançamento já está registrado. Tem outros iguais:"}
      </p>
      <ul>
        {alike.map(({ number, counterparty, amount, date, category, method, person }) => (
          <li key={number}>
            <b>
              {counterparty}, R$ {amount}
            </b>
            <br />
            {[fullDay(date), category, method, person].filter(Boolean).join(", ")}
          </li>
        ))}
      </ul>
      <button type="button" aria-disabled={busy} onClick={() => !busy && onAnyway()}>
        É outro, registrar também
      </button>
      <button type="button" onClick={onNone}>
        É o mesmo, não registrar
      </button>
    </div>
  );
}

/** Of a purchase, the day that the days of the others follow. */
function firstDay({ purchase }: EntryDetail): string {
  const first = purchase.find(({ excluded }) => !excluded)?.which ?? 1;
  return first === 1 ? "Data da primeira parcela" : `Data da parcela ${first}`;
}

/** The months before this one whose figures a correction of a purchase changes, in words. */
function monthsOver(base: EntryDetail, whole: boolean, value: Values, changed: Name[]): string {
  const moves = changed.includes("date") || changed.includes("installments");
  const divides = !base.purchase.length && changed.includes("installments");
  if (!divides && !whole) return "";
  if (!moves && !changed.some((name) => ["amount", "categories", "method", "person"].includes(name))) {
    return "";
  }
  const there = base.purchase.filter(({ excluded }) => !excluded).map(({ date }) => date);
  const months = (there.length ? there : [base.entry.date]).map((date) => date.slice(0, 7));
  if (moves && value.date) {
    const count = changed.includes("installments") ? Number(value.installments || 1) : months.length;
    const [year, month] = value.date.split("-").map(Number);
    for (let n = 0; n < count; n++) {
      months.push(new Date(Date.UTC(year!, month! - 1 + n, 1)).toISOString().slice(0, 7));
    }
  }
  return monthsBetween(months.filter((month) => month < base.today.slice(0, 7)).sort());
}

const times = Array.from({ length: 23 }, (_, i) => String(i + 2));

/** The usual ones, and the one it has even if that is not among them. */
const options = (usual: string[], own: string) =>
  !own || usual.includes(own) ? usual : [own, ...usual];

function correction(revision: number, value: Values, changed: Name[]): EntryCorrection {
  const { kind, categories, installments, person, method, cartao, conta, to_conta, ...texts } = value;
  const all = {
    ...texts,
    kind: kind as EntryCorrection["kind"],
    categories: namesIn(categories),
    method: method as EntryCorrection["method"],
    cartao: sentCartao(cartao),
    conta: sentConta(conta),
    to_conta: sentConta(to_conta),
    installments: installments ? Number(installments) : null,
    person: Number(person),
  };
  // Another kind may need a categoria: what is wrong with them is then said at their field.
  const sent = changed.includes("kind") ? new Set([...changed, "categories" as const]) : changed;
  return { revision, ...Object.fromEntries([...sent].map((name) => [name, all[name]])) };
}

/** Why it is of a cartão: it was bought with it, or it pays its fatura. */
const cardOf = ({ kind, method }: Values) =>
  kind === "transfer" ? "fatura" : kind !== "income" && method === "credit_card" ? "purchase" : "";

/** What a field of the lançamento says, for people. */
function said(name: Name, now: Values, { methods, people, cartoes, contas }: Choices): string {
  const text = now[name];
  if (name === "amount") return `R$ ${text}`;
  if (name === "categories") return namesIn(text).join(", ") || "sem categoria";
  if (name === "date") return text.split("-").reverse().join("/");
  if (name === "kind") return KINDS.find(([code]) => code === text)![1];
  if (name === "method") return methods.find(({ code }) => code === text)?.name ?? text;
  if (name === "person") return people.find(({ id }) => String(id) === text)?.name ?? "não informado";
  if (name === "cartao") return cartoes.find(({ id }) => String(id) === text)?.name ?? "outro cartão";
  if (name === "conta" || name === "to_conta") return contas.find(({ id }) => String(id) === text)?.name ?? "não informada";
  if (name === "time") return text || "não informada";
  if (name === "installments") return text ? `${text}x` : "à vista";
  return text;
}

function Plain({ label, children }: { label: string; children: (id: string) => ComponentChildren }) {
  const id = useId();
  return (
    <div class="field">
      <label for={id}>{label}</label>
      {children(id)}
    </div>
  );
}

/** The same, of a choice made with buttons. */
function Group({ label, children }: { label: string; children: ComponentChildren }) {
  const id = useId();
  return (
    <div class="field" role="group" aria-labelledby={id}>
      <span class="label" id={id}>
        {label}
      </span>
      {children}
    </div>
  );
}

interface LabelledProps {
  name: Name;
  label: string;
  error?: string;
  group?: boolean; // a choice made with buttons
  look?: string; // more classes of the whole of it
  letters?: number; // how long its text is, when it is as large as it can be
  note?: string | null; // what to know before it is changed; of a group, what the chosen one is
  theirs?: string; // what somebody else made of it while the person was typing something else
  onTheirs: () => void;
  onMine: () => void;
  children: (more: {
    id: string;
    "aria-invalid"?: boolean;
    "aria-describedby"?: string;
  }) => ComponentChildren;
}

function Labelled(props: LabelledProps) {
  const { name, label, group, look = "", letters, note: known, error, theirs, onTheirs, onMine, children } = props;
  const id = useId();
  const note = `${id}-note`;
  const about = [known && `${id}-known`, (error || theirs !== undefined) && note].filter(Boolean).join(" ");
  return (
    <div
      class={`field ${look}`}
      style={letters ? { "--letters": letters } : undefined}
      data-field={name}
      role={group ? "group" : undefined}
      aria-labelledby={group ? `${id}-label` : undefined}
      aria-describedby={(group && about) || undefined}
    >
      {group ? (
        <span class="label" id={`${id}-label`}>
          {label}
        </span>
      ) : (
        <label for={id}>{label}</label>
      )}
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": about || undefined,
      })}
      {known && (
        <p id={`${id}-known`} class="note" aria-live={group ? "polite" : undefined}>
          {inOnePiece(known)}
        </p>
      )}
      {error && (
        <p id={note} class="error" role="alert">
          {error}
        </p>
      )}
      {theirs !== undefined && (
        <Theirs {...{ label, onTheirs, onMine }} said={theirs} id={error ? undefined : note} />
      )}
    </div>
  );
}
