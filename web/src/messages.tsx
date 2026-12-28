import { useEffect, useState } from "preact/hooks";
import type { Chat } from "./chat";
import { withLinks } from "./links";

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
}

/** Everything in the conversa, one <li> each: the days, the mark of what is unread, and the items.
 * Another kind of item gets a component of its own next to Bubble. */
export function Messages({ chat }: { chat: Chat }) {
  const today = useToday();
  const me = chat.person;
  const messages: Message[] = [
    ...chat.items.map((item) => ({
      // The same before and after it is sent, so that it stays the same element.
      key: item.key ? `${item.author?.id} ${item.key}` : String(item.id),
      place: item.id,
      mine: chat.mine(item),
      name: item.author?.name ?? "nheww",
      text: item.text,
      at: new Date(item.sent_at),
    })),
    ...chat.waiting.map((message) => ({
      key: `${me.id} ${message.key}`,
      mine: true,
      name: me.name,
      text: message.text,
      at: new Date(message.at),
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
    rows.push(<Bubble key={message.key} message={message} first={first} />);
    before = message;
  }
  return (
    <ul aria-label="Mensagens">
      {chat.more && <li class="older">Carregando mensagens mais antigas…</li>}
      {rows}
    </ul>
  );
}

/** `first`: the one above is from someone else, so the name is said. */
function Bubble({ message, first }: { message: Message; first: boolean }) {
  const { place, mine, name, text, at } = message;
  return (
    <li class={`message${mine ? " mine" : ""}${first ? " first" : ""}`} data-place={place}>
      <div class="bubble">
        {first && <strong class={mine ? "hidden" : name === "nheww" ? "nheww" : ""}>{name}</strong>}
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
    </li>
  );
}
