// What nheww asks: the line of a lançamento that cannot be recorded yet, which waits for an answer
// for as long as it takes, and the ready answers under any question.
import type { ComponentChildren } from "preact";
import { useLayoutEffect, useState } from "preact/hooks";
import type { Item, Pending, Question } from "./api-types";
import type { Chat } from "./chat";
import { Arrow, roles } from "./entry";
import { Kind } from "./kind";
import { inOnePiece } from "./links";
import { Meta } from "./meta";
import { fullDay } from "./periods";
import { otherDay, shorten, titleOf } from "./quote";

/** A tap on an answer leaves nothing under the finger, and the line becomes another one when it is
 * recorded. Whoever moves with a keyboard or a screen reader stays on that item. */
export function useFocusOnItem() {
  const item = document.activeElement?.closest<HTMLElement>("[data-place]");
  useLayoutEffect(() => {
    if (!item || document.activeElement !== document.body) return;
    const now = document.querySelector(`[data-place="${item.dataset.place}"]`);
    const button = now?.querySelector<HTMLElement>("button:not(.reply, .react, .options, .reactions)") ?? now;
    (button as HTMLElement | null)?.focus({ preventScroll: true });
  });
}

interface AnswersProps {
  chat: Chat;
  item: Item;
  question: Question;
  onReply?: () => void; // to answer something else, in words
}

/** The ready answers to a question. Whoever of the casa taps first answers it. */
export function Answers({ chat, item, question, onReply }: AnswersProps) {
  const tapped = chat.taps.find((tap) => tap.place === item.id);
  if (tapped) {
    const answer = tapped.option === null ? null : question.options[tapped.option];
    return (
      <p class="answered">
        {answer ? `Você respondeu: ${answer}` : "Você descartou"}
        {!chat.connected && ". Vai quando a conexão voltar."}
      </p>
    );
  }
  if (!question.waits) {
    // Under a question that is no line, what was written is right there to be read.
    const ready = question.answer !== null && question.options.includes(question.answer);
    if (!question.answer || !(ready || item.pending)) return null;
    const who = question.by === chat.person.name ? "Você" : (question.by ?? "Alguém");
    return <p class="answered">{`${who} respondeu: ${shorten(question.answer, 80)}`}</p>;
  }
  if (!question.options.length && !onReply) return null;
  return (
    <div class="answers" role="group" aria-label="Respostas">
      {question.options.map(
        (option, number) =>
          // Two categorias that were offered may have become one since.
          question.options.indexOf(option) === number && (
            <button
              key={option}
              type="button"
              onClick={() => chat.choose(item, question.id, number)}
            >
              {option}
            </button>
          ),
      )}
      {onReply && (
        <button type="button" class={question.options.length ? "bare" : ""} onClick={onReply}>
          {question.options.length ? "Outra resposta" : "Responder"}
        </button>
      )}
    </div>
  );
}

interface PendingLineProps {
  chat: Chat;
  item: Item;
  pending: Pending;
  onReply: () => void;
  children: ComponentChildren; // what every item has: its reactions
}

/** The line of a pending lançamento: it is no entry of the ledger, and says so. */
export function PendingLine({ chat, item, pending, onReply, children }: PendingLineProps) {
  const [open, setOpen] = useState(false);
  const { kind, amount, category, description, method, person, discarded_by: by } = pending;
  const { question } = item;
  const waits = question?.waits && !chat.taps.some((tap) => tap.place === item.id);
  const came = kind === "income" || kind === "refund";
  const state = by ? `Descartado por ${by}` : "Ainda não registrado";
  const day = otherDay(item, chat.day);
  const begins = !day && kind !== "refund";
  const details = [
    ["Descrição", description],
    ["Data", pending.date ? fullDay(pending.date) : "Falta informar"],
    ["Categoria", category ?? "Falta informar"],
    ["Pagamento", method ?? "Não informado"],
    [roles(kind).person, person ?? "Não informado"],
  ].filter(([, value]) => value);
  return (
    <div class="line">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Kind of={kind} hollow is={by ? "Descartado" : "Falta uma informação"} />
        <span class="what">
          <b>{titleOf(pending)}</b>{" "}
          <Meta
            day={day}
            rest={[kind === "refund" && "Estorno", begins ? state : state[0]!.toLowerCase() + state.slice(1)]}
          />
        </span>
        {amount && (
          <span class="amount">
            <span class="hidden">{came ? "a receber, R$ " : "R$ "}</span>
            {came && <span aria-hidden="true">+</span>}
            {amount}
          </span>
        )}
        <Arrow />
      </button>
      {question && (
        <div class="asks">
          <p>{inOnePiece(item.text)}</p>
          <Answers {...{ chat, item, question, onReply }} />
        </div>
      )}
      {open && (
        <div class="details">
          <dl>
            {details.map(([name, value]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      {open && waits && (
        <div class="asks">
          <button type="button" class="danger" onClick={() => chat.choose(item, question.id, null)}>
            Descartar
          </button>
        </div>
      )}
      {children}
    </div>
  );
}
