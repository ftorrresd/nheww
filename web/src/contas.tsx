// "Contas e cartões": the accounts the casa has at banks, each with the cartões it pays under it, and the form of a
// conta. A cartão itself, its faturas and its form are in cartoes.tsx.
//
// The page is of the Painel, which this device keeps, and so has only the last digits of a number. The whole one and
// the agência come with the form, and are not kept.
import type { ComponentChildren } from "preact";
import { useId, useRef, useState } from "preact/hooks";
import { addConta, changeConta, contaNow, removeConta, unfit, why } from "./api";
import type { Contas, ContaShown, ContaTerms, Painel } from "./api-types";
import { CartaoIn, Loose, type WhichCartao } from "./cartoes";
import { Chips, changedMeanwhile, Field } from "./field";
import { Frame, Gone, Loading, useAsBegun, useTyped, whyOf } from "./form";
import type { Panel } from "./painel";

const names = new Intl.ListFormat("pt-BR");

// --- the page ---------------------------------------------------------------------------------------------------

interface PageProps {
  panel: Panel;
  seen: Painel;
  onConta: (which: number | "new") => void;
  onCartao: (which: WhichCartao) => void;
}

export function ContasPage({ panel, seen, onConta, onCartao }: PageProps) {
  const { contas, cartoes, loose, today } = seen;
  const id = useId();
  if (!contas || !cartoes) return null;
  const edit = (which: number | "new") => {
    panel.tellOfConta("");
    onConta(which);
  };
  return (
    <section class="contas" aria-labelledby={id}>
      <div class="head">
        <h1 id={id} tabIndex={-1}>
          Contas e cartões
        </h1>
        <button type="button" class="link" onClick={() => edit("new")}>
          Nova conta
        </button>
      </div>
      <p class="done" role="status">
        {panel.contaSaid}
      </p>
      {contas.length === 0 && (
        <p class="note">
          Comece por uma conta do banco, em Nova conta. Depois, cadastre os cartões de crédito que ela paga: o nheww
          mostra quanto já tem em cada fatura e avisa um dia antes de vencer.
        </p>
      )}
      {contas.map((one) => (
        <div key={one.id} class="conta" role="group" aria-label={one.name}>
          <div class="head">
            <h2>{one.name}</h2>
            <button type="button" class="link" aria-label={`Editar a conta ${one.name}`} onClick={() => edit(one.id)}>
              Editar
            </button>
          </div>
          <p class="note">{about(one)}</p>
          <p class="note">{whose(one)}</p>
          {one.cartoes.map((number) => {
            const cartao = cartoes.find(({ id }) => id === number);
            return cartao && <CartaoIn key={number} {...{ panel, today }} one={cartao} digits onEdit={onCartao} />;
          })}
          <button
            type="button"
            class="link new"
            aria-label={`Novo cartão da conta ${one.name}`}
            onClick={() => {
              panel.tellOfConta("");
              onCartao({ conta: one.id });
            }}
          >
            Novo cartão
          </button>
        </div>
      ))}
      <Loose count={loose} some={cartoes.length > 0} />
    </section>
  );
}

const KINDS = [
  ["checking", "Corrente"],
  ["savings", "Poupança"],
  ["investment", "Investimento"],
] as const satisfies readonly (readonly [ContaShown["kind"], string])[];
const CALLED: Record<ContaShown["kind"], string> = {
  checking: "Conta corrente",
  savings: "Poupança",
  investment: "Conta de investimento",
};

/** "Banco Lua, final 2615" */
const about = ({ bank, ends }: ContaShown) => (ends ? `${bank}, final ${ends}` : bank);

/** "Poupança de Ana e Bruno, em nome de CAIO SOUZA" */
const whose = ({ kind, owners, holders }: ContaShown) =>
  `${CALLED[kind]} de ${names.format(owners)}${holders.length ? `, em nome de ${names.format(holders)}` : ""}`;

// --- the form ----------------------------------------------------------------------------------------------------

interface DialogProps {
  me: number;
  panel: Panel;
  which: number | "new";
  onClose: (gone: boolean) => void; // `gone`: with its conta, what it was opened from goes too
}

export function ContaDialog({ me, panel, which, onClose }: DialogProps) {
  const [removing, setRemoving] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const removed = useRef(false);
  const { begun, seen } = useAsBegun(panel.contas);

  const find = (list: Contas) => list.contas.find((one) => one.id === which);
  const close = () => dialog.current!.close(); // the focus goes back to where it was
  const finish = (now: Contas, said: string) => {
    removed.current = which !== "new" && !find(now);
    panel.tellOfConta(said);
    close();
    panel.contas.take(now);
  };
  const now = seen && find(seen);
  const gone = !!begun && which !== "new" && !now;
  if (gone) removed.current = true;
  let title = which === "new" ? "Nova conta" : "Editar conta";
  if (removing && now) title = `Remover a conta ${now.name}?`;
  return (
    <Frame {...{ dialog, title }} step={removing} onClose={() => onClose(removed.current)}>
      {!begun || !seen ? (
        <Loading error={whyOf(panel.contas.problem)} onRetry={panel.contas.retry} onClose={close} />
      ) : gone ? (
        <Gone said="Esta conta não está mais na lista." onClose={close} />
      ) : (
        <>
          {/* It stays, with what was typed, while the person is asked about removing. */}
          <div hidden={removing}>
            <ContaForm
              me={me}
              list={seen}
              base={now || undefined}
              begun={find(begun)}
              onLearn={(latest) =>
                panel.contas.take({
                  ...seen,
                  contas: seen.contas.map((one) => (one.id === latest.id && one.revision < latest.revision ? latest : one)),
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
            </ContaForm>
          </div>
          {removing && now && <Removing one={now} onDone={finish} onBack={() => setRemoving(false)} />}
        </>
      )}
    </Frame>
  );
}

type Name = "name" | "bank" | "kind" | "owners" | "agency" | "number" | "holders";
type Values = Record<Name, string>;
const LABELS: Values = {
  name: "Nome",
  bank: "Banco",
  kind: "Tipo",
  owners: "De quem é",
  agency: "Agência (opcional)",
  number: "Número (opcional)",
  holders: "Titulares (opcional)",
};
/** All that the form is about, as text: the owners by number, and a holder on each line. */
const values = (one: ContaTerms): Values => ({
  ...{ name: one.name, bank: one.bank, kind: one.kind, agency: one.agency, number: one.number },
  owners: [...one.owners].sort((a, b) => a - b).join(" "),
  holders: one.holders.join("\n"),
});
const numbers = (text: string) => text.split(" ").filter(Boolean).map(Number);
const lines = (text: string) => text.split("\n").flatMap((line) => line.trim() || []);

interface FormProps {
  me: number;
  list: Contas;
  base?: ContaTerms; // as it is now; undefined: a new one
  begun?: ContaTerms; // as it was when the form opened
  onLearn: (one: ContaTerms) => void;
  onDone: (now: Contas, said: string) => void;
  onCancel: () => void;
  children: ComponentChildren;
}

function ContaForm({ me, list, base, begun, onLearn, onDone, onCancel, children }: FormProps) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const none: Values = { name: "", bank: "", kind: "checking", owners: String(me), agency: "", number: "", holders: "" };
  const [is, was] = [base ? values(base) : none, begun ? values(begun) : none];
  const { value, changed, wrong, setWrong, busy, setBusy, form, type, errorOf, settled, theirs } = useTyped("conta", is, was);
  const owners = numbers(value.owners);

  async function save(event: Event) {
    event.preventDefault();
    if (busy || !settled()) return;
    if (base && !changed.length) return onCancel();
    if (!value.name.trim()) return setWrong({ field: "name", error: "Dê um nome para a conta." });
    if (!value.bank.trim()) return setWrong({ field: "bank", error: "Escreva o nome do banco." });
    if (!owners.length) return setWrong({ field: "owners", error: "Escolha de quem é a conta." });
    const { name, bank, agency, number } = value;
    const all = { name, bank, agency, number, kind: value.kind as ContaTerms["kind"], owners, holders: lines(value.holders) };
    setBusy(true);
    setWrong(undefined);
    try {
      if (base) {
        const sent = Object.fromEntries(changed.map((name) => [name, all[name]]));
        onDone(await changeConta(base.id, { revision: base.revision, ...sent }), "Conta salva.");
      } else onDone(await addConta(all), "Conta cadastrada.");
    } catch (problem) {
      const latest = contaNow(problem);
      setBusy(false);
      if (latest) return onLearn(latest);
      setWrong({ field: unfit(problem), error: why(problem) });
    }
  }

  const toggle = (person: number) => {
    const rest = owners.filter((one) => one !== person);
    const now = rest.length < owners.length ? rest : [...owners, person];
    type("owners")(now.sort((a, b) => a - b).join(" "));
  };
  const nameOf = (person: number) => list.people.find(({ id }) => id === person)?.name ?? "";
  const kindOf = (kind: string) => KINDS.find(([one]) => one === kind)![1];
  const text = (name: "name" | "bank" | "agency" | "number", more: { maxLength: number; hint?: string; list?: string; optional?: boolean }) => (
    <div class="field">
      <Field
        label={LABELS[name]}
        value={value[name]}
        onValue={type(name)}
        input={name === "name" ? input : { current: null }}
        error={errorOf(name)}
        autocomplete="off"
        {...more}
      />
      {theirs(name, LABELS[name], is[name] || "nada")}
    </div>
  );
  // While it is being saved, what the live feed tells of is most likely that.
  const meanwhile = !busy && base && begun && base.revision !== begun.revision;
  return (
    <form ref={form} method="post" noValidate onSubmit={save}>
      {meanwhile && (
        <p class="meanwhile" role="alert">
          {changedMeanwhile(base.changed_by, "esta conta")}
        </p>
      )}
      {text("name", { hint: "Como vocês chamam a conta na conversa.", maxLength: 40 })}
      {text("bank", { maxLength: 80, list: `${id}-banks` })}
      <datalist id={`${id}-banks`}>
        {list.banks.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
      <div class="field" role="group" aria-labelledby={`${id}-kind`}>
        <span class="label" id={`${id}-kind`}>
          {LABELS.kind}
        </span>
        <Chips name="kind" value={value.kind} options={KINDS} onChoose={type("kind")} />
        {theirs("kind", LABELS.kind, kindOf(is.kind))}
      </div>
      <fieldset class="scope" aria-describedby={errorOf("owners") ? `${id}-owners` : undefined}>
        <legend>{LABELS.owners}</legend>
        {errorOf("owners") && (
          <p id={`${id}-owners`} class="error" role="alert">
            {errorOf("owners")}
          </p>
        )}
        {theirs("owners", LABELS.owners, names.format(numbers(is.owners).map(nameOf)))}
        {list.people.map((one, n) => (
          <label key={one.id}>
            <input
              type="checkbox"
              checked={owners.includes(one.id)}
              aria-invalid={(errorOf("owners") && n === 0) || undefined}
              onChange={() => toggle(one.id)}
            />
            {one.name}
          </label>
        ))}
      </fieldset>
      <div class="when-it-was">
        {text("agency", { maxLength: 10, optional: true })}
        {text("number", { maxLength: 25, optional: true })}
      </div>
      <div class="field">
        <label for={`${id}-holders`}>{LABELS.holders}</label>
        <textarea
          id={`${id}-holders`}
          rows={2}
          maxLength={400}
          value={value.holders}
          aria-describedby={`${id}-holders-note`}
          onInput={(event) => type("holders")(event.currentTarget.value)}
        />
        <p id={`${id}-holders-note`} class="note">
          Como o banco escreve, um nome em cada linha. Se a conta é de uma criança, escreva o nome dela.
        </p>
        {theirs("holders", LABELS.holders, names.format(lines(is.holders)) || "nenhum nome")}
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

interface RemovingProps {
  one: ContaTerms;
  onDone: (now: Contas, said: string) => void;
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
      onDone(await removeConta(one.id, { revision: seen }), `Você removeu a conta ${one.name}.`);
    } catch (problem) {
      setError(why(problem));
      setBusy(false);
    }
  }
  return (
    <div class="leave">
      <p>{one.stays ?? "Ela sai da lista. Nenhum lançamento muda."}</p>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <div class="buttons">
        <button type="button" onClick={onBack}>
          Voltar
        </button>
        {!one.stays && (
          <button type="button" class="danger" aria-disabled={busy} onClick={remove}>
            Remover
          </button>
        )}
      </div>
    </div>
  );
}
