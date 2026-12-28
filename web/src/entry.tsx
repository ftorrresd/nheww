// What opens from a lançamento, wherever it is listed: all there is about it, who did what to it,
// and what can be done to it. The form to correct it is a dialog of its own (edit.tsx), kept by the
// page, so that nothing that happens to the list closes it.
//
// Editing and excluding need a connection, and nothing waits to be sent as a message does: they
// rest on what the lançamento is now, which only the program knows.
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { entryDetail, exclude, now, Refused, restore, words } from "./api";
import type { Entry, EntryDetail, Happened } from "./api-types";
import { Receipt } from "./attachments";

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
export function roles(kind: Entry["kind"]) {
  return kind === "income"
    ? { person: "Quem recebeu", counterparty: "Quem pagou" }
    : { person: "Quem pagou", counterparty: "Quem recebeu" };
}

/** `entry` is as the list has it. When that changes, so does what is shown here. */
export function EntryDetails({ entry, onEdit }: { entry: Entry; onEdit: () => void }) {
  const [detail, setDetail] = useState<EntryDetail>();
  const [error, setError] = useState("");
  const { number, revision } = entry;

  useEffect(() => {
    let current = true;
    entryDetail(number).then(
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
  }, [number, revision]);

  const rows = [
    ["Data", dayInWords(entry.date)],
    ["Categoria", entry.category ?? "Sem categoria"],
    ["Pagamento", entry.method ?? "Não informado"],
    [roles(entry.kind).person, entry.person ?? "Não informado"],
    ["Lançamento", `#${number}`],
    ...(detail ? [["Descrição", detail.description]] : []),
    ...(detail?.notes ? [["Observações", detail.notes]] : []),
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
      {entry.receipt && <Receipt file={entry.receipt} />}
      {detail && (
        <ol class="history" aria-label="Histórico">
          {detail.history.map((one) => (
            <HistoryItem key={one.revision} one={one} />
          ))}
        </ol>
      )}
      {error && <p class="error">{error}</p>}
      <Exclusion entry={entry} until={detail?.restorable_until}>
        <button type="button" onClick={onEdit}>
          Editar
        </button>
      </Exclusion>
    </div>
  );
}

function HistoryItem({ one }: { one: Happened }) {
  const what = one.done[0]!.toUpperCase() + one.done.slice(1);
  const who = one.person && ` por ${one.person}${one.by_nheww ? ", pelo nheww" : ""}`;
  return (
    <li>
      {what}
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
  children?: ComponentChildren; // what else can be done to one that is not excluded
}

/** The button that excludes a lançamento, which asks once more; and, when it is excluded, the one
 * that brings it back. */
export function Exclusion({ entry, until, children }: ExclusionProps) {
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
        onExclude={() => act(() => exclude(number, { revision }), "undo")}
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
          </p>
          <button
            type="button"
            ref={undo}
            aria-disabled={busy}
            onClick={() => act(() => restore(entry.number), "start")}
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

function Asking(props: { busy: boolean; onExclude: () => void; onStay: () => void }) {
  const stay = useRef<HTMLButtonElement>(null);
  useEffect(() => stay.current?.focus(), []);
  return (
    <div
      class="leaving"
      role="alertdialog"
      aria-label="Excluir este lançamento?"
      aria-describedby="excluding"
      onKeyDown={(event) => event.key === "Escape" && props.onStay()}
    >
      <strong>Excluir este lançamento?</strong>
      <p id="excluding">Ele sai de todas as contas. Dá para desfazer por 30 dias.</p>
      <div>
        <button type="button" class="main" ref={stay} onClick={props.onStay}>
          Manter
        </button>
        <button type="button" class="danger" aria-disabled={props.busy} onClick={props.onExclude}>
          Excluir
        </button>
      </div>
    </div>
  );
}
