// The credit cards in the Painel: the faturas of each, the page of one fatura, the form of a cartão, and
// what the form of a lançamento asks about them. On which fatura something is, and what it comes to, is
// worked out by the program (cartoes.py).
//
// The form is as the one of a cota (cotas.tsx): it holds the cartão as it is now and, apart from it, only
// what the person typed.
import type { ComponentChildren } from "preact";
import { useEffect, useId, useRef, useState } from "preact/hooks";
import { addCartao, cartaoNow, changeCartao, fatura, removeCartao, unfit, why } from "./api";
import type {
  Behind,
  CardDigits,
  Cartoes,
  CartaoShown,
  Choices,
  Entry,
  EntryDetail,
  FaturaBehind,
  FaturaShown,
  Painel,
  Person,
  Proposed,
} from "./api-types";
import { REAIS } from "./amount";
import type { Editable } from "./entry";
import { changedMeanwhile, Field } from "./field";
import { FilledIn, Frame, Gone, Loading, useAsBegun, useProposed, useTyped, whyOf } from "./form";
import { Icon } from "./icons";
import { inOnePiece } from "./links";
import { cameBack, type Panel, positive } from "./painel";
import { howMany, Lines, Problem } from "./painel-page";
import { dayName } from "./periods";
import { swap } from "./place";
import { placeOf } from "./search";

// --- the address of a fatura -----------------------------------------------------------------------------

/** What the address says in place of a period: a fatura is of no month. */
const FATURA = "fatura";
const nameOf = (cartao: number, month: string) => `${cartao}-${month}`;
export const faturaPlace = (cartao: number, month: string) => `#/painel/${FATURA}/${nameOf(cartao, month)}`;
/** Of an address, or of what the list is asked for. */
export const inFatura = (place: string) => place.replace("#/painel/", "").startsWith(`${FATURA}/`);

/** A fatura as a list of lançamentos, which is what its page shows. */
export type FaturaList = Behind & { fatura: FaturaBehind };

export async function faturaAt(name: string): Promise<FaturaList> {
  const [cartao = "", ...month] = name.split("-");
  const found = await fatura(cartao, month.join("-"));
  const { ledger, today, entries, cartao: named } = found;
  return {
    ...{ ledger, today, entries, name: named, fatura: found },
    ...{ period: null, of: FATURA, amount: found.fatura.total, totals: null, pending: [],
    previstos: [], savings: [], count: entries.length },
  };
}

// --- in words ----------------------------------------------------------------------------------------------

const isPaid = ({ state, paid, left }: FaturaShown) => state === "closed" && paid !== null && left === "0,00";

function titleOf(one: FaturaShown): string {
  if (isPaid(one)) return "Fatura paga";
  return { closed: "Fatura fechada", open: "Fatura aberta", coming: "Próxima fatura" }[one.state];
}

function due({ due: day }: FaturaShown, today: string): string {
  if (day === today) return "vence hoje";
  return `${day < today ? "venceu" : "vence"} em ${dayName(day, today)}`;
}

/** "30/11", with its year when that is another one. */
export const withYear = (day: string, today: string) =>
  day.slice(0, 4) === today.slice(0, 4) ? short(day) : day.split("-").reverse().join("/");
const short = (day: string) => day.split("-").reverse().slice(0, 2).join("/");

/** "Fecha em 10/01 e vence em 17/01": the year goes without saying, of the faturas around now. */
function inShort(one: FaturaShown, today: string): string {
  const { closes, due: day, state } = one;
  const last = day === today ? "vence hoje" : `${day < today ? "venceu" : "vence"} em ${short(day)}`;
  return `${state === "closed" ? "Fechou" : "Fecha"} em ${short(closes)} e ${last}`;
}

/** "Fecha em 10 de janeiro e vence em 17 de janeiro" */
function daysOf(one: FaturaShown, today: string): string {
  const closes = `${one.state === "closed" ? "Fechou" : "Fecha"} em ${dayName(one.closes, today)}`;
  return `${closes} e ${due(one, today)}`;
}

/** What was paid of it, when somebody said so. */
function paidOf(one: FaturaShown): string {
  if (one.paid === null || isPaid(one)) return "";
  return `Já foram pagos R$ ${one.paid}. Faltam R$ ${one.left}.`;
}

/** Where its figures come from. */
function Source({ one }: { one: FaturaShown }) {
  const { sent, state } = one;
  if (!sent) {
    return (
      <p class="note">
        Calculada pelo que está registrado.{state === "closed" && " Mande a fatura do banco na conversa para eu conferir."}
      </p>
    );
  }
  const { open, checked, waits, waits_amount, parcelas, parcelas_amount, says_total } = sent;
  const how = open
    ? "Uma parcial desta fatura já foi conferida. O total é calculado pelo que está registrado."
    : `${checked ? "Conferida com a fatura do banco." : "Total da fatura do banco, que ainda está em conferência."}${says_total ? "" : " O arquivo não diz o total, e este é a soma das compras."}`;
  return (
    <>
      <p class="note">
        {open && !checked ? "Uma parcial desta fatura está em conferência. O total é calculado pelo que está registrado." : how}
      </p>
      {waits > 0 && (
        <p class="note">
          {inOnePiece(
            waits === 1 ? `1 movimentação espera uma resposta, R$ ${waits_amount}.` : `${waits.toLocaleString("pt-BR")} movimentações esperam uma resposta, R$ ${waits_amount} ao todo.`,
          )}
        </p>
      )}
      {parcelas > 0 && (
        <p class="note">
          {inOnePiece(
            parcelas === 1 ? `1 parcela não tem lançamento, R$ ${parcelas_amount}.` : `${parcelas.toLocaleString("pt-BR")} parcelas não têm lançamento, R$ ${parcelas_amount} ao todo.`,
          )}
        </p>
      )}
      <a class="link" href={`#/painel/conferencia/${sent.conferencia}`}>
        Ver a conferência
      </a>
    </>
  );
}

/** What people told, and the bank does not have on this one. */
function NotThere({ seen: { entries, not_there }, today }: { seen: FaturaBehind; today: string }) {
  const those = entries.filter(({ number }) => not_there.includes(number));
  if (!those.length) return null;
  return (
    <div class="not-there">
      <p class="note">{those.length === 1 ? "Este lançamento não está na fatura do banco:" : "Estes lançamentos não estão na fatura do banco:"}</p>
      <ul class="note">
        {those.map(({ number, counterparty, amount, date }) => (
          <li key={number}>{inOnePiece(`${counterparty}, R$ ${amount}, ${dayName(date, today)}`)}</li>
        ))}
      </ul>
    </div>
  );
}

/** What it comes to; when more came back in estornos than was bought, the bank owes it. */
const Total = ({ amount }: { amount: string }) => (
  <>
    {cameBack(amount) && "crédito de "}
    {REAIS}
    {positive(amount)}
  </>
);

// --- in the Painel -----------------------------------------------------------------------------------------

/** One of them, a new one that a conta pays, or the one of a fatura that waits for it. */
export type WhichCartao = number | { conta: number } | { extrato: number };

interface CartaoListProps {
  panel: Panel;
  seen: Painel;
  onEdit: (which: WhichCartao) => void;
}

/** The part of the Painel with the faturas of now. A month that is not this one does not have it. They are registered
 * in a page of their own, with the contas that pay them (contas.tsx). */
export function CartaoList({ panel, seen, onEdit }: CartaoListProps) {
  const { cartoes, loose, today } = seen;
  const id = useId();
  if (!cartoes) return null;
  return (
    <section class="cartoes" aria-labelledby={id}>
      <div class="head">
        <h2 id={id} tabIndex={-1}>
          Cartões
        </h2>
        <a class="link" href="#/contas">
          Contas e cartões
        </a>
      </div>
      <p class="done" role="status">
        {panel.contaSaid}
      </p>
      {cartoes.length === 0 ? (
        <p class="note">
          Cadastre seus cartões em Contas e cartões. O nheww mostra quanto já tem em cada fatura e avisa um dia antes de
          vencer.
        </p>
      ) : (
        cartoes.map((one) => <CartaoIn key={one.id} {...{ panel, one, today, onEdit }} />)
      )}
      <Loose count={loose} some={cartoes.length > 0} />
    </section>
  );
}

interface CartaoInProps {
  panel: Panel;
  one: CartaoShown;
  today: string;
  digits?: boolean; // say which cards buy on it
  onEdit: (which: WhichCartao) => void;
}

/** A cartão with its faturas of now. */
export function CartaoIn({ panel, one, today, digits, onEdit }: CartaoInProps) {
  const edit = () => {
    panel.tellOfConta("");
    onEdit(one.id);
  };
  return (
    <div class="cartao" role="group" aria-label={one.name}>
      <div class="head">
        <h3>{one.name}</h3>
        <button type="button" class="link" aria-label={`Editar o cartão ${one.name}`} onClick={edit}>
          Editar
        </button>
      </div>
      {digits && one.digits.length > 0 && <p class="note">{digitsSaid(one.digits)}</p>}
      {digits && one.checked_until && <p class="note">Conferido até {withYear(one.checked_until, today)}</p>}
      <ul aria-label={`Faturas do cartão ${one.name}`}>
        {one.faturas.map((each) => (
          <li key={each.month}>
            <FaturaLink cartao={one.id} one={each} today={today} />
          </li>
        ))}
      </ul>
    </div>
  );
}

/** What is on no fatura because nobody said the cartão. */
export function Loose({ count, some }: { count: number; some: boolean }) {
  if (!count || !some) return null;
  return (
    <p class="note loose">
      {count === 1
        ? "1 compra no crédito está sem cartão e não aparece em nenhuma fatura."
        : `${count.toLocaleString("pt-BR")} compras no crédito estão sem cartão e não aparecem em nenhuma fatura.`}{" "}
      <a class="link" href={placeOf({ method: "credit_card" })}>
        Ver compras no crédito
      </a>
    </p>
  );
}

const names = new Intl.ListFormat("pt-BR");
const USES: Record<CardDigits["use"], string> = { holder: "Titular", additional: "Adicional", virtual: "Virtual" };

/** "Finais 1234 (Ana), 5678 (Ana, virtual) e 4321 (adicional)" */
function digitsSaid(all: readonly CardDigits[]): string {
  const each = all.map(({ digits, use, name }) => {
    const who = [name, use !== "holder" && USES[use].toLowerCase()].filter(Boolean).join(", ");
    return who ? `${digits} (${who})` : digits;
  });
  return `${each.length === 1 ? "Final" : "Finais"} ${names.format(each)}`;
}

function FaturaLink({ cartao, one, today }: { cartao: number; one: FaturaShown; today: string }) {
  const { month, total, entries } = one;
  return (
    <a
      class="fatura"
      href={faturaPlace(cartao, month)}
      data-of={nameOf(cartao, month)}
    >
      <span class="which">{titleOf(one)}</span>{" "}
      <b class="amount">
        <Total amount={total} />
      </b>{" "}
      <span class="about">
        {inShort(one, today)}. {entries ? `${howMany(entries, "lançamento").replace(" ", "\u00a0")}.` : "Sem\u00a0lançamentos."}{" "}
        {inOnePiece(paidOf(one))}
        {one.sent?.checked && !one.sent.open && " Conferida."}
      </span>
    </a>
  );
}

// --- one fatura --------------------------------------------------------------------------------------------

export function FaturaPage({ panel, onEdit }: { panel: Panel; onEdit: (what: Editable) => void }) {
  const { list } = panel;
  const seen = panel.listed;
  if (!seen || !("fatura" in seen)) {
    return (
      <>
        <h1 tabIndex={-1}>Fatura</h1>
        {list.problem ? <Problem of={list} /> : <p class="note">Carregando…</p>}
      </>
    );
  }
  const { today } = seen;
  const { cartao, fatura: one, earlier, later } = seen.fatura;
  const [id] = list.answers!.split("/")[1]!.split("-");
  const paid = paidOf(one);
  const beside = (month: string, label: string, icon: "left" | "right") => (
    <button type="button" class="icon" aria-label={label} title={label} onClick={() => swap(faturaPlace(Number(id), month))}>
      <Icon of={icon} />
    </button>
  );
  return (
    <>
      <div class="head">
        <h1 tabIndex={-1}>
          {cartao}
          <span class="hidden">: fatura que {due(one, today)}</span>
        </h1>
        <div class="around">
          {beside(earlier, "Fatura anterior", "left")}
          {beside(later, "Fatura seguinte", "right")}
        </div>
      </div>
      <p class="total">
        <Total amount={one.total} />
      </p>
      <p class="note">
        {(one.state === "open" || isPaid(one)) && `${titleOf(one)}. `}
        {daysOf(one, today)}. {inOnePiece(paid)}
      </p>
      <p class="note">
        Compras de {dayName(one.first, today)} a {dayName(one.last, today)}.
      </p>
      <Source one={one} />
      <NotThere seen={seen.fatura} today={today} />
      {panel.chat.connected && <Problem of={list} />}
      {seen.count === 0 && <p class="nothing">Nenhum lançamento nesta fatura.</p>}
      <Lines {...{ panel, seen, onEdit }} />
    </>
  );
}

// --- in the form of a lançamento -----------------------------------------------------------------------------

/** The choice of a cartão that is not registered. */
export const OTHER = "0";

/** Is a cartão asked for? Of what was spent by credit card, and of a transfer, which may pay a fatura. */
export const onCartao = (kind: Entry["kind"], method: string) =>
  kind === "transfer" || (kind !== "income" && method === "credit_card");

/** The ones there are, and the one it has even if that was removed. */
export function cartaoChoices(cartoes: Choices["cartoes"], { cartao, cartao_id }: EntryDetail) {
  const all = cartoes.map(({ id, name }) => [String(id), name] as const);
  if (cartao === null || cartoes.some(({ id }) => id === cartao_id)) return all;
  return [[String(cartao_id), cartao] as const, ...all];
}

export const sentCartao = (value: string) => (value === "" || value === OTHER ? null : Number(value));

// --- the form of a cartão ------------------------------------------------------------------------------------

interface DialogProps {
  panel: Panel;
  which: WhichCartao;
  onClose: (gone: boolean) => void; // `gone`: with its cartão, what it was opened from goes too
}

export function CartaoDialog({ panel, which, onClose }: DialogProps) {
  const [removing, setRemoving] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const removed = useRef(false);
  const { begun, seen } = useAsBegun(panel.cartoes);
  const extrato = typeof which === "object" && "extrato" in which ? which.extrato : undefined;
  const { says, problem, waits, retry } = useProposed(extrato);

  const find = (list: Cartoes) => list.cartoes.find((one) => one.id === which);
  const close = () => dialog.current!.close(); // the focus goes back to where it was
  const finish = (now: Cartoes, said: string) => {
    removed.current = typeof which === "number" && !find(now);
    panel.tellOfConta(said);
    close();
    panel.cartoes.take(now);
  };
  const now = seen && find(seen);
  const gone = !!begun && typeof which === "number" && !now;
  if (gone) removed.current = true;
  let title = typeof which !== "number" ? "Novo cartão" : "Editar cartão";
  if (removing && now) title = `Remover o cartão ${now.name}?`;
  return (
    <Frame {...{ dialog, title }} step={removing} onClose={() => onClose(removed.current)}>
      {!begun || !seen || waits ? (
        <Loading
          error={whyOf(problem ?? panel.cartoes.problem)}
          onRetry={() => (problem ? retry() : panel.cartoes.retry())}
          onClose={close}
        />
      ) : gone ? (
        <Gone said="Este cartão não está mais na lista." onClose={close} />
      ) : (
        <>
          {/* It stays, with what was typed, while the person is asked about removing. */}
          <div hidden={removing}>
            <CartaoForm
              list={seen}
              under={typeof which === "object" && "conta" in which ? which.conta : undefined}
              extrato={extrato}
              says={says}
              base={now || undefined}
              begun={find(begun)}
              onLearn={(latest) =>
                panel.cartoes.take({
                  ...seen,
                  cartoes: seen.cartoes.map((one) =>
                    one.id === latest.id && one.revision < latest.revision ? latest : one,
                  ),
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
            </CartaoForm>
          </div>
          {removing && now && <Removing one={now} onDone={finish} onBack={() => setRemoving(false)} />}
        </>
      )}
    </Frame>
  );
}

type Name = "name" | "conta" | "closes" | "due" | "digits";
type Values = Record<Name, string>;
const LABELS: Values = {
  name: "Nome",
  conta: "Conta que paga a fatura",
  closes: "Dia em que a fatura fecha",
  due: "Dia em que a fatura vence",
  digits: "Finais do cartão",
};
const values = (one?: CartaoShown): Values => ({
  name: one?.name ?? "",
  conta: String(one?.conta ?? ""),
  closes: String(one?.closes ?? ""),
  due: String(one?.due ?? ""),
  digits: written((one?.digits ?? []).map(({ digits, use, person }) => ({ digits, use, person: String(person ?? NOBODY) }))),
});

interface FormProps {
  list: Cartoes;
  under?: number; // the conta a new one was begun in
  extrato?: number; // the fatura that waits for this new one, and what it says of it
  says?: Proposed;
  base?: CartaoShown; // as it is now; undefined: a new one
  begun?: CartaoShown; // as it was when the form opened
  onLearn: (one: CartaoShown) => void;
  onDone: (now: Cartoes, said: string) => void;
  onCancel: () => void;
  children: ComponentChildren;
}

function CartaoForm({ list, under, extrato, says, base, begun, onLearn, onDone, onCancel, children }: FormProps) {
  const [take, setTake] = useState(list.cartoes.length === 0);
  const input = useRef<HTMLInputElement>(null);
  const conta = useId();
  // Of a new one: what most of them have, for the person to go on from.
  const [fresh] = useState<Values>(() => {
    if (says?.cartao) {
      const { name, conta, digits, person, closes, due } = says.cartao;
      const uses = written([{ digits, use: "holder", person: String(person ?? "") }]);
      return { name, conta: String(conta ?? ""), closes: String(closes ?? ""), due: String(due ?? ""), digits: uses };
    }
    const owners = list.contas.find(({ id }) => id === under)?.owners ?? [];
    const person = owners.length === 1 ? String(owners[0]) : "";
    return { ...values(), conta: String(under ?? ""), digits: written([{ digits: "", use: "holder", person }]) };
  });

  const [is, was] = base ? [values(base), values(begun)] : [fresh, fresh];
  const { value, changed, wrong, setWrong, busy, setBusy, form, type, errorOf, settled, theirs } = useTyped("cartao", is, was);
  const contaName = (id: string) => list.contas.find((one) => String(one.id) === id)?.name;

  async function save(event: Event) {
    event.preventDefault();
    if (busy || !settled()) return;
    if (base && !changed.length) return onCancel();
    if (!value.name.trim()) return setWrong({ field: "name", error: "Dê um nome para o cartão." });
    if (!contaName(value.conta)) return setWrong({ field: "conta", error: "Escolha a conta que paga a fatura." });
    const missing = (["closes", "due"] as const).find((name) => !value[name]);
    if (missing) return setWrong({ field: missing, error: "Escolha o dia." });
    const digits = rowsOf(value.digits).filter((one) => one.digits.trim());
    if (digits.some((one) => !isWhole(one))) return setWrong({ field: "digits", error: "Escreva os 4 últimos números do cartão." });
    const whose = digits.find((one) => !one.person);
    if (whose) return setWrong({ field: "digits", error: `Escolha quem usa o final ${whose.digits}.` });
    const all = {
      name: value.name,
      conta: Number(value.conta),
      closes: Number(value.closes),
      due: Number(value.due),
      digits: digits.map(({ digits, use, person }) => ({ digits, use, person: person === NOBODY ? null : Number(person) })),
    };
    setBusy(true);
    setWrong(undefined);
    try {
      if (base) {
        const sent = Object.fromEntries(changed.map((name) => [name, all[name]]));
        onDone(await changeCartao(base.id, { revision: base.revision, ...sent }), "Cartão salvo.");
      } else onDone(await addCartao({ ...all, take: take && list.loose > 0, extrato: extrato ?? null }), "Cartão cadastrado.");
    } catch (problem) {
      const latest = cartaoNow(problem);
      setBusy(false);
      if (latest) return onLearn(latest);
      setWrong({ field: unfit(problem), error: why(problem) });
    }
  }

  const day = (name: "closes" | "due", note?: string) => (
    <DayField
      label={LABELS[name]}
      value={value[name]}
      onValue={(day) => {
        type(name)(day);
        if (wrong?.field === "due") setWrong(undefined); // it may be about both
      }}
      error={errorOf(name)}
      note={[note, Number(value[name]) > 28 && "Nos meses mais curtos, fica no último dia."].filter(Boolean).join(" ")}
    >
      {theirs(name, LABELS[name], `dia ${is[name]}`)}
    </DayField>
  );
  // While it is being saved, what the live feed tells of is most likely that.
  const meanwhile = !busy && base && begun && base.revision !== begun.revision;
  return (
    <form ref={form} method="post" noValidate onSubmit={save}>
      {meanwhile && (
        <p class="meanwhile" role="alert">
          {changedMeanwhile(base.changed_by, "este cartão")}
        </p>
      )}
      {says && <FilledIn file={says.file} />}
      <div class="field">
        <Field
          label={LABELS.name}
          hint="Como vocês chamam o cartão na conversa."
          value={value.name}
          onValue={type("name")}
          input={input}
          maxLength={40}
          error={errorOf("name")}
          autocomplete="off"
        />
        {theirs("name", LABELS.name, is.name)}
      </div>
      <div class="field">
        <label for={conta}>{LABELS.conta}</label>
        <select
          id={conta}
          value={contaName(value.conta) ? value.conta : ""}
          aria-invalid={errorOf("conta") ? true : undefined}
          aria-describedby={errorOf("conta") ? `${conta}-note` : undefined}
          onChange={(event) => type("conta")(event.currentTarget.value)}
        >
          {!contaName(value.conta) && <option value="">Escolha a conta</option>}
          {list.contas.map(({ id, name }) => (
            <option key={id} value={String(id)}>
              {name}
            </option>
          ))}
        </select>
        {errorOf("conta") && (
          <p id={`${conta}-note`} class="error" role="alert">
            {errorOf("conta")}
          </p>
        )}
        {theirs("conta", LABELS.conta, contaName(is.conta) ?? "outra conta")}
      </div>
      {day("closes", "O que for comprado nesse dia já vai para a fatura seguinte.")}
      {day("due")}
      {base && <p class="note">Se os dias mudarem, as faturas que já fecharam ficam como estão.</p>}
      <DigitsField value={value.digits} people={list.people} error={errorOf("digits")} onValue={type("digits")}>
        {theirs("digits", LABELS.digits, base?.digits.length ? names.format(base.digits.map(({ digits }) => digits)) : "nenhum final")}
      </DigitsField>
      {!base && list.loose > 0 && (
        <div class="scope">
          <label>
            <input type="checkbox" checked={take} onChange={(event) => setTake(event.currentTarget.checked)} />
            {list.loose === 1
              ? "Colocar neste cartão a compra no crédito que está sem cartão"
              : `Colocar neste cartão as ${list.loose.toLocaleString("pt-BR")} compras no crédito que estão sem cartão`}
          </label>
        </div>
      )}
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
          {says ? "Agora não" : "Cancelar"}
        </button>
      </div>
      {children}
    </form>
  );
}

// The digits, in the one text that the form keeps of each field: "1234 holder 1", a line for each.

interface Row {
  digits: string;
  use: CardDigits["use"];
  person: string; // its number, NOBODY, or "" before anybody said
}
/** Whoever uses it has no login, as a child. */
const NOBODY = "0";

const written = (rows: readonly Row[]) => rows.map(({ digits, use, person }) => [digits, use, person].join("|")).join("\n");
const rowsOf = (text: string): Row[] =>
  text.split("\n").flatMap((line) => {
    const [digits, use, person] = line.split("|") as [string, Row["use"], string];
    return line ? [{ digits, use, person }] : [];
  });
const isWhole = ({ digits }: Row) => /^[0-9]{4}$/.test(digits.trim());

interface DigitsFieldProps {
  value: string;
  people: readonly Person[];
  error?: string;
  onValue: (value: string) => void;
  children: ComponentChildren;
}

/** The last four of each card that buys on it, who uses it, and which kind it is. */
function DigitsField({ value, people, error, onValue, children }: DigitsFieldProps) {
  const id = useId();
  const add = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const [added, setAdded] = useState(0);
  const rows = rowsOf(value);
  const change = (at: number, what: Partial<Row>) =>
    onValue(written(rows.map((one, n) => (n === at ? { ...one, ...what } : one))));
  useEffect(() => {
    if (added) list.current?.querySelector<HTMLElement>("li:last-child input")?.focus();
  }, [added]);
  /** The error is about one of them: the first that is not whole or, of what the program said, the one it names. */
  const about = (one: Row) => !!error && (error.includes("últimos") ? !!one.digits.trim() && !isWhole(one) : error.includes(one.digits) && isWhole(one));
  return (
    <fieldset class="scope digits" aria-describedby={`${id}-note`}>
      <legend>{LABELS.digits} (opcional)</legend>
      <p id={`${id}-note`} class={error ? "error" : "note"} role={error ? "alert" : undefined}>
        {error || "Os 4 últimos números. Inclua os cartões adicionais e os virtuais."}
      </p>
      {children}
      {rows.length > 0 && (
        <ul ref={list}>
          {rows.map((one, n) => {
            const of = one.digits.trim() || `número ${n + 1}`;
            const unsaid = about(one) && isWhole(one) && !one.person;
            return (
              <li key={n}>
                <label class="field">
                  <span class="label">Final</span>
                  <input
                    value={one.digits}
                    inputMode="numeric"
                    maxLength={4}
                    autocomplete="off"
                    aria-invalid={(about(one) && !unsaid) || undefined}
                    aria-describedby={about(one) ? `${id}-note` : undefined}
                    onInput={(event) => change(n, { digits: event.currentTarget.value.replace(/\D/g, "") })}
                  />
                </label>
                <label class="field">
                  <span class="label">Quem usa</span>
                  <select
                    value={one.person}
                    aria-invalid={unsaid || undefined}
                    aria-describedby={unsaid ? `${id}-note` : undefined}
                    onChange={(event) => change(n, { person: event.currentTarget.value })}
                  >
                    {!one.person && <option value="">Escolha</option>}
                    {people.map(({ id, name }) => (
                      <option key={id} value={String(id)}>
                        {name}
                      </option>
                    ))}
                    <option value={NOBODY}>Outra pessoa</option>
                  </select>
                </label>
                <label class="field">
                  <span class="label">Tipo</span>
                  <select value={one.use} onChange={(event) => change(n, { use: event.currentTarget.value as Row["use"] })}>
                    {Object.entries(USES).map(([use, said]) => (
                      <option key={use} value={use}>
                        {said}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  type="button"
                  class="icon"
                  aria-label={`Remover o final ${of}`}
                  title="Remover"
                  onClick={() => {
                    onValue(written(rows.filter((_, at) => at !== n)));
                    add.current!.focus();
                  }}
                >
                  <Icon of="close" size={18} />
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <button
        ref={add}
        type="button"
        class="link"
        onClick={() => {
          onValue(written([...rows, { digits: "", use: rows.length ? "additional" : "holder", person: "" }]));
          setAdded(added + 1);
        }}
      >
        Adicionar final
      </button>
    </fieldset>
  );
}

interface DayFieldProps {
  label: string;
  value: string;
  onValue: (day: string) => void;
  error?: string;
  note: string;
  children: ComponentChildren;
}

function DayField({ label, value, onValue, error, note, children }: DayFieldProps) {
  const id = useId();
  return (
    <div class="field">
      <label for={id}>{label}</label>
      <select
        id={id}
        value={value}
        aria-invalid={error ? true : undefined}
        aria-describedby={error || note ? `${id}-note` : undefined}
        onChange={(event) => onValue(event.currentTarget.value)}
      >
        {!value && <option value="">Escolha o dia</option>}
        {Array.from({ length: 31 }, (_, n) => (
          <option key={n} value={String(n + 1)}>
            {n + 1}
          </option>
        ))}
      </select>
      {error ? (
        <p id={`${id}-note`} class="error" role="alert">
          {error}
        </p>
      ) : (
        note && (
          <p id={`${id}-note`} class="note">
            {note}
          </p>
        )
      )}
      {children}
    </div>
  );
}

interface RemovingProps {
  one: CartaoShown;
  onDone: (now: Cartoes, said: string) => void;
  onBack: () => void;
}

function Removing({ one, onDone, onBack }: RemovingProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [seen] = useState(one.revision); // what the person is deciding on
  async function remove() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      onDone(await removeCartao(one.id, { revision: seen }), `Você removeu o cartão ${one.name}.`);
    } catch (problem) {
      setError(why(problem));
      setBusy(false);
    }
  }
  return (
    <div class="leave">
      <p>
        As faturas dele saem do Painel, e o nheww não avisa mais do vencimento. Os lançamentos continuam
        registrados, com o nome do cartão.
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
