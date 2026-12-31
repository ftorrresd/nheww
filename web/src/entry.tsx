// What opens from a lançamento, wherever it is listed: all there is about it, who did what to it,
// and what can be done to it. The form to correct it is a dialog of its own (edit.tsx), kept by the
// page, so that nothing that happens to the list closes it.
//
// Editing and excluding need a connection, and nothing waits to be sent as a message does: they
// rest on what the lançamento is now, which only the program knows.
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { entryDetail, exclude, now, Refused, restore, words } from "./api";
import type { Entry, EntryDetail, Happened, Parcela } from "./api-types";
import { Receipt } from "./attachments";
import { faturaPlace } from "./cartoes";
import { dayAndHour } from "./clock";
import { conferenciaPlace } from "./conferencias";
import { Icon } from "./icons";
import { inOnePiece } from "./links";
import { fullDay } from "./periods";

/** What the form to correct a lançamento is opened with. */
export type Editable = Pick<Entry, "number" | "whole"> & {
  /** What the person had typed in the form that adds one, when that had been recorded already. */
  typed?: Record<string, string>;
};

/** Why something was not done to a lançamento. */
export function whyNot(problem: unknown): string {
  if (problem instanceof Refused && problem.status === 0) {
    return "Sem conexão com o nheww. Para editar ou excluir, espere a conexão voltar.";
  }
  return words(problem);
}

/** Who had each role: the casa's side of the lançamento, and the other one. */
export function roles(kind: Entry["kind"] | null) {
  if (kind === "refund") return { person: "Quem recebeu", counterparty: "Quem devolveu" };
  return kind === "income"
    ? { person: "Quem recebeu", counterparty: "Quem pagou" }
    : { person: "Quem pagou", counterparty: "Quem recebeu" };
}

/** At the end of the button that is the line of a lançamento: it opens what is under the line. */
export const Arrow = () => (
  <span class="opens">
    <Icon of="down" size={16} />
  </span>
);

/** `entry` is as the list has it. When that changes, so does what is shown here. */
export function EntryDetails({ entry, onEdit }: { entry: Entry; onEdit: () => void }) {
  const [detail, setDetail] = useState<EntryDetail>();
  const [error, setError] = useState("");
  const { number, revision, whole } = entry;

  useEffect(() => {
    let current = true;
    entryDetail(number, whole).then(
      (found) => {
        if (!current) return;
        setDetail(found);
        setError("");
      },
      (problem: unknown) => current && setError(words(problem)),
    );
    return () => {
      current = false;
    };
  }, [number, revision, whole]);

  // Who recorded it and when is one of its rows, and the history is what came after that.
  const [first, ...later] = detail?.history ?? [];
  const recorded = first?.done === "registrado" ? first : undefined;
  const history = recorded ? later : (detail?.history ?? []);
  const rows = [
    [whole ? "Começa em" : "Data", fullDay(entry.date)],
    ...(detail?.time ? [["Hora", detail.time]] : []),
    [entry.categories.length > 1 ? "Categorias" : "Categoria", entry.category ?? "Sem categoria"],
    ["Pagamento", entry.method ?? "Não informado"],
    ...(detail?.cartao ? [[entry.kind === "transfer" ? "Pagou a fatura" : "Cartão", detail.cartao]] : []),
    ...(detail?.refund_of ? [["Compra estornada", inShort(detail.refund_of)]] : []),
    ...(detail?.refunds ?? []).map((one) => ["Estorno", inShort(one)]),
    ...(detail?.conta ? [[entry.kind === "transfer" ? "De" : "Conta", detail.conta]] : []),
    ...(detail?.to_conta ? [["Para", detail.to_conta]] : []),
    [roles(entry.kind).person, entry.person ?? "Não informado"],
    ["Lançamento", `#${number}`],
    ...(detail ? [["Descrição", detail.description]] : []),
    ...(detail?.notes ? [["Observações", detail.notes]] : []),
    ...(detail ? [[`Registrado ${recorded?.person ? by(recorded) : "em"}`, dayAndHour(detail.recorded_at)]] : []),
  ];
  return (
    <div class="details">
      <dl>
        {rows.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value && inOnePiece(value)}</dd>
          </div>
        ))}
      </dl>
      {detail?.fatura && !entry.excluded && (
        <a class="link" href={faturaPlace(detail.fatura.cartao, detail.fatura.month)}>
          Ver a fatura que vence em {fullDay(detail.fatura.due)}
        </a>
      )}
      {detail && detail.purchase.length > 1 && <Purchase parcelas={detail.purchase} open={entry} />}
      {detail && detail.unknown_parcelas.length > 0 && <Unknown which={detail.unknown_parcelas} />}
      {entry.receipt && <Receipt file={entry.receipt} />}
      {history.length > 0 && (
        <ol class="history" aria-label="Histórico">
          {history.map((one) => (
            <HistoryItem key={one.revision} one={one} />
          ))}
        </ol>
      )}
      {error && <p class="error">{error}</p>}
      <Exclusion entry={entry} until={detail?.restorable_until} together={detail?.together}>
        <button type="button" onClick={onEdit}>
          {whole ? "Editar a compra" : "Editar"}
        </button>
      </Exclusion>
    </div>
  );
}

/** Another lançamento, that this one goes with. */
const inShort = ({ counterparty, amount, date }: Entry) => `${counterparty}, R$ ${amount}, ${fullDay(date)}`;

/** Nobody told this purchase: the fatura of a later parcela brought it. */
function Unknown({ which }: { which: number[] }) {
  const last = which.at(-1)!;
  return (
    <p class="note unknown">
      {inOnePiece(
        last === 1
          ? "A parcela 1 não está registrada. Para ela entrar, mande a fatura dela."
          : `As parcelas 1 ${last === 2 ? "e" : "a"} ${last} não estão registradas. Para elas entrarem, mande as faturas delas.`,
      )}
    </p>
  );
}

/** Every parcela of a purchase, each a way to the month it counts in, where it is a line of its own. */
function Purchase({ parcelas, open }: { parcelas: Parcela[]; open: Entry }) {
  return (
    <details class="purchase">
      <summary>
        Ver as {parcelas.length} parcelas
      </summary>
      <ol>
        {parcelas.map(({ number, which, amount, date, excluded, state }) => {
          const said = excluded ? "excluída" : state === "coming" && "a vencer";
          return (
            <li key={number} class={excluded ? "gone" : ""}>
              <a
                href={`#/painel/${date.slice(0, 7)}/spending`}
                aria-current={!open.whole && open.number === number ? "true" : undefined}
              >
                <span>
                  {which}ª, {date.split("-").reverse().join("/")}
                  {said && `, ${said}`}
                </span>{" "}
                <span class="cost">R$&nbsp;{amount}</span>
              </a>
            </li>
          );
        })}
      </ol>
    </details>
  );
}

export const by = ({ person, by_nheww }: Happened) => `por ${person}${by_nheww ? ", pelo nheww" : ""}`;

export function HistoryItem({ one }: { one: Happened }) {
  const undone = one.done === "desfeito" || one.done === "mantido";
  const what = undone
    ? "Conferência desfeita"
    : one.done[0]!.toUpperCase() + one.done.slice(1) + (one.conferencia === null ? "" : " com o extrato");
  return (
    <li>
      {what}
      {one.parcela !== null && ` (parcela ${one.parcela})`}
      {one.person && ` ${by(one)}`} <time dateTime={one.at}>{dayAndHour(one.at)}</time>
      {one.done === "mantido" && <span>Este lançamento ficou como estava.</span>}
      {one.changes.map(({ what, before, after }) => (
        <span key={what}>
          {inOnePiece(
            before === null
              ? `${what}: ${after}`
              : after === null
                ? `${what}: era ${before}, agora está em branco`
                : `${what}: de ${before} para ${after}`,
          )}
        </span>
      ))}
      {one.conferencia !== null && (
        <a class="link" href={conferenciaPlace(one.conferencia)}>
          Ver a conferência
        </a>
      )}
    </li>
  );
}

interface ExclusionProps {
  entry: Entry;
  until?: string | null; // the last day it can be brought back, once that is known
  together?: number; // how many were excluded at once, and come back at once
  children?: ComponentChildren; // what else can be done to one that is not excluded
}

/** The button that excludes a lançamento, which asks once more; and, when it is excluded, the one
 * that brings it back. */
export function Exclusion({ entry, until, together = 1, children }: ExclusionProps) {
  const { number, revision, whole, excluded } = entry;
  return (
    <Excluding
      {...{ excluded, until }}
      more={together > 1 ? ` As ${together} parcelas voltam juntas.` : ""}
      ask={(busy, act, onStay) => (
        <Asking
          {...{ entry, busy, onStay }}
          onExclude={(all) => act(() => exclude(number, { revision, whole: all }))}
        />
      )}
      onRestore={() => restore(number, whole)}
      isGone={(problem) => !!now(problem)?.entry.excluded}
    >
      {children}
    </Excluding>
  );
}

interface ExcludingProps {
  excluded: boolean;
  until?: string | null; // the last day it can be brought back, once that is known
  more?: string; // what else is said of bringing it back
  /** The question, with its answers. */
  ask: (busy: boolean, act: (what: () => Promise<unknown>) => void, onStay: () => void) => ComponentChildren;
  onRestore: () => Promise<unknown>;
  isGone: (problem: unknown) => boolean; // somebody else excluded it meanwhile
  children?: ComponentChildren; // what else can be done to what is not excluded
}

/** The same for whatever a person excludes, and can bring back for a while. */
export function Excluding({ excluded, until, more = "", ask, onRestore, isGone, children }: ExcludingProps) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const start = useRef<HTMLButtonElement>(null);
  const undo = useRef<HTMLButtonElement>(null);
  const moveTo = useRef<"start" | "undo" | null>(null);

  // The button that was pressed is gone: the focus goes to the one in its place, once it is there.
  useEffect(() => {
    const next = moveTo.current === "undo" ? undo.current : start.current;
    if (!moveTo.current || !next) return;
    next.focus();
    moveTo.current = null;
  });

  async function act(what: () => Promise<unknown>, then: "start" | "undo") {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await what();
      moveTo.current = then;
    } catch (problem) {
      // When somebody changed it meanwhile the list shows how it is now, and they decide again.
      if (!(problem instanceof Refused)) throw problem;
      moveTo.current = "start";
      setError(isGone(problem) ? "" : whyNot(problem));
    } finally {
      setAsking(false);
      setBusy(false);
    }
  }

  function stay() {
    moveTo.current = "start";
    setAsking(false);
  }

  if (asking && !excluded) return <>{ask(busy, (what) => void act(what, "undo"), stay)}</>;
  return (
    <div class="actions">
      {excluded ? (
        <>
          <p class="note">
            {until
              ? `Excluído. Dá para restaurar até ${fullDay(until)}.`
              : "Excluído. Dá para restaurar em até 30 dias."}
            {more}
          </p>
          <button type="button" ref={undo} aria-disabled={busy} onClick={() => act(onRestore, "start")}>
            Restaurar
          </button>
        </>
      ) : (
        <>
          {children}
          <button
            type="button"
            class="danger"
            ref={start}
            onClick={() => {
              setError("");
              setAsking(true);
            }}
          >
            Excluir
          </button>
        </>
      )}
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

interface AskingProps {
  entry: Entry;
  until?: string; // it can be brought back
  busy: boolean;
  onExclude: (whole: boolean) => void;
  onStay: () => void;
}

export function Asking({ entry, until = "em até 30 dias", busy, onExclude, onStay }: AskingProps) {
  const stay = useRef<HTMLButtonElement>(null);
  useEffect(() => stay.current?.focus(), []);
  const { whole, parcelas } = entry;
  const choose = !whole && parcelas > 1;
  const title = whole
    ? "Excluir a compra toda?"
    : choose
      ? "Excluir só esta parcela ou a compra toda?"
      : "Excluir este lançamento?";
  const which = `${entry.counterparty}, R$\u00a0${entry.amount}`;
  const all = `As ${parcelas} parcelas saem das contas, até as dos meses que já passaram.`;
  return (
    <div
      class="leaving"
      role="alertdialog"
      aria-label={title}
      aria-describedby="excluding"
      onKeyDown={(event) => event.key === "Escape" && onStay()}
    >
      <strong>{title}</strong>
      <p id="excluding">
        <b>{which}</b>.{" "}
        {whole ? all : choose ? `Se for a compra toda, ${all[0]!.toLowerCase()}${all.slice(1)}` : "Ele sai de todas as contas."}{" "}
        Dá para restaurar {until}.
      </p>
      <div>
        <button type="button" class="main" ref={stay} onClick={onStay}>
          Cancelar
        </button>
        <button type="button" class="danger" aria-disabled={busy} onClick={() => onExclude(whole)}>
          {choose ? "Excluir esta parcela" : "Excluir"}
        </button>
        {choose && (
          <button type="button" class="danger" aria-disabled={busy} onClick={() => onExclude(true)}>
            Excluir a compra toda
          </button>
        )}
      </div>
    </div>
  );
}
