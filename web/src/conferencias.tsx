// A conferência: the extratos of the casa, compared with what is registered. Its item in the conversa, which counts
// as nheww goes on, and its page, with the movimentos that are right already and the ones still to be settled.
// The program compares (conferencias.py); here is only what it says, and the two things a person does with it.
import { useEffect, useId, useRef, useState } from "preact/hooks";
import { Amount } from "./amount";
import { beginConferencia, conferenciaDetail, endConferencia } from "./api";
import type { Behind, ConferenciaBehind, ConferenciaShown, ExtratoShown, MovimentoShown } from "./api-types";
import { type Editable, whyNot } from "./entry";
import { inOnePiece } from "./links";
import { Line } from "./messages";
import { What } from "./meta";
import { type Panel, positive } from "./painel";
import { Problem } from "./painel-page";
import { dayName, periodName } from "./periods";

const NAME = "Conferência de extratos";

// --- the address of one --------------------------------------------------------------------------------------

/** What the address says in place of a period: a conferência is of no month of the Painel. */
const CONFERENCIA = "conferencia";
export const conferenciaPlace = (id: number) => `#/painel/${CONFERENCIA}/${id}`;
/** Of an address, or of what the list is asked for. */
export const inConferencia = (place: string) => place.replace("#/painel/", "").startsWith(`${CONFERENCIA}/`);

/** What is in a conferência, as a list of the Painel. */
export type ConferenciaList = Behind & { conferencia: ConferenciaBehind };

export async function conferenciaAt(id: string): Promise<ConferenciaList> {
  const found = await conferenciaDetail(id);
  const { ledger, today, movimentos } = found;
  const entries = movimentos.flatMap(({ entry }) => (entry ? [entry] : []));
  return {
    ...{ ledger, today, entries, count: entries.length, name: NAME, conferencia: found, amount: null, of: CONFERENCIA },
    ...{ period: null, totals: null, pending: [], previstos: [], savings: [] },
  };
}

// --- in words -------------------------------------------------------------------------------------------------

const movimentosOf = (count: number) => `${count.toLocaleString("pt-BR")} ${count === 1 ? "movimentação" : "movimentações"}`;

function Of({ extrato: { conta, first, last, count }, today }: { extrato: ExtratoShown; today: string }) {
  const days = periodName({ kind: "dates", first, last }, today);
  return (
    <>
      <b>{conta}</b>, {inOnePiece(days)}, {inOnePiece(movimentosOf(count))}
    </>
  );
}

const isWrong = ({ off }: ExtratoShown) => off !== null && off !== "0,00";

/** What came of adding the movimentos up. */
function Sum({ extrato }: { extrato: ExtratoShown }) {
  const { off, unread } = extrato;
  const lost =
    unread > 0 && ` Não deu para ler ${unread === 1 ? "1 linha" : `${unread.toLocaleString("pt-BR")} linhas`} do arquivo.`;
  if (off === null) {
    return <>Não deu para conferir a soma, porque falta no arquivo o saldo do começo ou o do fim.{lost}</>;
  }
  if (!isWrong(extrato)) return <>A soma bate com o saldo do extrato.{lost}</>;
  return (
    <>
      <b>A soma não bate com o saldo do extrato.</b> A diferença é de {inOnePiece(`R$ ${positive(off)}`)}.{lost} Pode faltar
      alguma movimentação no arquivo.
    </>
  );
}

/** How far it is. */
function said({ step, count, right, ended_by }: ConferenciaShown): string {
  const left = count - right;
  const were = right === 1 ? "1 já estava certo" : `${right.toLocaleString("pt-BR")} já estavam certos`;
  const missing = left === 1 ? "falta resolver 1" : `falta resolver ${left.toLocaleString("pt-BR")}`;
  if (step === "collecting") return "";
  if (step === "comparing") return `Conferindo… ${right.toLocaleString("pt-BR")} de ${count.toLocaleString("pt-BR")} já estão certos.`;
  if (!left) return count === 1 ? "Tudo certo: a movimentação já estava registrada." : "Tudo certo: todas as movimentações já estavam registradas.";
  const how = right ? `${were}, ${missing}` : `${missing[0]!.toUpperCase()}${missing.slice(1)}`;
  if (step === "asking") return `${how}.`;
  const rest = left === 1 ? "1 ficou sem resolver" : `${left.toLocaleString("pt-BR")} ficaram sem resolver`;
  return `Encerrada${ended_by ? ` por ${ended_by}` : ""}. ${right ? `${were[0]!.toUpperCase()}${were.slice(1)}, ` : ""}${rest}.`;
}

// --- what is done with one --------------------------------------------------------------------------------------

function useActing() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function act(what: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await what();
    } catch (problem) {
      setError(whyNot(problem));
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, act };
}

/** The word that nheww waits for. With a sum that is wrong it says that one goes on in spite of it. */
function Begin({ one, busy, act }: { one: ConferenciaShown } & Pick<ReturnType<typeof useActing>, "busy" | "act">) {
  if (one.step !== "collecting") return null;
  return (
    <button type="button" class="main" aria-disabled={busy} onClick={() => act(() => beginConferencia(one.id))}>
      {one.extratos.some(isWrong) ? "Conferir mesmo assim" : "Pode conferir"}
    </button>
  );
}

// --- in the conversa ---------------------------------------------------------------------------------------------

export function ConferenciaItem({ one, today }: { one: ConferenciaShown; today: string }) {
  const { busy, error, act } = useActing();
  const how = said(one);
  return (
    <div class="conferencia">
      <b class="name">{NAME}</b>
      {one.extratos.map((extrato) => (
        <p key={extrato.conta}>
          <Of {...{ extrato, today }} />
        </p>
      ))}
      {one.step === "collecting" &&
        one.extratos.filter(isWrong).map((extrato) => (
          <p key={extrato.conta}>
            <Sum extrato={extrato} />
          </p>
        ))}
      {how && <p>{inOnePiece(how)}</p>}
      <div class="answers">
        <Begin {...{ one, busy, act }} />
        <a class="link" href={conferenciaPlace(one.id)}>
          {one.step === "collecting" ? "Ver as movimentações" : "Ver a conferência"}
        </a>
        {error && (
          <p class="error" role="alert">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}

// --- its page ------------------------------------------------------------------------------------------------------

export function ConferenciaPage({ panel, onEdit }: { panel: Panel; onEdit: (what: Editable) => void }) {
  const { list } = panel;
  const seen = panel.listed;
  if (!seen || !("conferencia" in seen)) {
    return (
      <>
        <h1 tabIndex={-1}>{NAME}</h1>
        {list.problem ? <Problem of={list} /> : <p class="note">Carregando…</p>}
      </>
    );
  }
  const { today } = seen;
  const { conferencia: one, movimentos } = seen.conferencia;
  const right = movimentos.filter(({ entry }) => entry);
  const left = movimentos.filter(({ entry }) => !entry);
  const lines = { panel, today, onEdit };
  return (
    <div class="conferencia">
      <h1 tabIndex={-1}>{NAME}</h1>
      {one.extratos.map((extrato) => (
        <div key={extrato.conta} class="of">
          <p>
            <Of {...{ extrato, today }} />
          </p>
          <p class="note">
            <Sum extrato={extrato} />
          </p>
        </div>
      ))}
      <p class="how" role="status">
        {inOnePiece(said(one))}
      </p>
      <Doing one={one} />
      {panel.chat.connected && <Problem of={list} />}
      {one.step === "collecting" ? (
        <Movimentos {...lines} title="No extrato" those={movimentos} />
      ) : (
        <>
          <Movimentos
            {...lines}
            title={one.step === "comparing" ? "Ainda conferindo" : one.step === "asking" ? "Falta resolver" : "Ficou sem resolver"}
            note={
              one.step === "asking"
                ? "Para estes não há um lançamento igual, ou há mais de um parecido. Se faltou registrar algum, conte na conversa."
                : undefined
            }
            those={left}
          />
          <Movimentos {...lines} title="Já estavam certos" those={right} />
        </>
      )}
    </div>
  );
}

/** What can be done with it now. Ending it with something left is asked once more: it does not open again. */
function Doing({ one }: { one: ConferenciaShown }) {
  const { busy, error, act } = useActing();
  const [asking, setAsking] = useState(false);
  const id = useId();
  const stay = useRef<HTMLButtonElement>(null);
  const start = useRef<HTMLButtonElement>(null);
  const was = useRef(false);
  useEffect(() => {
    if (asking) stay.current?.focus();
    else if (was.current) start.current?.focus();
    was.current = asking;
  }, [asking]);
  if (one.step === "finished") return null;
  const problem = error && (
    <p class="error" role="alert">
      {error}
    </p>
  );
  if (!asking) {
    return (
      <div class="buttons">
        <Begin {...{ one, busy, act }} />
        <button type="button" class="quiet" ref={start} onClick={() => setAsking(true)}>
          Encerrar
        </button>
        {problem}
      </div>
    );
  }
  const title = "Encerrar a conferência?";
  return (
    <div
      class="leaving"
      role="alertdialog"
      aria-label={title}
      aria-describedby={id}
      onKeyDown={(event) => event.key === "Escape" && setAsking(false)}
    >
      <strong>{title}</strong>
      <p id={id}>
        O que já foi conferido continua certo. O resto fica sem resolver, e não dá para reabrir a conferência.
      </p>
      {problem}
      <div>
        <button type="button" class="main" ref={stay} onClick={() => setAsking(false)}>
          Cancelar
        </button>
        <button type="button" class="danger" aria-disabled={busy} onClick={() => act(() => endConferencia(one.id))}>
          Encerrar
        </button>
      </div>
    </div>
  );
}

interface MovimentosProps {
  panel: Panel;
  today: string;
  title: string;
  note?: string;
  those: MovimentoShown[];
  onEdit: (what: Editable) => void;
}

/** By the day of the bank. One that is a lançamento is the line of that, which opens. */
function Movimentos({ panel, today, title, note, those, onEdit }: MovimentosProps) {
  if (!those.length) return null;
  return (
    <section>
      <h2>
        {title} <span class="note">{those.length.toLocaleString("pt-BR")}</span>
      </h2>
      {note && <p class="note">{note}</p>}
      <ul class="entries" aria-label={title}>
        {those.flatMap(({ number, date, entry, text, way, amount }, n) => [
          date !== those[n - 1]?.date && (
            <li key={date} class="day">
              <span>{dayName(date, today)}</span>
            </li>
          ),
          entry ? (
            <Line
              key={number}
              entry={entry}
              onEdit={onEdit}
              onOpen={(opened) => panel.hold(opened)}
              under={
                <>
                  No extrato: {text}
                  {entry.date !== date && `. O lançamento é de ${dayName(entry.date, today)}`}
                </>
              }
            />
          ) : (
            <li key={number} class="message entry">
              <div class="line">
                <div class="row">
                  <What name={text || "Sem descrição"} rest={[]} />
                  <Amount of={amount} way={way} says={way === "in" ? "entrou" : "saiu"} />
                </div>
              </div>
            </li>
          ),
        ])}
      </ul>
    </section>
  );
}
