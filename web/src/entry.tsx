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

/** What the form to correct a lançamento is opened with. */
export type Editable = Pick<Entry, "number" | "whole"> & {
  /** What the person had typed in the form that adds one, when that had been recorded already. */
  typed?: Record<string, string>;
};

const day = new Intl.DateTimeFormat("pt-BR", { dateStyle: "long" });
const moment = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });

/** A day as the program writes it ("2026-12-31"), for people. */
export const dayInWords = (date: string) => day.format(new Date(`${date}T12:00`));

/** Why something was not done to a lançamento. */
export function whyNot(problem: unknown): string {
  if (problem instanceof Refused && problem.status === 0) {
    return "Sem conexão com o nheww. Para editar ou excluir, tente de novo quando ela voltar.";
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
export function Arrow() {
  return (
    <span class="end" aria-hidden="true">
      <svg class="opens" viewBox="0 0 20 20" width="16" height="16">
        <path d="M4 7l6 6 6-6" />
      </svg>
    </span>
  );
}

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

  const rows = [
    [whole ? "Começa em" : "Data", dayInWords(entry.date)],
    ["Categoria", entry.category ?? "Sem categoria"],
    ["Pagamento", entry.method ?? "Não informado"],
    [roles(entry.kind).person, entry.person ?? "Não informado"],
    ["Lançamento", `#${number}`],
    ...(detail ? [["Descrição", detail.description]] : []),
    ...(detail?.notes ? [["Observações", detail.notes]] : []),
    ...(detail ? [["Registrado em", moment.format(new Date(detail.recorded_at))]] : []),
  ];
  return (
    <div class="details">
      <dl>
        {rows.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {detail && detail.purchase.length > 1 && <Purchase parcelas={detail.purchase} open={entry} />}
      {entry.receipt && <Receipt file={entry.receipt} />}
      {detail && (
        <ol class="history" aria-label="Histórico">
          {detail.history.map((one) => (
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
                <span class="cost">R$ {amount}</span>
              </a>
            </li>
          );
        })}
      </ol>
    </details>
  );
}

function HistoryItem({ one }: { one: Happened }) {
  const what = one.done[0]!.toUpperCase() + one.done.slice(1);
  const who = one.person && ` por ${one.person}${one.by_nheww ? ", pelo nheww" : ""}`;
  return (
    <li>
      {what}
      {one.parcela !== null && ` (parcela ${one.parcela})`}
      {who} <time dateTime={one.at}>{moment.format(new Date(one.at))}</time>
      {one.changes.map(({ what, before, after }) => (
        <span key={what}>
          {what}: {before === null ? after : `de ${before} para ${after ?? "nada"}`}
        </span>
      ))}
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

  async function act(what: () => Promise<EntryDetail>, then: "start" | "undo") {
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
      setError(now(problem)?.entry.excluded ? "" : whyNot(problem));
    } finally {
      setAsking(false);
      setBusy(false);
    }
  }

  function stay() {
    moveTo.current = "start";
    setAsking(false);
  }

  if (asking && !entry.excluded) {
    const { number, revision } = entry;
    return (
      <Asking
        busy={busy}
        entry={entry}
        onExclude={(whole) => act(() => exclude(number, { revision, whole }), "undo")}
        onStay={stay}
      />
    );
  }
  return (
    <div class="actions">
      {entry.excluded ? (
        <>
          <p class="note">
            {until
              ? `Excluído. Dá para desfazer até ${dayInWords(until)}.`
              : "Excluído. Dá para desfazer por 30 dias."}
            {together > 1 && ` As ${together} parcelas voltam juntas.`}
          </p>
          <button
            type="button"
            ref={undo}
            aria-disabled={busy}
            onClick={() => act(() => restore(entry.number, entry.whole), "start")}
          >
            Desfazer a exclusão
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
  busy: boolean;
  onExclude: (whole: boolean) => void;
  onStay: () => void;
}

function Asking({ entry, busy, onExclude, onStay }: AskingProps) {
  const stay = useRef<HTMLButtonElement>(null);
  useEffect(() => stay.current?.focus(), []);
  const { whole, parcelas } = entry;
  const choose = !whole && parcelas > 1;
  const title = whole
    ? "Excluir a compra toda?"
    : choose
      ? "Excluir só esta parcela ou a compra toda?"
      : "Excluir este lançamento?";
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
        {whole ? all : choose ? `Se for a compra toda, ${all[0]!.toLowerCase()}${all.slice(1)}` : "Ele sai de todas as contas."}{" "}
        Dá para desfazer por 30 dias.
      </p>
      <div>
        <button type="button" class="main" ref={stay} onClick={onStay}>
          Manter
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
