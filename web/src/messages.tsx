import { useEffect, useState } from "preact/hooks";
import type { Chat } from "./chat";
import { withLinks } from "./links";
import { type Brief, brief, shorten } from "./quote";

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
  at: Date;
  quote: (Brief & { place: number }) | null;
  found: boolean; // the person just went to it
}

/** Everything in the conversa, one <li> each: the days, the mark of what is unread, and the items.
 * Another kind of item gets a component of its own next to Bubble. */
export function Messages({ chat, onReply }: { chat: Chat; onReply: (place: number) => void }) {
  const today = useToday();
  const me = chat.person;
  const quote = (place: number | null | undefined) =>
    place ? { place, ...brief(chat, place) } : null;
  const waiting = chat.inPast ? [] : chat.waiting; // they come after the newest
  const messages: Message[] = [
    ...chat.items.map((item) => ({
      // The same before and after it is sent, so that it stays the same element.
      key: item.key ? `${item.author?.id} ${item.key}` : String(item.id),
      place: item.id,
      mine: chat.mine(item),
      name: item.author?.name ?? "nheww",
      text: item.text,
      at: new Date(item.sent_at),
      quote: quote(item.quote),
      found: chat.goal?.place === item.id,
    })),
    ...waiting.map((message) => ({
      key: `${me.id} ${message.key}`,
      mine: true,
      name: me.name,
      text: message.text,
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
    const first = before?.name !== message.name;
    rows.push(
      <Bubble
        key={message.key}
        message={message}
        first={first}
        last={message.place === chat.items.at(-1)?.id}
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

interface BubbleProps {
  message: Message;
  first: boolean; // the one above is from someone else, so the name is said
  last: boolean;
  onQuote: (place: number) => void;
  onReply: (place: number) => void;
}

function Bubble({ message, first, last, onQuote, onReply }: BubbleProps) {
  const { place, mine, name, text, at, quote, found } = message;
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
        <span class="text">{withLinks(text)}</span>
        <span class="time">
          <time dateTime={at.toISOString()}>{clock.format(at)}</time>
          {place === undefined && (
            <svg role="img" aria-label="Esperando para enviar" viewBox="0 0 14 14">
              <path d="M7 1.2a5.8 5.8 0 1 0 0 11.6A5.8 5.8 0 0 0 7 1.2zM7 4v3.2l2 1.2" />
            </svg>
          )}
        </span>
      </div>
      {place !== undefined && (
        // Also the mark that shows behind the message while a finger slides it (gestures.ts).
        <button
          type="button"
          class="reply"
          tabIndex={last ? 0 : -1}
          aria-label={`Responder a ${mine ? "você" : name}: ${shorten(text, 60)}`}
          onClick={() => onReply(place)}
        >
          <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18">
            <path d="M8 4L3 9l5 5M3 9h8a6 6 0 0 1 6 6v1" />
          </svg>
        </button>
      )}
    </li>
  );
}
