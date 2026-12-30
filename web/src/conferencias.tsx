// A conferência: the extratos of the casa, compared with what is registered. Its item in the conversa, which counts
// as nheww goes on, and its page, with what each movimento came to: what waits for people first, what was corrected, what was added, and what was right.
// nheww compares (reconciling.py); here is only what it says, and what a person does with it.
import { useEffect, useId, useRef, useState } from "preact/hooks";
import { Amount } from "./amount";
import { beginConferencia, conferenciaDetail, discardConferencia, discardDoubt, endConferencia, sayConta, sayIsExtrato } from "./api";
import type { Behind, ConferenciaBehind, ConferenciaShown, Doubt, Entry, ExtratoRead, ExtratoShown, MovimentoShown, Was } from "./api-types";
import type { Completing } from "./edit";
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
  const { off, unread, closing, comes_to } = extrato;
  const lost =
    unread > 0 && ` Não deu para ler ${unread === 1 ? "1 linha" : `${unread.toLocaleString("pt-BR")} linhas`} do arquivo.`;
  if (off === null) {
    return <>Não deu para conferir a soma, porque falta no arquivo o saldo do começo ou o do fim.{lost}</>;
  }
  if (!isWrong(extrato)) return <>A soma bate com o saldo do extrato.{lost}</>;
  return (
    <>
      <b>A soma não bate com o saldo do extrato.</b> No fim, o banco diz {money(closing)}, e as movimentações que eu li dão{" "}
      {money(comes_to)}. A diferença é de {money(positive(off))}.{lost} Pode faltar alguma movimentação.
    </>
  );
}

const money = (amount: string | null) => inOnePiece(`R$ ${amount}`);

/** What of the file nobody read, and so may be missing. */
function Missed({ extrato: { missed } }: { extrato: ExtratoShown }) {
  return (
    <>
      {missed.map(({ says, lines }) => (
        <div key={says} class="missed">
          <p>{says}</p>
          {lines.length > 0 && (
            <ul>
              {lines.map((line, n) => (
                <li key={n}>{line}</li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </>
  );
}

/** How far nheww is with a file. */
function progress({ file, lines, done, again, read }: ExtratoRead): string {
  if (read) return "";
  if (!lines) return `Abrindo ${file}…`;
  if (done === lines) return "Já li tudo. Falta só separar o que é para deixar de fora.";
  const far = `${done.toLocaleString("pt-BR")} de ${lines.toLocaleString("pt-BR")} linhas`;
  return again ? `A soma não bateu, e estou lendo de novo com mais atenção: ${far}.` : `Lendo ${file}… ${far}.`;
}

/** An extrato that is not read yet, with what nheww asks about it. */
function Reading({ one, busy, act }: { one: ExtratoRead } & Acting) {
  const far = one.asks !== "is_one" && progress(one);
  return (
    <>
      {far && (
        <p class="how" role="status">
          {inOnePiece(far)}
        </p>
      )}
      {one.asks && (
        <>
          <p>
            {one.asks === "is_one"
              ? `Não tenho certeza do que é ${one.file}. É o extrato de uma conta?`
              : "De qual conta é este extrato?"}
          </p>
          <div class="answers">
            {one.asks === "is_one" ? (
              <>
                <button type="button" aria-disabled={busy} onClick={() => act(() => sayIsExtrato(one.id, true))}>
                  Sim, é um extrato
                </button>
                <button type="button" aria-disabled={busy} onClick={() => act(() => sayIsExtrato(one.id, false))}>
                  Não é
                </button>
              </>
            ) : (
              <>
                {one.contas.map(({ id, name }) => (
                  <button key={id} type="button" aria-disabled={busy} onClick={() => act(() => sayConta(one.id, id))}>
                    {name}
                  </button>
                ))}
                <button type="button" aria-disabled={busy} onClick={() => act(() => sayConta(one.id, null))}>
                  {one.contas.length === 1 ? "Não é esta" : "Nenhuma destas"}
                </button>
              </>
            )}
          </div>
        </>
      )}
    </>
  );
}

const some = (count: number, one: string, more: string) =>
  count ? [`${count.toLocaleString("pt-BR")} ${count === 1 ? one : more}`] : [];

/** How far it is, and what came of it. */
function said({ step, count, right, corrected, added, waits, out, ended_by }: ConferenciaShown): string {
  if (step === "collecting") return "";
  if (step === "comparing") {
    return `Conferindo… ${(count - waits).toLocaleString("pt-BR")} de ${movimentosOf(count)} já ${count - waits === 1 ? "resolvida" : "resolvidas"}.`;
  }
  if (right === count) return count === 1 ? "Tudo certo: a movimentação já estava registrada." : "Tudo certo: todas as movimentações já estavam registradas.";
  const all = [
    ...some(right, "já estava certo", "já estavam certos"),
    ...some(corrected, "corrigido", "corrigidos"),
    ...some(added, "incluído", "incluídos"),
    ...some(out, "ficou de fora", "ficaram de fora"),
    ...(step === "finished" ? some(waits, "ficou por responder", "ficaram por responder") : some(waits, "por responder", "por responder")),
  ].join(", ");
  if (step === "asking") return `${all}.`;
  return `${ended_by ? `Encerrada por ${ended_by}.` : "Tudo conferido:"} ${all}.`;
}

/** Why nheww does not know what one is. */
function whyWaits({ why, may_be }: Doubt, way: "in" | "out"): string {
  if (why === "which") return may_be.length > 1 ? "Pode ser um destes, que já estão registrados:" : "Pode ser este, que já está registrado:";
  return {
    fatura: "Parece pagamento de fatura de cartão.",
    cash: way === "in" ? "Parece depósito em dinheiro." : "Parece saque.",
    invested: way === "in" ? "Parece resgate de investimento." : "Parece aplicação.",
    yield: "Parece rendimento da conta.",
    ours: "Parece transferência entre contas de vocês.",
    expected: "Parece um fixo que está previsto.",
    what_for: way === "in" ? "Falta dizer do que foi." : "Falta dizer com o que foi.",
    unclear: "Não deu para saber o que foi.",
  }[why];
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

type Acting = Pick<ReturnType<typeof useActing>, "busy" | "act">;

/** The word that nheww waits for. With a sum that is wrong it says that one goes on in spite of it. */
function Begin({ one, busy, act }: { one: ConferenciaShown } & Acting) {
  if (one.step !== "collecting" || one.readings.length || !one.extratos.length) return null;
  return (
    <button type="button" class="main" aria-disabled={busy} onClick={() => act(() => beginConferencia(one.id))}>
      {one.extratos.some(isWrong) ? "Continuar assim mesmo" : "Pode conferir"}
    </button>
  );
}

/** Before it begins it can go as if it had never come. Its item offers that only when something is wrong or not read yet. */
function Discard({ one, busy, act }: { one: ConferenciaShown } & Acting) {
  if (one.step !== "collecting") return null;
  return (
    <button type="button" class={one.readings.length ? undefined : "bare"} aria-disabled={busy} onClick={() => act(() => discardConferencia(one.id))}>
      Descartar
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
        one.extratos.filter((extrato) => isWrong(extrato) || extrato.off === null).map((extrato) => (
          <p key={extrato.conta}>
            <Sum extrato={extrato} />
          </p>
        ))}
      {one.step === "collecting" && one.extratos.some(({ missed }) => missed.length) && (
        <p>Uma parte do arquivo não foi lida. Veja qual antes de continuar.</p>
      )}
      {one.readings.map((reading) => (
        <Reading key={reading.id} {...{ one: reading, busy, act }} />
      ))}
      {how && <p>{inOnePiece(how)}</p>}
      <div class="answers">
        <Begin {...{ one, busy, act }} />
        {(one.extratos.some(isWrong) || one.readings.some(({ asks }) => !asks)) && <Discard {...{ one, busy, act }} />}
        {one.extratos.length > 0 && (
          <a class="link" href={conferenciaPlace(one.id)}>
            {one.step === "collecting" ? "Ver as movimentações" : "Ver a conferência"}
          </a>
        )}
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

interface PageProps {
  panel: Panel;
  onEdit: (what: Editable) => void;
  onComplete: (what: Completing) => void;
}

export function ConferenciaPage({ panel, onEdit, onComplete }: PageProps) {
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
  const [ignored, kept] = [movimentos.filter(({ left_out }) => left_out), movimentos.filter(({ left_out }) => !left_out)];
  const those = (came: MovimentoShown["came"]) => kept.filter((each) => each.came === came);
  const waits = those("waits");
  // What nheww is still at, and what it has no model for, are no question to anybody.
  const [asked, open] = [waits.filter(({ doubt }) => doubt), waits.filter(({ doubt }) => !doubt)];
  const lines = { panel, today, onEdit, onComplete };
  return (
    <div class="conferencia">
      <h1 tabIndex={-1}>{NAME}</h1>
      {one.extratos.map((extrato) => (
        <div key={extrato.conta} class="of">
          <p>
            <Of {...{ extrato, today }} />
          </p>
          <p class={isWrong(extrato) ? "wrong" : "note"}>
            <Sum extrato={extrato} />
          </p>
          <Missed extrato={extrato} />
        </div>
      ))}
      <p class="how" role="status">
        {inOnePiece(said(one))}
      </p>
      <Doing one={one} />
      {panel.chat.connected && <Problem of={list} />}
      {one.step === "collecting" ? (
        <Movimentos {...lines} title="No extrato" those={kept} />
      ) : (
        <>
          <Movimentos
            {...lines}
            title={one.step === "finished" ? "Ficaram por responder" : "Por responder"}
            note="Estes não entram em nenhum total até alguém completar."
            those={asked}
          />
          <Movimentos
            {...lines}
            title={one.step === "comparing" ? "Ainda conferindo" : "Sem lançamento"}
            note={one.step === "asking" ? "Se faltou registrar algum destes, conte na conversa." : undefined}
            those={open}
          />
          <Movimentos {...lines} title="Corrigidos" those={those("corrected")} />
          <Movimentos {...lines} title="Incluídos" those={those("added")} />
          <Movimentos {...lines} title="Já estavam certos" those={those("right")} />
          <Movimentos
            {...lines}
            title="Ficaram de fora"
            note="Alguém excluiu ou descartou estes, e eles não voltam sozinhos."
            those={those("out")}
          />
        </>
      )}
      <Movimentos
        {...lines}
        title="Deixadas de fora a pedido"
        note="Vocês pediram para ignorar estas. Elas contam na soma do extrato, e não viram lançamento."
        those={ignored}
      />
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
  if (one.step === "collecting") {
    const discarded = async () => {
      await discardConferencia(one.id);
      location.hash = ""; // there is no such page any more
    };
    return (
      <div class="buttons">
        <Begin {...{ one, busy, act }} />
        <button type="button" class="quiet" aria-disabled={busy} onClick={() => act(discarded)}>
          Descartar
        </button>
        {problem}
      </div>
    );
  }
  if (!asking) {
    return (
      <div class="buttons">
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
        O que já foi conferido fica como está. O resto continua por responder nesta página, e não dá para reabrir a
        conferência.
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

interface MovimentosProps extends PageProps {
  today: string;
  title: string;
  note?: string;
  those: MovimentoShown[];
}

/** By the day of the bank. One that is a lançamento is the line of that, which opens. */
function Movimentos({ panel, today, title, note, those, onEdit, onComplete }: MovimentosProps) {
  if (!those.length) return null;
  return (
    <section>
      <h2>
        {title} <span class="note">{those.length.toLocaleString("pt-BR")}</span>
      </h2>
      {note && <p class="note">{note}</p>}
      <ul class="entries" aria-label={title}>
        {those.flatMap(({ number, date, entry, text, way, amount, was, doubt }, n) => [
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
                  {was && <Corrected {...{ was, entry, today }} />}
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
                {doubt && <Asked {...{ doubt, today, onEdit }} what={{ date, amount, way, text, doubt }} onComplete={onComplete} />}
              </div>
            </li>
          ),
        ])}
      </ul>
    </section>
  );
}

/** What was told, and what the bank says. */
function Corrected({ was, entry, today }: { was: Was; entry: Entry; today: string }) {
  const pairs = [
    was.amount !== null && ["Valor", `R$ ${was.amount}`, `R$ ${entry.amount}`],
    was.date !== null && ["Data", dayName(was.date, today), dayName(entry.date, today)],
  ].filter((pair) => !!pair);
  return (
    <span class="corrected">
      {pairs.map(([what, before, after]) => (
        <span key={what}>
          <span class="hidden">{what}: era </span>
          <del>{before}</del>
          <span class="hidden">, agora é </span>
          <span aria-hidden="true"> → </span>
          <ins>{after}</ins>{" "}
        </span>
      ))}
    </span>
  );
}

interface AskedProps extends Pick<PageProps, "onEdit" | "onComplete"> {
  doubt: Doubt;
  what: Completing;
  today: string;
}

/** What is not known of one, and what a person can do about it. */
function Asked({ doubt, what, today, onEdit, onComplete }: AskedProps) {
  const { busy, error, act } = useActing();
  const name = doubt.counterparty ?? (what.text || "sem descrição");
  const of = <span class="hidden">: {name}, R$ {what.amount}</span>;
  return (
    <div class="asks">
      <p>{whyWaits(doubt, what.way)}</p>
      {doubt.why === "which" && doubt.may_be.length > 0 && (
        <ul>
          {doubt.may_be.map(({ number, whole, counterparty, amount, date }) => (
            <li key={number}>
              {counterparty}, {inOnePiece(`R$ ${amount}`)}, {inOnePiece(dayName(date, today))}{" "}
              <button type="button" class="link" onClick={() => onEdit({ number, whole })}>
                Editar<span class="hidden"> o lançamento {counterparty}, R$ {amount}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <div class="answers">
        <button type="button" onClick={() => onComplete(what)}>
          {doubt.why === "which" ? "É outro, completar" : "Completar"}
          {of}
        </button>
        <button type="button" class="bare" aria-disabled={busy} onClick={() => act(() => discardDoubt(doubt.id))}>
          Descartar{of}
        </button>
        {error && (
          <p class="error" role="alert">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
