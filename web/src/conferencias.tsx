// A conferência: the extratos of the casa, and the faturas of its cartões, compared with what is registered. Its item in the conversa, which counts
// as nheww goes on and then asks one question after the other, and its page, with every question first, and then what each movimento came
// to: what was corrected, what was added, and what was right.
// nheww compares (reconciling.py); here is only what it says, and what a person does with it.
import type { ComponentChildren } from "preact";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "preact/hooks";
import { Amount } from "./amount";
import {
  answerAbsent, answerAsked, answerInWords, beginConferencia, conferenciaDetail, discardConferencia, discardExtrato, discardFile, endConferencia, goOnWith,
  sayConta, sayIsExtrato, undoConferencia,
} from "./api";
import type { AbsentShown, AnswerDone, Behind, ConferenciaAsks, ConferenciaBehind, ConferenciaQuestion, ConferenciaShown, Entry, ExtratoRead, ExtratoShown, MovimentoShown, Stayed, Undoing, Was, YieldsOf } from "./api-types";
import type { Completing } from "./edit";
import { Asking, type Editable, whyNot } from "./entry";
import { inOnePiece } from "./links";
import { Line } from "./messages";
import { What } from "./meta";
import { type Moving, SavingLine } from "./metas";
import { type Panel, positive } from "./painel";
import { Problem } from "./painel-page";
import { dayName, fullDay, periodName } from "./periods";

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
  const { ledger, today, movimentos, absent, stayed } = found;
  const entries = [...movimentos, ...absent, ...stayed].flatMap(({ entry }) => (entry ? [entry] : []));
  return {
    ...{ ledger, today, entries, count: entries.length, name: NAME, conferencia: found, amount: null, of: CONFERENCIA },
    ...{ period: null, totals: null, pending: [], previstos: [], savings: [] },
  };
}

// --- in words -------------------------------------------------------------------------------------------------

const movimentosOf = (count: number) => `${count.toLocaleString("pt-BR")} ${count === 1 ? "movimentação" : "movimentações"}`;

/** How many of them another extrato of the same conferência has as well, and so are not counted again. */
function repeated({ count, new: fresh }: ExtratoShown): string {
  if (fresh === count) return "";
  if (!fresh) return count === 1 ? ", repetida" : ", todas repetidas";
  return `, ${(count - fresh).toLocaleString("pt-BR")} ${count - fresh === 1 ? "repetida" : "repetidas"}`;
}

function Of({ extrato, today }: { extrato: ExtratoShown; today: string }) {
  const { conta, first, last, count, fatura } = extrato;
  if (fatura) {
    return (
      <>
        <b>{conta}</b>, {inOnePiece(`fatura que ${fatura.due < today ? "venceu" : "vence"} em ${dayName(fatura.due, today)}`)}
        {fatura.open && ", ainda aberta"}, {inOnePiece(movimentosOf(count))}
        {inOnePiece(repeated(extrato))}
      </>
    );
  }
  const days = periodName({ kind: "dates", first, last }, today);
  return (
    <>
      <b>{conta}</b>, {inOnePiece(days)}, {inOnePiece(movimentosOf(count))}
      {inOnePiece(repeated(extrato))}
    </>
  );
}

/** Whose a file is, after "com" or "Descartar". */
const itsName = ({ conta, fatura }: ExtratoShown) => (fatura ? `a fatura do cartão ${conta}` : `o extrato de ${conta}`);

/** What the files of a conferência are: extratos, faturas, or both. */
function filesOf({ extratos }: ConferenciaShown) {
  const faturas = extratos.filter(({ fatura }) => fatura).length;
  const several = extratos.length > 1;
  if (!faturas) return several ? { the: "os extratos", on: "Nos extratos" } : { the: "o extrato", on: "No extrato" };
  if (faturas === extratos.length) return several ? { the: "as faturas", on: "Nas faturas" } : { the: "a fatura", on: "Na fatura" };
  return { the: "os arquivos", on: "Nos arquivos" };
}

/** "no extrato", "nas faturas" */
const inFiles = (one: ConferenciaShown) => filesOf(one).on.toLowerCase();

const lancamentos = (count: number) => `${count.toLocaleString("pt-BR")} ${count === 1 ? "lançamento" : "lançamentos"}`;

/** That some of what people told is not there, which the page has. */
function notThere(one: ConferenciaShown): string {
  const { absent, step } = one;
  if (!absent) return "";
  if (step === "finished") return `${lancamentos(absent)} não ${absent === 1 ? "estava" : "estavam"} ${inFiles(one)} e ${absent === 1 ? "continua registrado" : "continuam registrados"}.`;
  return `${lancamentos(absent)} de vocês não ${absent === 1 ? "está" : "estão"} ${inFiles(one)}. Veja se é para manter ou excluir.`;
}

const isWrong = ({ off }: ExtratoShown) => off !== null && off !== "0,00";

/** What came of adding the movimentos up. */
function Sum({ extrato }: { extrato: ExtratoShown }) {
  const { off, unread, closing, comes_to, fatura } = extrato;
  const lost =
    unread > 0 && ` Não deu para ler ${unread === 1 ? "1 linha" : `${unread.toLocaleString("pt-BR")} linhas`} do arquivo.`;
  if (fatura && off === null) return <>Não deu para conferir a soma, porque falta no arquivo o total desta fatura ou o da anterior.{lost}</>;
  if (fatura && !isWrong(extrato)) return <>A soma bate com o total da fatura, {money(fatura.total)}.{lost}</>;
  if (off === null) {
    return <>Não deu para conferir a soma, porque falta no arquivo o saldo do começo ou o do fim.{lost}</>;
  }
  if (!isWrong(extrato)) return <>A soma bate com o saldo do extrato.{lost}</>;
  return (
    <>
      <b>{fatura ? "A soma não bate com o total da fatura." : "A soma não bate com o saldo do extrato."}</b>{" "}
      {fatura ? "O banco diz" : "No fim, o banco diz"} {money(closing)}, e as movimentações que eu li dão{" "}
      {money(comes_to)}. A diferença é de {money(positive(off))}.{lost} Pode faltar alguma movimentação.
    </>
  );
}

const money = (amount: string | null) => inOnePiece(`R$ ${amount}`);

/** The cards on a fatura that nobody registered. */
function Unknown({ extrato: { fatura } }: { extrato: ExtratoShown }) {
  if (!fatura?.unknown.length) return null;
  const several = fatura.unknown.length > 1;
  const which = new Intl.ListFormat("pt-BR").format(fatura.unknown);
  return (
    <p class="note">
      {inOnePiece(several ? `Os finais ${which} não estão no cadastro deste cartão.` : `O final ${which} não está no cadastro deste cartão.`)}{" "}
      Diga quem usa em{" "}
      <a class="link" href="#/contas">
        Contas e cartões
      </a>
      .
    </p>
  );
}

/** The faturas that a conta paid and nheww has not. */
function MissingFaturas({ one, today }: { one: ConferenciaShown; today: string }) {
  return (
    <>
      {one.missing.map(({ cartao, name, due }) => (
        <p key={`${cartao} ${due}`} class="missing-fatura">
          {inOnePiece(`Falta a fatura do cartão ${name} que ${due < today ? "venceu" : "vence"} em ${dayName(due, today)}.`)} Mande na conversa para
          eu conferir as compras.
        </p>
      ))}
    </>
  );
}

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

/** Of one that was not read whole nobody can say what is not on it. */
const NotWhole = ({ extrato }: { extrato: ExtratoShown }) =>
  extrato.unread > 0 || extrato.missed.length > 0 || isWrong(extrato) ? (
    <p class="note">
      {extrato.fatura ? "Por isso, não aponto lançamentos que podem estar faltando nesta fatura." : "Por isso, não aponto lançamentos que podem estar faltando neste extrato."}
    </p>
  ) : null;

/** How far nheww is with a file. */
function progress({ file, lines, done, again, read }: ExtratoRead): string {
  if (read) return "";
  if (!lines) return `Abrindo ${file}…`;
  if (done === lines) return "Já li tudo. Falta só separar o que é para deixar de fora.";
  const far = `${done.toLocaleString("pt-BR")} de ${lines.toLocaleString("pt-BR")} linhas`;
  return again ? `A soma não bateu, e estou lendo de novo com mais atenção: ${far}.` : `Lendo ${file}… ${far}.`;
}

interface FileProps extends Acting {
  alone: boolean; // it is all there is in the conferência, which waits to begin
}

/** An extrato that is not read yet, with what nheww asks about it. Whatever it is, the others go on without it. */
function Reading({ one, alone, busy, act, onRegister }: { one: ExtratoRead; onRegister: (what: ExtratoRead) => void } & FileProps) {
  const [there, setThere] = useState(false); // it is registered, somebody says
  const far = one.asks !== "is_one" && progress(one);
  const fresh = one.asks === "new_conta" || one.asks === "new_cartao";
  const called = one.called && ` (${one.called})`;
  const which = one.asks === "conta" || one.asks === "cartao" || (fresh && there);
  const words = one.fatura
    ? { is: "É a fatura de um cartão?", yes: "Sim, é uma fatura", which: "De qual cartão é esta fatura?", there: "Já está cadastrado", none: ["Não é este", "Nenhum destes"] }
    : { is: "É o extrato de uma conta?", yes: "Sim, é um extrato", which: "De qual conta é este extrato?", there: "Já está cadastrada", none: ["Não é esta", "Nenhuma destas"] };
  return (
    <div class="file">
      {!alone && (which || fresh) && <b>{one.file}</b>}
      {far && (
        <p class="how" role="status">
          {inOnePiece(far)}
        </p>
      )}
      {one.asks && (
        <>
          <p>
            {one.asks === "is_one"
              ? `Não tenho certeza do que é ${one.file}. ${words.is}`
              : which
                ? words.which
                : one.asks === "new_cartao"
                  ? inOnePiece(`Esta fatura${called} é de um cartão que ainda não está cadastrado.`)
                  : inOnePiece(`Este extrato${called} é de uma conta que ainda não está cadastrada.`)}
          </p>
          <div class="answers">
            {one.asks === "is_one" ? (
              <>
                <button type="button" aria-disabled={busy} onClick={() => act(() => sayIsExtrato(one.id, true))}>
                  {words.yes}
                </button>
                <button type="button" aria-disabled={busy} onClick={() => act(() => sayIsExtrato(one.id, false))}>
                  Não é
                </button>
              </>
            ) : which ? (
              <>
                {one.contas.map(({ id, name }) => (
                  <button key={id} type="button" aria-disabled={busy} onClick={() => act(() => sayConta(one.id, id))}>
                    {name}
                  </button>
                ))}
                <button
                  type="button"
                  aria-disabled={busy}
                  onClick={() => (one.asks === "conta" || one.asks === "cartao" ? act(() => sayConta(one.id, null)) : setThere(false))}
                >
                  {words.none[one.contas.length === 1 ? 0 : 1]}
                </button>
              </>
            ) : (
              <>
                <button type="button" class="main" onClick={() => onRegister(one)}>
                  {one.asks === "new_cartao" ? "Cadastrar o cartão" : "Cadastrar a conta"}
                </button>
                {one.contas.length > 0 && (
                  <button type="button" class="bare" onClick={() => setThere(true)}>
                    {words.there}
                  </button>
                )}
              </>
            )}
            {one.asks !== "is_one" && !alone && <DiscardFile what={() => discardFile(one.id)} name={one.file} {...{ busy, act }} />}
          </div>
        </>
      )}
      {!one.asks && !alone && (
        <div class="answers">
          <DiscardFile what={() => discardFile(one.id)} name={one.file} {...{ busy, act }} />
        </div>
      )}
    </div>
  );
}

/** Of several, one goes without the others. */
const DiscardFile = ({ what, name, busy, act }: { what: () => Promise<unknown>; name: string } & Acting) => (
  <button type="button" class="bare" aria-label={`Descartar ${name}`} aria-disabled={busy} onClick={() => act(what)}>
    Descartar
  </button>
);

/** What to do with an extrato whose sum is wrong. Until somebody says so nothing of it is compared, and the others go on. */
function GoOn({ extrato, conferencia, alone, busy, act }: { extrato: ExtratoShown; conferencia: number } & FileProps) {
  if (!extrato.held) return null;
  return (
    <button
      type="button"
      class={alone ? "main" : undefined}
      aria-label={alone ? undefined : `Continuar assim mesmo com ${itsName(extrato)}`}
      aria-disabled={busy}
      onClick={() => act(() => (alone ? beginConferencia(conferencia) : goOnWith(extrato.id)))}
    >
      Continuar assim mesmo
    </button>
  );
}

/** Is there only one file, and the conferência waits to begin? What is done with it is done with all of it. */
const isAlone = ({ step, extratos, readings }: ConferenciaShown) => step === "collecting" && extratos.length + readings.length === 1;

const some = (count: number, one: string, more: string) =>
  count ? [`${count.toLocaleString("pt-BR")} ${count === 1 ? one : more}`] : [];

/** What those that wait come to: ", R$ 640,00", or what went out and what came in. */
function worth({ waits_out, waits_in }: ConferenciaShown): string {
  if (waits_out && waits_in) return `, R$ ${waits_out} de saídas e R$ ${waits_in} de entradas`;
  const one = waits_out ?? waits_in;
  return one ? `, R$ ${one}` : "";
}

/** How far it is, and what came of it. */
function said(one: ConferenciaShown): string {
  const { step, count, right, corrected, added, waits, out, not_come, absent, ended_by } = one;
  if (one.undone_by !== null) return `Desfeita por ${one.undone_by}.`;
  if (step === "collecting") return "";
  if (step === "comparing") {
    return `Conferindo… ${(count - waits).toLocaleString("pt-BR")} de ${movimentosOf(count)} já ${count - waits === 1 ? "resolvida" : "resolvidas"}.`;
  }
  if (!count) return ended_by ? `Encerrada por ${ended_by}.` : "";
  if (step === "finished" && right && !corrected && !added && !waits && !out && !not_come && !absent) return count === 1 ? "Tudo certo: a movimentação já estava registrada." : "Tudo certo: todas as movimentações já estavam registradas.";
  const all = [
    ...some(right, "já estava certo", "já estavam certos"),
    ...some(corrected, "corrigido", "corrigidos"),
    ...some(added, "incluído", "incluídos"),
    ...some(out, "ficou de fora", "ficaram de fora"),
    ...(step === "finished" ? some(waits, "ficou por responder", "ficaram por responder") : some(waits, "por responder", "por responder")),
  ].join(", ") + worth(one) + (not_come ? `. ${some(not_come, "parcela não veio na fatura", "parcelas não vieram na fatura").join("")}` : "");
  if (step === "asking") return `${all}.`;
  const how = ended_by ? `Encerrada por ${ended_by}.` : waits || absent ? "Encerrada depois de três dias sem resposta:" : "Tudo conferido:";
  return `${how} ${all}.`;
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

const canBegin = ({ can_begin, extratos }: ConferenciaShown) => can_begin && extratos.some(({ held }) => !held);

/** The word that nheww waits for. What waits for an answer stays behind. */
function Begin({ one, busy, act }: { one: ConferenciaShown } & Acting) {
  if (!canBegin(one)) return null;
  return (
    <button type="button" class="main" aria-disabled={busy} onClick={() => act(() => beginConferencia(one.id))}>
      Pode conferir
    </button>
  );
}

/** Before it begins it can go as if it had never come. Its item offers that when its only file is wrong or not read yet. */
function Discard({ one, busy, act }: { one: ConferenciaShown } & Acting) {
  if (one.step !== "collecting") return null;
  return (
    <button type="button" class="bare" aria-disabled={busy} onClick={() => act(() => discardConferencia(one.id))}>
      Descartar
    </button>
  );
}

// --- what it asks ------------------------------------------------------------------------------------------------

const A_MOMENT = 600; // ms

interface AnswersProps {
  asks: ConferenciaAsks;
  /** The doubt, when it is about that one alone. */
  alone?: number;
  children?: ComponentChildren; // other things to do about it
  onDone: (done: AnswerDone) => void;
}

/** The answers that a tap gives. Another question may take the place of this one under somebody's finger: what is tapped in the first moment
 * after that was meant for the one before. */
function Answers({ asks, alone, children, onDone }: AnswersProps) {
  const { busy, error, act } = useActing();
  const [more, setMore] = useState(false);
  const since = useRef(0);
  const which = `${asks.id} ${alone} ${asks.said}`;
  useLayoutEffect(() => {
    since.current = performance.now();
    setMore(false);
  }, [which]);
  const tap = (code: string) => {
    if (performance.now() - since.current < A_MOMENT) return;
    void act(async () => onDone(await answerAsked(alone ?? asks.id, { code, alone: alone !== undefined })));
  };
  const those = more ? [...asks.answers, ...asks.more] : asks.answers;
  return (
    <>
    {those.length > 0 && (
    <div class="answers" role="group" aria-label="Respostas">
      {those.map(({ code, label }) => (
        <button key={`${which} ${code}`} type="button" aria-disabled={busy} onClick={() => tap(code)}>
          {label}
        </button>
      ))}
    </div>
    )}
    <div class="answers others">
      {!more && asks.more.length > 0 && (
        <button key={`${which} more`} type="button" class="bare" aria-expanded={false} onClick={() => setMore(true)}>
          {asks.more_called}
        </button>
      )}
      {children}
      {asks.can_leave && (
        <button key={`${which} leave`} type="button" class="bare" aria-disabled={busy} onClick={() => tap("leave")}>
          Não registrar
        </button>
      )}
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
    </div>
    </>
  );
}

const TheBanks = ({ asks, of }: { asks: ConferenciaAsks; of?: string }) =>
  asks.bank ? <p class="note the-banks">{inFile(asks.fatura, of)}: {asks.bank}</p> : null;
/** Where the bank says it. `name`: of the conta or the cartão, when there are several. */
const inFile = (fatura: boolean, name?: string) => {
  if (fatura) return name ? `Na fatura do cartão ${name}` : "Na fatura";
  return name ? `No extrato de ${name}` : "No extrato";
};
const ALONE = "Pode mandar outros extratos e faturas também. Dez minutos depois do último, eu começo sozinho.";

// --- in the conversa ---------------------------------------------------------------------------------------------

interface ItemProps {
  one: ConferenciaShown;
  today: string;
  onReply: () => void; // to answer in one's own words
  onRegister: (what: ExtratoRead) => void;
}

export function ConferenciaItem({ one, today, onReply, onRegister }: ItemProps) {
  const { busy, error, act } = useActing();
  const [done, setDone] = useState("");
  const { asks } = one;
  const question = useRef<HTMLParagraphElement>(null);
  const answered = useRef(false);
  useEffect(() => {
    // The button that was tapped is gone.
    if (answered.current) question.current?.focus({ preventScroll: true });
    answered.current = false;
  }, [asks?.id, asks?.said]);
  const how = said(one);
  const alone = isAlone(one);
  const only = alone ? one.extratos[0] : undefined;
  return (
    <div class="conferencia">
      <b class="name">{NAME}</b>
      {one.extratos.map((extrato) => (
        <div key={extrato.id} class="file">
          <p>
            <Of {...{ extrato, today }} />
          </p>
          {/* Of several, only what is wrong. The page says the rest. */}
          {(extrato.held || (one.step === "collecting" && (isWrong(extrato) || (alone && extrato.off === null)))) && (
            <p>
              <Sum extrato={extrato} />
            </p>
          )}
          {extrato.held && !alone && (
            <div class="answers">
              <GoOn {...{ extrato, conferencia: one.id, alone, busy, act }} />
              <DiscardFile what={() => discardExtrato(extrato.id)} name={itsName(extrato)} {...{ busy, act }} />
            </div>
          )}
        </div>
      ))}
      {one.step === "collecting" && one.extratos.some(({ missed }) => missed.length) && (
        <p>Uma parte do arquivo não foi lida. Veja qual antes de continuar.</p>
      )}
      {one.readings.map((reading) => (
        <Reading key={reading.id} {...{ one: reading, alone, busy, act, onRegister }} />
      ))}
      {how && <p>{inOnePiece(how)}</p>}
      {one.absent > 0 && <p>{inOnePiece(notThere(one))}</p>}
      {canBegin(one) && <p class="note">{ALONE}</p>}
      <p class="note done" role="status">
        {/* Of one that was undone, nothing that was answered holds any more. */}
        {one.undone_by === null && done}
      </p>
      <MissingFaturas {...{ one, today }} />
      {asks && (
        <div class="question">
          {one.asks_of > 1 && (
            <p class="note">
              Pergunta {one.asks_number.toLocaleString("pt-BR")} de {one.asks_of.toLocaleString("pt-BR")}
            </p>
          )}
          <p class="asked" ref={question} tabIndex={-1}>
            {inOnePiece(asks.said)}
          </p>
          <TheBanks asks={asks} />
          <Answers
            asks={asks}
            onDone={({ said }) => {
              answered.current = true;
              setDone(said);
            }}
          >
            {!asks.by_tap && (
              <button type="button" class={asks.answers.length ? "bare" : ""} onClick={onReply}>
                {asks.answers.length ? "Outra resposta" : "Responder"}
              </button>
            )}
          </Answers>
        </div>
      )}
      <div class="answers">
        <Begin {...{ one, busy, act }} />
        {only && <GoOn {...{ extrato: only, conferencia: one.id, alone, busy, act }} />}
        {(only?.held || (alone && one.readings.some(({ asks }) => asks !== "is_one"))) && <Discard {...{ one, busy, act }} />}
        {one.extratos.length > 0 && (
          <a class="link" href={conferenciaPlace(one.id)}>
            {one.step === "collecting" ? "Ver as movimentações" : one.asks_of > 1 ? "Ver todas as perguntas" : one.absent && one.step === "asking" ? (one.absent === 1 ? "Ver qual é" : "Ver quais são") : "Ver a conferência"}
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
  onRegister: (what: ExtratoRead) => void;
  onSaving: (what: Moving) => void;
}

/** A line of the page: a movimento, with the one on the other side of its transferência, when that is here too. */
type Shown = MovimentoShown & { other?: MovimentoShown };

/** The yields of a month are one lançamento, and so one line, under the day of the last of them. A transferência with both its sides is one as
 *  well, under the day it left. */
function once(movimentos: MovimentoShown[]): Shown[] {
  const lines = new Map<number, Shown>();
  for (const each of movimentos) {
    if (!each.entry) continue;
    const before = lines.get(each.entry.number);
    const line: Shown = before && before.way === "out" && !each.adds_up ? { ...before, other: each } : { ...each, other: each.adds_up ? undefined : before };
    // What was there already says nothing of what else came.
    const told = [before, each].find((one) => one && one.came !== "right");
    lines.set(each.entry.number, told ? { ...line, came: told.came, was: told.was } : line);
  }
  return movimentos.flatMap((each) => {
    if (!each.entry) return [each];
    const line = lines.get(each.entry.number)!;
    return line.number === each.number ? [line] : [];
  });
}

export function ConferenciaPage({ panel, onEdit, onComplete, onSaving, onRegister }: PageProps) {
  const { list } = panel;
  const { busy, error, act } = useActing();
  const seen = panel.listed;
  const undone = !!seen && "conferencia" in seen && seen.conferencia.undone_on !== null;
  // What was answered last does not hold any more.
  useEffect(() => {
    if (undone) panel.tell("");
  }, [panel, undone]);
  if (!seen || !("conferencia" in seen)) {
    return (
      <>
        <h1 tabIndex={-1}>{NAME}</h1>
        {list.problem ? <Problem of={list} /> : <p class="note">Carregando…</p>}
      </>
    );
  }
  const { today } = seen;
  const { conferencia: one, movimentos, yields, questions, absent, undoing, undone_on, stayed } = seen.conferencia;
  const collecting = one.step === "collecting";
  const ignored = movimentos.filter(({ left_out }) => left_out);
  // While it collects all of them wait for the same word.
  const held = collecting ? [] : movimentos.filter((each) => each.held && !each.left_out);
  const kept = once(movimentos.filter((each) => !each.left_out && (collecting || !each.held)));
  const alone = isAlone(one);
  const those = (came: MovimentoShown["came"]) => kept.filter((each) => each.came === came);
  const waits = those("waits");
  // Two of them may be one transferência: only one is asked about, and its answer may settle the other.
  const asked = new Set(questions.flatMap((question) => question.movimentos));
  const behind = waits.filter(({ number, doubt }) => doubt && !asked.has(number));
  // What nheww is still at, and what it has no model for, are no question to anybody.
  const open = waits.filter(({ doubt }) => !doubt);
  const several = new Set(one.extratos.map(({ conta, fatura }) => `${conta} ${!!fatura}`)).size > 1;
  const files = filesOf(one);
  const lines = { panel, today, several, yields, onEdit, onSaving };
  return (
    <div class="conferencia">
      <h1 tabIndex={-1}>{NAME}</h1>
      {one.extratos.map((extrato) => (
        <div key={extrato.id} class="of">
          <p>
            <Of {...{ extrato, today }} />
          </p>
          <p class={isWrong(extrato) ? "wrong" : "note"}>
            <Sum extrato={extrato} />
          </p>
          <Unknown extrato={extrato} />
          <Missed extrato={extrato} />
          {!collecting && !undone_on && <NotWhole extrato={extrato} />}
          {!alone && !undone_on && (collecting || extrato.held) && (
            <div class="answers">
              <GoOn {...{ extrato, conferencia: one.id, alone, busy, act }} />
              <DiscardFile what={() => discardExtrato(extrato.id)} name={itsName(extrato)} {...{ busy, act }} />
            </div>
          )}
        </div>
      ))}
      {one.readings.map((reading) => (
        <div key={reading.id} class="of">
          <Reading {...{ one: reading, alone, busy, act, onRegister }} />
        </div>
      ))}
      {error && (
        <p class="of error" role="alert">
          {error}
        </p>
      )}
      <p class="how" role="status">
        {undone_on ? (
          <>
            Desfeita por {one.undone_by} em {inOnePiece(fullDay(undone_on))}. Para conferir de novo, mande{" "}
            {files.the} outra vez.
          </>
        ) : (
          inOnePiece(said(one))
        )}
      </p>
      {canBegin(one) && <p class="how note">{ALONE}</p>}
      {!undone_on && <MissingFaturas {...{ one, today }} />}
      <Doing {...{ one, undoing }} />
      <Stay {...{ panel, today, stayed, onEdit }} />
      {panel.chat.connected && <Problem of={list} />}
      {one.step === "collecting" || undone_on ? (
        <Movimentos {...lines} title={files.on} those={kept} />
      ) : (
        <>
          <Questions
            {...{ panel, today, several, questions, movimentos, onComplete }}
            title={one.step === "finished" ? "Ficaram por responder" : "Por responder"}
          />
          <Movimentos
            {...lines}
            title="Dependem dessas respostas"
            note={
              behind.every(({ parcela }) => parcela)
                ? "São as próximas parcelas de compras que estão nas perguntas."
                : "Podem ser o outro lado de uma transferência interna, ou a próxima parcela de uma compra, que está nas perguntas."
            }
            those={behind}
          />
          <Movimentos
            {...lines}
            title={one.step === "comparing" ? "Ainda conferindo" : "Sem lançamento"}
            note={one.step === "asking" ? "Se faltou registrar algum destes, conte na conversa." : undefined}
            those={open}
          />
          <Absents {...{ panel, one, today, several, absent, onEdit }} />
          <Movimentos {...lines} title="Corrigidos" those={those("corrected")} />
          <Movimentos {...lines} title="Incluídos" those={those("added")} />
          <Movimentos {...lines} title="Já estavam certos" those={those("right")} />
          <Movimentos
            {...lines}
            title="Ficaram de fora"
            note="Alguém excluiu estes ou preferiu não registrar, ou o próprio banco cancelou. Eles não voltam sozinhos."
            those={those("out")}
          />
          <Absents {...{ panel, one, today, several, absent, onEdit }} said="kept" />
          <Absents {...{ panel, one, today, several, absent, onEdit }} said="excluded" />
        </>
      )}
      <Movimentos
        {...lines}
        title="Esperando vocês"
        note="São de um arquivo em que a soma não bate. Só confiro estas quando alguém disser para continuar."
        those={held}
      />
      <Movimentos
        {...lines}
        title="Deixadas de fora a pedido"
        note="Vocês pediram para ignorar estas. Elas contam na soma do arquivo, e não viram lançamento."
        those={ignored}
      />
    </div>
  );
}

/** What can be done with it now. Ending it with something left is asked once more, because it does not open again, and so is undoing it. */
function Doing({ one, undoing }: { one: ConferenciaShown; undoing: Undoing | null }) {
  const { busy, error, act } = useActing();
  const [asking, setAsking] = useState<"end" | "undo">();
  const id = useId();
  const stay = useRef<HTMLButtonElement>(null);
  const start = { end: useRef<HTMLButtonElement>(null), undo: useRef<HTMLButtonElement>(null) };
  const was = useRef<"end" | "undo">(undefined);
  const over = one.step === "finished";
  // Somebody else may have done it, or its days may be over.
  const open = asking === "undo" ? !!undoing : asking === "end" && !over;
  useEffect(() => {
    if (open) stay.current?.focus();
    else if (was.current) (start[was.current].current ?? document.querySelector<HTMLElement>(".conferencia h1"))?.focus();
    was.current = open ? asking : undefined;
  }, [open]);
  if (over && !undoing) return null;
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
        {isAlone(one) && one.extratos.map((extrato) => <GoOn key={extrato.id} {...{ extrato, conferencia: one.id, alone: true, busy, act }} />)}
        <button type="button" class="quiet" aria-disabled={busy} onClick={() => act(discarded)}>
          {isAlone(one) ? "Descartar" : "Descartar tudo"}
        </button>
        {problem}
      </div>
    );
  }
  if (!open) {
    return (
      <div class="buttons">
        {!over && (
          <button type="button" class="quiet" ref={start.end} onClick={() => setAsking("end")}>
            Encerrar
          </button>
        )}
        {undoing && (
          <button type="button" class="quiet" ref={start.undo} onClick={() => setAsking("undo")}>
            Desfazer conferência
          </button>
        )}
        {undoing?.until && <p class="note">Dá para desfazer até {inOnePiece(fullDay(undoing.until))}.</p>}
        {problem}
      </div>
    );
  }
  const undo = asking === "undo";
  const title = undo ? "Desfazer a conferência?" : "Encerrar a conferência?";
  const files = filesOf(one).the;
  const waiting = one.readings.length + one.extratos.filter(({ held }) => held).length;
  return (
    <div
      class="leaving"
      role="alertdialog"
      aria-label={title}
      aria-describedby={id}
      onKeyDown={(event) => event.key === "Escape" && setAsking(undefined)}
    >
      <strong>{title}</strong>
      <div id={id} class="what">
        {undo ? (
          <>
            <ul>
              {becomes(undoing!, one).map((what) => (
                <li key={what}>{inOnePiece(what)}</li>
              ))}
            </ul>
            <p class="note">Se mudar de ideia, é só mandar {files} de novo.</p>
          </>
        ) : (
          <p>
            O que já foi conferido fica como está.{" "}
            {one.absent > 0
              ? `${one.absent === 1 ? `O lançamento que não está ${inFiles(one)} continua registrado` : `Os ${lancamentos(one.absent)} que não estão ${inFiles(one)} continuam registrados`}, e não dá para reabrir a conferência.`
              : "O resto continua por responder nesta página, e não dá para reabrir a conferência."}{" "}
            {waiting > 0 &&
              (waiting === 1
                ? "Um arquivo ainda não foi conferido e fica de fora."
                : `${waiting.toLocaleString("pt-BR")} arquivos ainda não foram conferidos e ficam de fora.`)}
          </p>
        )}
      </div>
      {problem}
      <div>
        <button type="button" class="main" ref={stay} onClick={() => setAsking(undefined)}>
          Cancelar
        </button>
        <button
          type="button"
          class="danger"
          aria-disabled={busy}
          onClick={() => act(() => (undo ? undoConferencia : endConferencia)(one.id))}
        >
          {undo ? "Desfazer" : "Encerrar"}
        </button>
      </div>
    </div>
  );
}

/** What undoing it comes to, a sentence for each kind of lançamento. */
function becomes({ back, out, changed, elsewhere, less }: Undoing, one: ConferenciaShown): string[] {
  const from = `d${filesOf(one).the}`; // "do extrato", "das faturas"
  const count = (many: number, one: string, more: string) =>
    many ? [many === 1 ? `1 lançamento ${one}.` : `${many.toLocaleString("pt-BR")} lançamentos ${more}.`] : [];
  const all = [
    ...count(back, "volta a ser como era", "voltam a ser como eram"),
    ...count(out, `que veio ${from} sai`, `que vieram ${from} saem`),
    ...count(changed, "fica como está, porque alguém mudou depois", "ficam como estão, porque alguém mudou depois"),
    ...count(elsewhere, "fica como está, porque também está em outra conferência", "ficam como estão, porque também estão em outra conferência"),
    ...count(less, "de rendimento fica só com o que veio de outra conferência", "de rendimento ficam só com o que veio de outra conferência"),
  ];
  if (!all.length) all.push("Nenhum lançamento muda.");
  if (one.waits) all.push(one.waits === 1 ? "A movimentação por responder sai também." : "As movimentações por responder saem também.");
  return all;
}

const WHY = { changed: "Alguém mudou depois da conferência.", elsewhere: "Também está em outra conferência." };

/** What undoing it left as it was. */
function Stay({ panel, today, stayed, onEdit }: Pick<PageProps, "panel" | "onEdit"> & { today: string; stayed: Stayed[] }) {
  if (!stayed.length) return null;
  const title = "Lançamentos que ficaram";
  return (
    <section>
      <h2>
        {title} <span class="note">{stayed.length.toLocaleString("pt-BR")}</span>
      </h2>
      <ul class="entries" aria-label={title}>
        {stayed.flatMap(({ entry, why }, i) => [
          entry.date !== stayed[i - 1]?.entry.date && (
            <li key={entry.date} class="day">
              <span>{dayName(entry.date, today)}</span>
            </li>
          ),
          <Line key={entry.number} entry={entry} onEdit={onEdit} onOpen={(opened) => panel.hold(opened)} under={WHY[why]} />,
        ])}
      </ul>
    </section>
  );
}

interface AbsentsProps extends Pick<PageProps, "panel" | "onEdit"> {
  one: ConferenciaShown;
  today: string;
  several: boolean; // contas
  absent: AbsentShown[];
  said?: "kept" | "excluded"; // left out: those that nobody answered
}

/** What people told and the extratos do not have. All can be kept with one tap, and they are excluded one at a time. */
function Absents({ panel, one, today, several, absent, said, onEdit }: AbsentsProps) {
  const { busy, error, act } = useActing();
  const list = useRef<HTMLUListElement>(null);
  const answered = useRef<number | undefined>(undefined); // the place in the list of the one that was
  const those = absent.filter((each) => each.said === (said ?? null));
  const all = those.map(({ entry }) => entry.number).join();
  useEffect(() => {
    if (answered.current === undefined) return;
    const lines = list.current?.querySelectorAll<HTMLElement>("li.entry") ?? [];
    (lines[Math.min(answered.current, lines.length - 1)] ?? document.querySelector<HTMLElement>(".conferencia h1"))?.focus({ preventScroll: true });
    answered.current = undefined;
  }, [all]);
  if (!those.length) return null;
  const over = one.step === "finished";
  const stays = those.length === 1 ? "ele" : "tudo aqui";
  const title = said === "kept" ? "Mantidos" : said === "excluded" ? "Excluídos" : `${those.length === 1 ? "Não está" : "Não estão"} ${inFiles(one)}`;
  const done = (n: number) => (what: AnswerDone) => {
    answered.current = n;
    panel.tell(what.said);
  };
  return (
    <section class="absent">
      <h2>
        {title} <span class="note">{those.length.toLocaleString("pt-BR")}</span>
      </h2>
      <p class="note">
        {said === "kept"
          ? `Não estão ${inFiles(one)}, e vocês preferiram manter.`
          : said === "excluded"
            ? "Para trazer um de volta, abra o lançamento e toque em Restaurar."
            : over
              ? `Ninguém respondeu, e ${stays} continua registrado. Ainda dá para excluir ou trocar a conta.`
              : `Pela data, já era para o banco mostrar. Pode ser engano, registro repetido ou coisa de outra conta. Se ninguém responder, ${stays} continua registrado.`}
      </p>
      {!said && those.length > 1 && (
        <div class="answers">
          <button
            type="button"
            aria-disabled={busy}
            onClick={() => act(async () => done(0)(await answerAbsent(one.id, { answer: "keep", entries: those.map(({ entry }) => entry.number), revision: null, to: null })))}
          >
            Manter todos
          </button>
          {error && (
            <p class="error" role="alert">
              {error}
            </p>
          )}
        </div>
      )}
      <ul class="entries" aria-label={title} ref={list}>
        {those.flatMap((each, n) => [
          each.entry.date !== those[n - 1]?.entry.date && (
            <li key={each.entry.date} class="day">
              <span>{dayName(each.entry.date, today)}</span>
            </li>
          ),
          <Line
            key={each.entry.number}
            entry={each.entry}
            onEdit={onEdit}
            onOpen={(opened) => panel.hold(opened)}
            under={said ? each.by && `${each.by} ${said === "kept" ? "manteve" : "excluiu"}.` : several && whereNot(each)}
            after={!said && <About one={each} conferencia={one.id} over={over} onDone={done(n)} />}
          />,
        ])}
      </ul>
    </section>
  );
}

/** Of several extratos, on which it is not. */
function whereNot({ contas, fatura }: AbsentShown): string {
  const names = new Intl.ListFormat("pt-BR").format(contas);
  if (fatura) return contas.length === 1 ? `Não está na fatura do cartão ${names}` : `Não está nas faturas de ${names}`;
  return contas.length === 1 ? `Não está no extrato de ${names}` : `Não está nos extratos de ${names}`;
}

/** The three answers to one of them. Excluding asks once more, as everywhere. */
function About({ one, conferencia, over, onDone }: { one: AbsentShown; conferencia: number; over: boolean; onDone: (done: AnswerDone) => void }) {
  const { busy, error, act } = useActing();
  const [asking, setAsking] = useState<"exclude" | "move">();
  const start = { exclude: useRef<HTMLButtonElement>(null), move: useRef<HTMLButtonElement>(null) };
  const first = useRef<HTMLButtonElement>(null);
  const was = useRef<"exclude" | "move">(undefined);
  const { entry, to } = one;
  useEffect(() => {
    if (asking === "move") first.current?.focus();
    if (!asking && was.current) start[was.current].current?.focus();
    was.current = asking;
  }, [asking]);
  const send = (answer: "keep" | "exclude" | "move", where: number | null = null) =>
    act(async () => onDone(await answerAbsent(conferencia, { answer, entries: [entry.number], revision: answer === "exclude" ? entry.revision : null, to: where })));
  const problem = error && (
    <p class="error" role="alert">
      {error}
    </p>
  );
  if (asking === "exclude") {
    return (
      <>
        <Asking entry={entry} until={over ? undefined : "até 30 dias depois do fim da conferência"} busy={busy} onExclude={() => send("exclude")} onStay={() => setAsking(undefined)} />
        {problem}
      </>
    );
  }
  const what = `${entry.counterparty}, R$ ${entry.amount}`;
  if (asking === "move") {
    return (
      <div class="which" role="group" aria-label={`De onde foi ${what}`} onKeyDown={(event) => event.key === "Escape" && setAsking(undefined)}>
        <p class="asked">De qual foi?</p>
        <div class="answers">
          {to.map(({ id, name }, n) => (
            <button key={id} type="button" ref={n ? undefined : first} aria-disabled={busy} onClick={() => send("move", id)}>
              {name}
            </button>
          ))}
          <button type="button" class="bare" onClick={() => setAsking(undefined)}>
            Cancelar
          </button>
        </div>
        {problem}
      </div>
    );
  }
  return (
    <div class="answers" role="group" aria-label={what}>
      <button type="button" aria-disabled={busy} ref={start.exclude} onClick={() => setAsking("exclude")}>
        Excluir
      </button>
      <button type="button" aria-disabled={busy} onClick={() => send("keep")}>
        Manter
      </button>
      {to.length > 0 && (
        <button type="button" class="bare" ref={start.move} onClick={() => setAsking("move")}>
          {entry.kind === "expense" ? "Era de outra conta ou cartão" : "Era de outra conta"}
        </button>
      )}
      {problem}
    </div>
  );
}

interface QuestionsProps extends Pick<PageProps, "panel" | "onComplete"> {
  today: string;
  several: boolean; // contas
  title: string;
  questions: ConferenciaQuestion[];
  movimentos: MovimentoShown[];
}

/** All that is asked, to be answered in any order. */
function Questions({ panel, today, several, title, questions, movimentos, onComplete }: QuestionsProps) {
  const list = useRef<HTMLUListElement>(null);
  const answered = useRef<number | undefined>(undefined); // the place in the list of the one that was
  const all = questions.map(({ id, count }) => `${id} ${count}`).join();
  useEffect(() => {
    if (answered.current === undefined) return;
    const { children } = list.current ?? { children: [] };
    const next = children[Math.min(answered.current, children.length - 1)];
    (next?.querySelector<HTMLElement>(".asked") ?? document.querySelector<HTMLElement>(".conferencia h1"))?.focus({ preventScroll: true });
    answered.current = undefined;
  }, [all]);
  if (!questions.length) return null;
  const missing = questions.filter(({ can_leave }) => !can_leave).length;
  return (
    <section>
      <h2>
        {title} <span class="note">{questions.length.toLocaleString("pt-BR")}</span>
      </h2>
      <p class="note">
        {!missing && "O que está aqui não entra em nenhum total até alguém responder."}
        {missing === questions.length &&
          (missing === 1
            ? "Até alguém responder, esta parcela continua contando no mês em que era esperada."
            : "Até alguém responder, estas parcelas continuam contando no mês em que eram esperadas.")}
        {!!missing &&
          missing < questions.length &&
          "O que está aqui não entra em nenhum total até alguém responder. As parcelas que não vieram continuam contando no mês em que eram esperadas."}
      </p>
      <ul class="entries questions" aria-label={title} ref={list}>
        {questions.map((one, n) => (
          <QuestionLine
            key={one.id}
            {...{ one, today, several, onComplete }}
            those={one.movimentos.flatMap((number) => movimentos.find((each) => each.number === number) ?? [])}
            onDone={({ said }) => {
              answered.current = n;
              panel.tell(said);
            }}
          />
        ))}
      </ul>
    </section>
  );
}

interface QuestionProps extends Pick<PageProps, "onComplete"> {
  one: ConferenciaQuestion;
  those: MovimentoShown[];
  today: string;
  several: boolean;
  onDone: (done: AnswerDone) => void;
}

/** One question. When it is about several movimentos, one of them can be answered alone. */
function QuestionLine({ one, those, today, several, onComplete, onDone }: QuestionProps) {
  const [only, setOnly] = useState<number>(); // the number of a movimento
  const [writing, setWriting] = useState(false);
  const single = those.find(({ number }) => number === only);
  const about = single ?? those[0];
  const alone = single?.doubt?.id;
  return (
    <li>
      <p class="asked" tabIndex={-1}>
        {inOnePiece(one.said)}
      </p>
      <TheBanks asks={one} of={several ? those[0]?.conta : undefined} />
      {those.length > 1 && (
        <details>
          <summary>Responder só uma delas</summary>
          <div class="ones" role="radiogroup" aria-label="A resposta vale para">
            {[undefined, ...those].map((each) => (
              <label key={each?.number ?? 0}>
                <input type="radio" name={`only-${one.id}`} checked={only === each?.number} onChange={() => setOnly(each?.number)} />
                {each ? inOnePiece(`R$ ${each.amount}, ${dayName(each.date, today)}`) : "Todas"}
              </label>
            ))}
          </div>
        </details>
      )}
      <Answers asks={one} {...{ alone, onDone }}>
        {!one.by_tap && (
          <button type="button" class={one.answers.length ? "bare" : ""} aria-expanded={writing} onClick={() => setWriting(!writing)}>
            {one.answers.length ? "Outra resposta" : "Responder"}
          </button>
        )}
        {!one.by_tap && about?.doubt && (
          <button
            type="button"
            class="bare"
            onClick={() => onComplete({ ...about, doubt: about.doubt!, others: single ? 0 : those.length - 1 })}
          >
            Completar
          </button>
        )}
      </Answers>
      {writing && <InWords doubt={alone ?? one.id} alone={!!single} onDone={onDone} />}
    </li>
  );
}

/** An answer in one's own words. nheww reads it, which takes seconds. */
function InWords({ doubt, alone, onDone }: { doubt: number; alone: boolean; onDone: (done: AnswerDone) => void }) {
  const { busy, error, act } = useActing();
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const id = useId();
  useEffect(() => field.current!.focus(), []);
  function send(event: Event) {
    event.preventDefault();
    if (text.trim()) void act(async () => onDone(await answerInWords(doubt, { text: text.trim(), alone })));
  }
  return (
    <form class="in-words" onSubmit={send}>
      <div class="field">
        <label for={id}>Sua resposta</label>
        <input
          {...{ id }}
          ref={field}
          value={text}
          maxLength={1000}
          autocomplete="off"
          placeholder="Foi a faxina"
          aria-describedby={error ? `${id}-error` : undefined}
          onInput={(event) => setText(event.currentTarget.value)}
        />
      </div>
      <button type="submit" class="main" aria-disabled={busy || !text.trim()}>
        {busy ? "Lendo…" : "Enviar"}
      </button>
      {error && (
        <p id={`${id}-error`} class="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

interface MovimentosProps extends Pick<PageProps, "panel" | "onEdit" | "onSaving"> {
  yields: YieldsOf[];
  today: string;
  several: boolean; // contas: each says whose extrato it is on
  title: string;
  note?: string;
  those: Shown[];
}

const FEW = 3; // lines of money that went into an investment, or came back, that do not hide the rest

/** Some contas put what is left into an investment every night, and take it back in the morning. Those lines come last, and closed. */
function Movimentos({ title, note, those, ...lines }: MovimentosProps) {
  if (!those.length) return null;
  const invested = those.filter((one) => one.invested && one.came !== "corrected");
  const many = invested.length > FEW;
  const shown = many ? those.filter((one) => !invested.includes(one)) : those;
  return (
    <section>
      <h2>
        {title} <span class="note">{those.length.toLocaleString("pt-BR")}</span>
      </h2>
      {note && <p class="note">{note}</p>}
      {shown.length > 0 && <Lines {...lines} name={title} those={shown} />}
      {many && (
        <details class="invested">
          <summary>
            {inOnePiece(`${invested.length.toLocaleString("pt-BR")} aplicações e resgates`)}
            <span class="note"> Não contam como gasto nem como receita.</span>
          </summary>
          <Lines {...lines} name="Aplicações e resgates" those={invested} />
        </details>
      )}
    </section>
  );
}

interface LinesProps extends Omit<MovimentosProps, "title" | "note"> {
  name: string;
}

/** By the day of the bank. One that is a lançamento is the line of that, which opens. */
function Lines({ panel, today, several, yields, name, those, onEdit, onSaving }: LinesProps) {
  return (
    <ul class="entries" aria-label={name}>
      {those.flatMap(({ number, date, entry, saving, text, way, amount, was, conta, fatura, digits, parcela, follow, other }, n) => [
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
                <OnExtrato {...{ text, date, entry, today }} of={parcela} on={inFile(fatura, several ? conta : undefined)} card={digits} sum={yields.find((one) => one.entry === entry.number)} />
                {follow > 0 && (
                  <span class="other-side">
                    {inOnePiece(follow === 1 ? "A parcela seguinte também entrou, no mês dela." : `As ${follow} parcelas seguintes também entraram, uma por mês.`)}
                  </span>
                )}
                {other && (
                  <span class="other-side">
                    {inFile(other.fatura, other.conta)}: {other.text}
                    {other.date !== date && inOnePiece(`, em ${dayName(other.date, today)}`)}
                  </span>
                )}
              </>
            }
          />
        ) : saving ? (
          <SavingLine
            key={number}
            one={saving}
            onSaving={onSaving}
            under={
              <>
                {inFile(fatura, several ? conta : undefined)}: {text}
                {saving.date !== date && `. Vocês contaram no dia ${dayName(saving.date, today)}`}
              </>
            }
          />
        ) : (
          <li key={number} class="message entry">
            <div class="line">
              <div class="row">
                <What name={text || "Sem descrição"} rest={[several && conta, parcela && `parcela ${parcela}`, digits && `final ${digits}`].filter((one) => !!one)} />
                <Amount of={amount} way={way} says={way === "in" ? "entrou" : "saiu"} />
              </div>
            </div>
          </li>
        ),
      ])}
    </ul>
  );
}

interface OnExtratoProps {
  on: string; // "No extrato", or whose it is
  text: string;
  date: string;
  entry: Entry;
  today: string;
  of: string | null; // which parcela it is: "3/10"
  card: string | null; // the last digits of the one it was bought with
  sum?: YieldsOf;
}

/** What the bank has of a lançamento: a movimento, or the yields of a month. */
function OnExtrato({ on, text, date, entry, today, of, card, sum }: OnExtratoProps) {
  if (!sum || sum.count === 1) {
    return (
      <>
        {on}: {text}
        {card && inOnePiece(`, final ${card}`)}
        {entry.date !== date && `. ${of ? "Esta parcela" : "O lançamento"} é de ${dayName(entry.date, today)}`}
      </>
    );
  }
  const days = periodName({ kind: "dates", first: sum.first, last: sum.last }, today);
  return (
    <>
      Rendimentos: soma de {inOnePiece(movimentosOf(sum.count))}, {inOnePiece(days)}
      {sum.amount !== entry.amount && <>. No extrato, elas dão {money(sum.amount)}</>}
    </>
  );
}

const KINDS = { expense: "Gasto", income: "Receita", refund: "Estorno", transfer: "Transferência interna" };

/** What was told, and what the bank says. */
function Corrected({ was, entry, today }: { was: Was; entry: Entry; today: string }) {
  const pairs = [
    was.kind !== null && ["Tipo", KINDS[was.kind], KINDS[entry.kind]],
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
