// Which contas the form of a lançamento shows before the person chooses any: the ones nheww will fill in when it is
// saved. The rule, and why it is so, is in src/nheww/moved.py, which decides; this has to say the same.
import type { Choices, Entry, EntryDetail } from "./api-types";

export interface Sides {
  conta: string; // "": none
  to_conta: string;
}

interface Facts {
  kind: Entry["kind"];
  method: string;
  person: string;
  counterparty: string;
  cartao: string;
}

const NO_CONTA = ["cash", "voucher"];

/** Can it have one? */
export const hasConta = ({ kind, method }: Pick<Facts, "kind" | "method">) =>
  kind === "transfer" || (!NO_CONTA.includes(method) && (kind === "income" || method !== "credit_card"));

/** And the one it reached? What paid a fatura reached none. */
export const hasTo = ({ kind, cartao }: Pick<Facts, "kind" | "cartao">) => kind === "transfer" && !cartao;

const plain = (text: string) =>
  text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().trim().split(/\s+/).join(" ");

const only = <T>(all: T[]) => (all.length === 1 ? all[0] : undefined);

/** `is`: what the form has. `was`: the lançamento before; none while it is being added. */
export function sides(is: Facts, was: EntryDetail | undefined, typed: Partial<Sides>, offer: Choices): Sides {
  const { contas, cartoes, people } = offer;
  const principalOf = (person: number | undefined) => contas.find(({ principal_of }) => principal_of.includes(person!))?.id;
  const receiver = (name: string) => {
    const said = plain(name);
    const named = people.map((one) => ({ id: one.id, name: plain(one.name) }));
    return (
      named.find((one) => one.name === said) ?? only(named.filter((one) => one.name.split(" ")[0] === said))
    )?.id;
  };
  const filledIn = (one: Facts) =>
    hasConta(one) && !NO_CONTA.includes(one.method) && (one.method !== "unknown" || ["income", "transfer"].includes(one.kind));
  const cartao = (one: Facts) => (one.kind === "transfer" ? one.cartao : "");
  const why = (one: Facts) => [filledIn(one), one.person, cartao(one)].join();
  const whyTo = (one: Facts) => [filledIn(one), !cartao(one), one.kind === "transfer" && receiver(one.counterparty)].join();

  // What it had, on the side where that is after a change of its kind.
  const facts = was && {
    kind: was.entry.kind,
    method: was.method_code,
    person: String(was.person_id ?? ""),
    counterparty: was.entry.counterparty,
    cartao: String(was.cartao_id ?? ""),
  };
  let [had, hadTo] = [
    was && { id: was.conta_id, filled: was.conta_filled },
    was && { id: was.to_conta_id, filled: was.to_conta_filled },
  ];
  if (facts && (facts.kind === "transfer") !== (is.kind === "transfer")) {
    if (is.kind !== "transfer") [had, hadTo] = [is.kind === "expense" ? had : hadTo, undefined];
    else [had, hadTo] = facts.kind === "expense" ? [had, undefined] : [undefined, had];
  }
  const side = (mine: string | undefined, before: typeof had, same: boolean, fill: () => number | undefined) =>
    mine ?? String((before && (same || (before.id !== null && !before.filled)) ? before.id : fill()) ?? "");

  const card = cartoes.find(({ id }) => String(id) === cartao(is));
  let [conta, to] = ["", ""];
  if (hasConta(is)) {
    conta = side(typed.conta, had, !!facts && why(facts) === why(is), () =>
      cartao(is) ? card?.conta : filledIn(is) ? principalOf(Number(is.person)) : undefined,
    );
  }
  if (hasTo(is)) {
    to = side(typed.to_conta, hadTo, !!facts && whyTo(facts) === whyTo(is), () =>
      filledIn(is) ? principalOf(receiver(is.counterparty)) : undefined,
    );
  }
  // The same on both sides: what was chosen stays, and then what was ever said.
  const chosen = [typed.conta !== undefined, typed.to_conta !== undefined];
  if (conta && conta === to && !(chosen[0] && chosen[1])) {
    const saidTo = !!hadTo && !hadTo.filled && String(hadTo.id) === to;
    if (chosen[0] || (!chosen[1] && !saidTo)) to = "";
    else conta = "";
  }
  return { conta, to_conta: to };
}

/** The ones there are, and the one it has even if that was removed. */
export function contaChoices({ contas }: Choices, id: number | null, name: string | null) {
  const all = contas.map((one) => [String(one.id), one.name] as const);
  return id === null || contas.some((one) => one.id === id) ? all : [[String(id), name!] as const, ...all];
}
