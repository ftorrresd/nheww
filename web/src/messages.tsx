import { useEffect, useState } from "preact/hooks";
import type { Entry, Item } from "./api-types";
import { saysAudio, type Spoken, SpokenMark } from "./audio";
import { Merge } from "./categories";
import type { Chat } from "./chat";
import { Files, type Shown, waiting as notSent } from "./attachments";
import { type Editable, EntryDetails, Exclusion } from "./entry";
import type { Waiting } from "./kept";
import { withLinks } from "./links";
import { Answers, PendingLine, useFocusOnItem } from "./pending";
import { amountOf, type Brief, brief, shorten, titleOf, withFiles } from "./quote";
import { Ticks } from "./ticks";

const clock = new Intl.DateTimeFormat("pt-BR", { hour: "2-digit", minute: "2-digit" });
const date = new Intl.DateTimeFormat("pt-BR", { day: "numeric", month: "long" });
const dateOfAnotherYear = new Intl.DateTimeFormat("pt-BR", { dateStyle: "long" });

/** The day it is, also after midnight on a page that stays open. */
function useToday(): Date {
  const midnight = () => new Date().setHours(0, 0, 0, 0);
  const [today, setToday] = useState(midnight);
  useEffect(() => {
    const timer = setInterval(() => setToday(midnight()), 30_000);
    return () => clearInterval(timer);
  }, []);
  return new Date(today);
}

function dayName(day: Date, today: Date): string {
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (day.toDateString() === today.toDateString()) return "Hoje";
  if (day.toDateString() === yesterday.toDateString()) return "Ontem";
  return (day.getFullYear() === today.getFullYear() ? date : dateOfAnotherYear).format(day);
}

interface Message {
  key: string;
  place?: number; // in the conversa; not yet, while it waits to be sent
  mine: boolean;
  name: string;
  text: string;
  item?: Item; // likewise
  entry: Entry | null; // the line of a lançamento, which has no text
  files: Shown[];
  audio?: Spoken | null; // it was spoken, and `text` is what was understood
  progress?: number; // of sending them, from 0 to 1
  at: Date;
  quote: (Brief & { place: number }) | null;
  found: boolean; // the person just went to it
}

interface MessagesProps {
  chat: Chat;
  onReply: (place: number) => void;
  onEdit: (what: Editable) => void; // of a lançamento
}

/** Everything in the conversa, one <li> each: the days, the mark of what is unread, and the items.
 * Another kind of item gets a component of its own next to Bubble and Line. */
export function Messages({ chat, onReply, onEdit }: MessagesProps) {
  const today = useToday();
  useFocusOnItem();
  const me = chat.person;
  const quote = (place: number | null | undefined) =>
    place ? { place, ...brief(chat, place) } : null;
  const waiting = chat.inPast ? [] : chat.waiting; // they come after the newest
  const messages: Message[] = [
    ...chat.items.map((item) => ({
      // The same before and after it is sent, so that it stays the same element.
      key: item.key ? `${item.author?.id} ${item.key}` : String(item.id),
      place: item.id,
      item,
      mine: chat.mine(item),
      name: item.author?.name ?? "nheww",
      text: item.text,
      entry: item.entry,
      files: filesOf(chat, item),
      audio: item.audio,
      at: new Date(item.sent_at),
      quote: quote(item.quote),
      found: chat.goal?.place === item.id,
    })),
    ...waiting.map((message) => ({
      key: `${me.id} ${message.key}`,
      mine: true,
      name: me.name,
      text: message.text,
      entry: null,
      files: (message.files ?? []).filter(({ kind }) => kind !== "voice").map(notSent),
      audio: audioOf(message),
      progress: chat.progress.get(message.key),
      at: new Date(message.at),
      quote: quote(message.reply_to),
      found: false,
    })),
  ];
  const rows = [];
  let before: Message | undefined; // the one right above, with nothing in between
  let day = "";
  for (const message of messages) {
    if (message.at.toDateString() !== day) {
      day = message.at.toDateString();
      before = undefined;
      rows.push(
        <li key={`day ${message.key}`} class="day">
          <span>{dayName(message.at, today)}</span>
        </li>,
      );
    }
    if (message.place !== undefined && message.place === chat.mark) {
      before = undefined;
      rows.push(
        <li key="unread" class="unread">
          <span>Mensagens não lidas</span>
        </li>,
      );
    }
    const last = message.place === chat.items.at(-1)?.id;
    if (message.entry) {
      before = undefined;
      const filled = chat.filled.has(message.place!);
      rows.push(
        <Line key={message.key} {...{ message, last, onReply, onEdit, filled }} entry={message.entry} />,
      );
      continue;
    }
    if (message.item?.pending) {
      before = undefined;
      rows.push(<Asked key={message.key} {...{ chat, last, onReply }} item={message.item} />);
      continue;
    }
    const first = before?.name !== message.name;
    rows.push(
      <Bubble
        key={message.key}
        chat={chat}
        message={message}
        first={first}
        last={last}
        onQuote={(place) => void chat.show(place)}
        onReply={onReply}
      />,
    );
    before = message;
  }
  return (
    <ul aria-label="Mensagens" onKeyDown={alongReplies}>
      {chat.more && <li class="older">Carregando mensagens mais antigas…</li>}
      {rows}
      {chat.inPast && <li class="older">Carregando mensagens mais novas…</li>}
    </ul>
  );
}

function audioOf({ files }: Waiting): Spoken | null {
  const seconds = files?.find(({ kind }) => kind === "voice")?.seconds;
  return seconds === undefined ? null : { seconds, state: "unsent" };
}

/** The pictures this page sent a moment ago are here already, and need not be fetched. */
function filesOf(chat: Chat, item: Item): Shown[] {
  const own = item.key && chat.mine(item) ? chat.own.get(item.key) : undefined;
  if (own?.length !== item.files.length) return item.files;
  return item.files.map((file, n) => ({ ...file, blob: own[n] }));
}

/** Only the reply button of the last message is a stop of the Tab key, or there would be one for
 * every message before the text field. The arrows go from one to the next. */
function alongReplies(event: KeyboardEvent) {
  const button = (event.target as Element).closest(".reply");
  const way = { ArrowUp: -1, ArrowDown: 1 }[event.key];
  if (!button || !way) return;
  const all = [...document.querySelectorAll<HTMLElement>(".message .reply")];
  event.preventDefault();
  all[all.indexOf(button as HTMLElement) + way]?.focus();
}

interface AskedProps {
  chat: Chat;
  item: Item;
  last: boolean;
  onReply: (place: number) => void;
}

/** A lançamento that waits for a detail, or that was given up. */
function Asked({ chat, item, last, onReply }: AskedProps) {
  const pending = item.pending!;
  const gone = pending.discarded_by ? " excluded" : "";
  const reply = () => onReply(item.id);
  return (
    <li
      class={`message entry pending${gone}${chat.goal?.place === item.id ? " found" : ""}`}
      data-place={item.id}
      tabIndex={-1}
    >
      <PendingLine {...{ chat, item, pending }} onReply={reply} />
      <Reply
        to={`ao lançamento pendente ${shorten(titleOf(pending), 60)}`}
        last={last}
        onReply={reply}
      />
    </li>
  );
}

interface BubbleProps {
  chat: Chat;
  message: Message;
  first: boolean; // the one above is from someone else, so the name is said
  last: boolean;
  onQuote: (place: number) => void;
  onReply: (place: number) => void;
}

function Bubble({ chat, message, first, last, onQuote, onReply }: BubbleProps) {
  const { place, item, mine, name, text, at, quote, found, files, audio, progress } = message;
  const kind = `message${mine ? " mine" : ""}${first ? " first" : ""}${found ? " found" : ""}`;
  return (
    <li class={kind} data-place={place} tabIndex={-1}>
      <div class="bubble">
        {first && <strong class={mine ? "hidden" : name === "nheww" ? "nheww" : ""}>{name}</strong>}
        {quote && (
          <button type="button" class="quote" onClick={() => onQuote(quote.place)}>
            <span class="hidden">Em resposta a </span>
            <b>{quote.name}</b> <span class="said">{quote.text}</span>
          </button>
        )}
        {files.length > 0 && <Files files={files} whose={mine ? "sua" : `de ${name}`} />}
        {audio && <SpokenMark audio={audio} />}
        {(text || !(files.length || audio)) && <span class="text">{withLinks(text)}</span>}
        <span class="time">
          <time dateTime={at.toISOString()}>{clock.format(at)}</time>
          {progress !== undefined && (
            <progress value={progress} aria-label="Enviando" title="Enviando" />
          )}
          {mine && progress === undefined && (
            <Ticks tick={place === undefined ? "waiting" : chat.tick(place)} />
          )}
        </span>
        {item?.question && <Answers {...{ chat, item }} question={item.question} />}
        {item?.merge && <Merge offer={item.merge} />}
      </div>
      {place !== undefined && (
        <Reply
          to={`a ${mine ? "você" : name}: ${shorten(audio && !text ? saysAudio(audio) : withFiles(text, files), 60)}`}
          last={last}
          onReply={() => onReply(place)}
        />
      )}
    </li>
  );
}

interface LineProps {
  message?: Pick<Message, "place" | "found">; // where it is in the conversa; the Painel has none
  entry: Entry;
  filled?: boolean; // it was pending until this moment
  last?: boolean;
  onReply?: (place: number) => void;
  onEdit: (what: Editable) => void;
  onOpen?: (number: number) => void;
}

/** A lançamento: one line, which opens to show the rest of it. */
export function Line(props: LineProps) {
  const { message, entry, filled = false, last = false, onReply, onEdit, onOpen } = props;
  const { place, found } = message ?? {};
  const [open, setOpen] = useState(false);
  const { kind, amount, counterparty, category, method, excluded, edited, done } = entry;
  // In the conversa a hollow coin is one that waits for a detail.
  const coming = !message && entry.coming && !excluded;
  const came = kind === "income" || kind === "refund";
  const later = came ? "a receber" : "a vencer";
  const told = done === "restaurado" ? done : (edited || done === "atualizado") && "atualizado";
  const meta = [
    kind === "transfer" && "Transferência",
    kind === "refund" && "Estorno",
    category,
    method,
    coming && later,
    excluded ? "excluído" : told,
  ];
  const toggle = () => {
    if (!open) onOpen?.(entry.number);
    setOpen(!open);
  };
  const state = `message entry${excluded ? " excluded" : ""}${coming ? " ahead" : ""}${found ? " found" : ""}${filled ? " filled" : ""}`;
  return (
    <li class={state} data-place={place} tabIndex={-1}>
      <div class="line">
        <button type="button" aria-expanded={open} onClick={toggle}>
          <span class="coin" role="img" aria-label={excluded ? "Excluído" : coming ? "Ainda não chegou" : "Registrado"} />
          <span>
            <b>{counterparty}</b> <span class="meta">{meta.filter(Boolean).join(", ")}</span>
          </span>
          <span class="amount">
            <span class="hidden">
              {kind === "income" ? "recebido, R$ " : kind === "refund" ? "devolvido, R$ " : "R$ "}
            </span>
            {came && <span aria-hidden="true">+</span>}
            {amount}
          </span>
        </button>
        {open ? (
          <EntryDetails entry={entry} onEdit={() => onEdit(entry)} />
        ) : (
          done === "a excluir" && <Exclusion entry={entry} />
        )}
      </div>
      {onReply && (
        <Reply
          to={`ao lançamento ${shorten(counterparty, 60)}, ${amountOf(entry)}`}
          last={last}
          onReply={() => onReply(place!)}
        />
      )}
    </li>
  );
}

/** Also the mark that shows behind the message while a finger slides it (gestures.ts). */
function Reply({ to, last, onReply }: { to: string; last: boolean; onReply: () => void }) {
  return (
    <button
      type="button"
      class="reply"
      tabIndex={last ? 0 : -1}
      aria-label={`Responder ${to}`}
      onClick={onReply}
    >
      <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18">
        <path d="M8 4L3 9l5 5M3 9h8a6 6 0 0 1 6 6v1" />
      </svg>
    </button>
  );
}
