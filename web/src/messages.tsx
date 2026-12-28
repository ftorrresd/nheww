import { useEffect, useState } from "preact/hooks";
import type { Entry, Item } from "./api-types";
import { saysAudio, type Spoken, SpokenMark } from "./audio";
import { Merge } from "./categories";
import type { Chat } from "./chat";
import { Files, type Shown, waiting as notSent } from "./attachments";
import { Arrow, type Editable, EntryDetails, Exclusion } from "./entry";
import type { Waiting } from "./kept";
import { FixoOffer, PrevistoLine } from "./fixos";
import { openFaces, Reactions } from "./menu";
import { Answers, PendingLine, useFocusOnItem } from "./pending";
import { amountOf, type Brief, brief, DELETED, shorten, titleOf, withFiles } from "./quote";
import { inLine, Words } from "./tables";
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
  sending?: string; // the key of one that waits to be sent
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
  onOptions: (row: HTMLElement) => void; // of the item in this <li>
}

/** Everything in the conversa, one <li> each: the days, the mark of what is unread, and the items.
 * Another kind of item gets a component of its own next to Bubble and Line. */
export function Messages({ chat, onReply, onEdit, onOptions }: MessagesProps) {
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
      sending: message.key,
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
        <Line key={message.key} {...{ chat, message, last, onReply, onEdit, filled }} entry={message.entry} />,
      );
      continue;
    }
    if (message.item?.pending) {
      before = undefined;
      rows.push(<Asked key={message.key} {...{ chat, last, onReply }} item={message.item} />);
      continue;
    }
    if (message.item?.previsto) {
      before = undefined;
      rows.push(<Expected key={message.key} {...{ chat, last, onReply }} item={message.item} />);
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
        onOptions={onOptions}
      />,
    );
    before = message;
  }
  return (
    <ul aria-label="Mensagens" onKeyDown={alongButtons}>
      {chat.more && <li class="older">Carregando mensagens mais antigas…</li>}
      {rows}
      {chat.inPast && <li class="older">Carregando mensagens mais novas…</li>}
    </ul>
  );
}

export function audioOf({ files }: Waiting): Spoken | null {
  const seconds = files?.find(({ kind }) => kind === "voice")?.seconds;
  return seconds === undefined ? null : { seconds, state: "unsent" };
}

/** The pictures this page sent a moment ago are here already, and need not be fetched. */
function filesOf(chat: Chat, item: Item): Shown[] {
  const own = item.key && chat.mine(item) ? chat.own.get(item.key) : undefined;
  if (own?.length !== item.files.length) return item.files;
  return item.files.map((file, n) => ({ ...file, blob: own[n] }));
}

const BESIDE = ":is(.options, .react, .reply)";

/** Only the buttons of the last message are stops of the Tab key, or there would be three for every
 * message before the text field. The arrows go from one message to the next, and sideways from one
 * button to the other. */
function alongButtons(event: KeyboardEvent) {
  const button = (event.target as Element).closest<HTMLElement>(BESIDE);
  if (!button) return;
  const side = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  const way = { ArrowUp: -1, ArrowDown: 1 }[event.key];
  if (!side && !way) return;
  event.preventDefault();
  const row = button.closest(".message")!;
  if (side) {
    // As they are seen: beside one's own messages they are the other way round.
    const all = [...row.querySelectorAll<HTMLElement>(BESIDE)];
    const x = (one: HTMLElement) => one.getBoundingClientRect().left;
    all.sort((a, b) => x(a) - x(b));
    all[all.indexOf(button) + side]?.focus();
    return;
  }
  const rows = [...document.querySelectorAll(".message")].filter((one) => one.querySelector(BESIDE));
  const next = rows[rows.indexOf(row) + way!];
  // A lançamento has no menu button of its own, and one that waits to be sent has only that.
  const same = next?.querySelector<HTMLElement>(`.${button.classList[0]}`);
  (same ?? next?.querySelector<HTMLElement>(BESIDE))?.focus();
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
  const title = shorten(titleOf(pending), 60);
  return (
    <li
      class={`message entry pending${gone}${reacted(item)}${chat.goal?.place === item.id ? " found" : ""}`}
      data-place={item.id}
      tabIndex={-1}
    >
      <PendingLine {...{ chat, item, pending }} onReply={reply}>
        <Reactions chat={chat} item={item} />
      </PendingLine>
      <React to={`ao lançamento pendente ${title}`} {...{ chat, item, last }} />
      <Reply to={`ao lançamento pendente ${title}`} last={last} onReply={reply} />
    </li>
  );
}

/** What a fixo gives this month, until somebody confirms it: then it is the line of its lançamento. */
function Expected({ chat, item, last, onReply }: AskedProps) {
  const one = item.previsto!;
  const reply = () => onReply(item.id);
  const gone = one.state === "dismissed" ? " excluded" : "";
  return (
    <li
      class={`message entry pending${gone}${reacted(item)}${chat.goal?.place === item.id ? " found" : ""}`}
      data-place={item.id}
      tabIndex={-1}
    >
      <PrevistoLine one={one} today={chat.today || one.date}>
        <Reactions chat={chat} item={item} />
      </PrevistoLine>
      <React to={`ao previsto ${one.name}`} {...{ chat, item, last }} />
      <Reply to={`ao previsto ${one.name}`} last={last} onReply={reply} />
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
  onOptions: (row: HTMLElement) => void;
}

/** The pill of the reactions needs room under the item. */
const reacted = (item?: Item) => (item?.reactions.length ? " reacted" : "");

function Bubble({ chat, message, first, last, onQuote, onReply, onOptions }: BubbleProps) {
  const { place, item, mine, name, text, at, quote, found, files, audio, progress } = message;
  const kind = `message${mine ? " mine" : ""}${first ? " first" : ""}${reacted(item)}${found ? " found" : ""}`;
  const said = shorten(audio && !text ? saysAudio(audio) : withFiles(item ? inLine(item) : text, files), 60);
  if (item?.deleted) {
    return (
      <li class={`${kind} deleted`} data-place={place} tabIndex={-1}>
        <div class="bubble">
          {first && <strong class={mine ? "hidden" : ""}>{name}</strong>}
          <span class="text">{DELETED}</span>
          <span class="time">
            <time dateTime={at.toISOString()}>{clock.format(at)}</time>
          </span>
        </div>
      </li>
    );
  }
  return (
    <li class={kind} data-place={place} data-sending={message.sending} tabIndex={-1}>
      <div class="bubble">
        {first && <strong class={mine ? "hidden" : name === "nheww" ? "nheww" : ""}>{name}</strong>}
        {quote && (
          <button type="button" class={`quote${quote.entry ? " is-entry" : ""}`} onClick={() => onQuote(quote.place)}>
            <span class="hidden">Em resposta a </span>
            <b>{quote.name}</b> <span class="said">{quote.text}</span>
          </button>
        )}
        {files.length > 0 && <Files files={files} whose={mine ? "sua" : `de ${name}`} />}
        {audio && <SpokenMark audio={audio} />}
        {(text || !(files.length || audio)) && <Words item={item ?? { text, blocks: [], author: chat.person }} />}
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
        {item?.fixo && <FixoOffer item={item} what={item.fixo} />}
        {item && <Reactions chat={chat} item={item} />}
        <Options
          of={`${mine ? "da sua mensagem" : `da mensagem de ${name}`}: ${said}`}
          {...{ last, onOptions }}
        />
      </div>
      {item && (
        <React
          to={`${mine ? "à sua mensagem" : `à mensagem de ${name}`}: ${said}`}
          {...{ chat, item, last }}
        />
      )}
      {place !== undefined && (
        <Reply to={`a ${mine ? "você" : name}: ${said}`} last={last} onReply={() => onReply(place)} />
      )}
    </li>
  );
}

interface LineProps {
  chat?: Chat;
  message?: Pick<Message, "place" | "found" | "item">; // where it is in the conversa; the Painel has none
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
  const { chat } = props;
  const { place, found, item } = message ?? {};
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
  const state = `message entry${excluded ? " excluded" : ""}${coming ? " ahead" : ""}${reacted(item)}${found ? " found" : ""}${filled ? " filled" : ""}`;
  return (
    <li class={state} data-place={place} tabIndex={-1}>
      <div class="line">
        {item?.by && (
          <p class="by">{item.by.id === chat?.person.id ? "Você" : item.by.name} adicionou</p>
        )}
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
          <Arrow />
        </button>
        {open ? (
          <EntryDetails entry={entry} onEdit={() => onEdit(entry)} />
        ) : (
          done === "a excluir" && <Exclusion entry={entry} />
        )}
        {chat && item && <Reactions chat={chat} item={item} />}
      </div>
      {chat && item && (
        <React
          to={`ao lançamento ${shorten(counterparty, 60)}, ${amountOf(entry)}`}
          {...{ chat, item, last }}
        />
      )}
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

/** The arrow of a message, to its menu. For the mouse, the keyboard and a screen reader. A finger
 * holds the message instead. */
function Options({ of, last, onOptions }: { of: string; last: boolean; onOptions: (row: HTMLElement) => void }) {
  return (
    <button
      type="button"
      class="options"
      tabIndex={last ? 0 : -1}
      aria-label={`Opções ${of}`}
      aria-haspopup="dialog"
      onClick={(event) => onOptions(event.currentTarget.closest<HTMLElement>(".message")!)}
    >
      <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18">
        <path d="M5 8l5 5 5-5" />
      </svg>
    </button>
  );
}

interface ReactProps {
  to: string;
  chat: Chat;
  item: Item;
  last: boolean;
}

/** The face beside an item, to the reactions alone. A finger holds the item instead. */
function React({ to, chat, item, last }: ReactProps) {
  return (
    <button
      type="button"
      class="react"
      tabIndex={last ? 0 : -1}
      aria-label={`Reagir ${to}`}
      aria-haspopup="dialog"
      onClick={(event) => openFaces(chat, item, event.currentTarget)}
    >
      <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18">
        <circle cx="10" cy="10" r="8" />
        <path d="M7.2 7.6v.6M12.8 7.6v.6M6.4 12a4.4 4.4 0 0 0 7.2 0" />
      </svg>
    </button>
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
