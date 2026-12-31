import type { ComponentChildren } from "preact";
import { useRef, useState } from "preact/hooks";
import { Amount, wayOf } from "./amount";
import type { Entry, ExtratoRead, Item, Opens } from "./api-types";
import { saysAudio, type Spoken, SpokenMark } from "./audio";
import { Merge } from "./categories";
import type { Chat } from "./chat";
import { ConferenciaItem } from "./conferencias";
import { dayOf, hourOf, really, useMidnight } from "./clock";
import { Files, type Shown, waiting as notSent } from "./attachments";
import { Arrow, type Editable, EntryDetails, Exclusion } from "./entry";
import { Icon } from "./icons";
import type { Waiting } from "./kept";
import { Kind } from "./kind";
import { inOnePiece } from "./links";
import { Avatar, Star } from "./logo";
import { FixoOffer, PrevistoLine } from "./fixos";
import { openFaces, Reactions } from "./menu";
import { type Moving, movementOf, SavingLine } from "./metas";
import { What } from "./meta";
import { Opener } from "./opening";
import { dayName, daySaid } from "./periods";
import { Answers, PendingLine, useFocusOnItem } from "./pending";
import { amountOf, type Brief, brief, DELETED, lookOf, otherDay, shorten, titleOf, withFiles } from "./quote";
import { inLine, Words } from "./tables";
import { placeToDownload } from "./search";
import { Ticks } from "./ticks";

/** Of the messages under it. */
function dayTitle(day: string, today: string): string {
  const said = daySaid(day, today);
  return said === "hoje" ? "Hoje" : said === "ontem" ? "Ontem" : dayName(day, today);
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
  onSaving: (what: Moving) => void; // of the money of a meta
  onOptions: (row: HTMLElement) => void; // of the item in this <li>
  onRegister: (what: ExtratoRead) => void; // the conta or the cartão of an extrato
  onOpen: (what: Opens) => void; // the form of what a line is about
}

/** Everything in the conversa, one <li> each: the days, the mark of what is unread, and the items.
 * Another kind of item gets a component of its own next to Bubble and Line. */
export function Messages({ chat, onReply, onEdit, onSaving, onOptions, onRegister, onOpen }: MessagesProps) {
  useMidnight();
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
      at: new Date(really(message.at)),
      quote: quote(message.reply_to),
      found: false,
    })),
  ];
  const rows = [];
  let before: Message | undefined; // the message right above, with nothing in between
  let above: Message | undefined; // the item right above, whatever it is, on the same day
  let day = "";
  for (const [n, message] of messages.entries()) {
    const next = messages[n + 1];
    if (dayOf(message.at) !== day) {
      day = dayOf(message.at);
      before = above = undefined;
      rows.push(
        <li key={`day ${message.key}`} class="day">
          <span>{dayTitle(day, chat.day)}</span>
        </li>,
      );
    }
    if (message.place !== undefined && message.place === chat.mark) {
      before = above = undefined;
      rows.push(
        <li key="unread" class="unread">
          <span>Mensagens não lidas</span>
        </li>,
      );
    }
    const last = message.place === chat.items.at(-1)?.id;
    const near = before?.name === message.name || cameFrom(message, above);
    const [joined, joins] = [oneReceipt(above, message), oneReceipt(message, next) && next!.place !== chat.mark];
    const look = `${joined ? " joined" : ""}${joins ? " joins" : ""}`;
    above = message;
    if (message.entry) {
      before = undefined;
      const filled = chat.filled.has(message.place!);
      rows.push(
        <Line key={message.key} {...{ chat, message, near, last, look, onReply, onEdit, filled }} entry={message.entry}>
          {!(joined && titled(above!) === titled(message)) && titled(message, joins && titled(message) === titled(next!))}
        </Line>,
      );
      continue;
    }
    if (message.item?.pending) {
      before = undefined;
      rows.push(<Asked key={message.key} {...{ chat, near, last, onReply }} item={message.item} />);
      continue;
    }
    if (message.item?.previsto) {
      before = undefined;
      rows.push(<Expected key={message.key} {...{ chat, near, last, onReply }} item={message.item} />);
      continue;
    }
    if (message.item?.saving) {
      before = undefined;
      rows.push(<Moved key={message.key} {...{ chat, near, last, look, onReply, onSaving }} item={message.item} />);
      continue;
    }
    const first = before?.name !== message.name;
    const ends = next?.name !== message.name || !!next.entry || dayOf(next.at) !== day || next.place === chat.mark;
    rows.push(
      <Bubble
        key={message.key}
        chat={chat}
        message={message}
        first={first}
        ends={ends}
        near={near}
        last={last}
        onQuote={(place) => void chat.show(place)}
        onReply={onReply}
        onOptions={onOptions}
        onRegister={onRegister}
        onOpen={onOpen}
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

/** Is it what nheww made of the message above it, or of the one that the item above it came from too?
 * What came from none (added by hand, expected on this day) stands by itself. */
const cameFrom = ({ item }: Message, above: Message | undefined) =>
  !!item && !item.author && !item.by && !item.previsto && above?.item?.message_at === item.message_at;

/** Two that nheww registered from the same message are in one receipt. */
const oneReceipt = (one: Message | undefined, next: Message | undefined) =>
  !!one && !!next && counts(one) && counts(next) && cameFrom(next, one) && !one.item?.reactions.length;
const counts = ({ entry, item }: Message) => !!(entry ? !entry.excluded : item?.saving && !item.saving.excluded);

const DONE: Record<Entry["kind"], [one: string, several: string]> = {
  expense: ["Gasto registrado", "Gastos registrados"],
  income: ["Receita registrada", "Receitas registradas"],
  transfer: ["Transferência interna registrada", "Transferências internas registradas"],
  refund: ["Estorno registrado", "Estornos registrados"],
};

/** What is over a receipt, or over the first of several. */
function titled({ entry }: Message, several = false): string {
  if (!entry) return "";
  return entry.excluded ? "Excluído" : DONE[entry.kind][several ? 1 : 0];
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
  near: boolean; // it belongs with what is above it
  last: boolean;
  onReply: (place: number) => void;
}

/** A lançamento that waits for a detail, or that was given up. */
function Asked({ chat, item, near, last, onReply }: AskedProps) {
  const pending = item.pending!;
  const gone = pending.discarded_by ? " excluded" : "";
  const reply = () => onReply(item.id);
  const title = shorten(titleOf(pending), 60);
  return (
    <li
      class={`message entry pending${gone}${room(item, near)}${chat.goal?.place === item.id ? " found" : ""}`}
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
function Expected({ chat, item, near, last, onReply }: AskedProps) {
  const one = item.previsto!;
  const reply = () => onReply(item.id);
  const gone = one.state === "dismissed" ? " excluded" : "";
  return (
    <li
      class={`message entry pending${gone}${room(item, near)}${chat.goal?.place === item.id ? " found" : ""}`}
      data-place={item.id}
      tabIndex={-1}
    >
      <PrevistoLine one={one} today={chat.day}>
        <Reactions chat={chat} item={item} />
      </PrevistoLine>
      <React to={`ao previsto ${one.name}`} {...{ chat, item, last }} />
      <Reply to={`ao previsto ${one.name}`} last={last} onReply={reply} />
    </li>
  );
}

/** Money put into a meta, or taken out of it. */
function Moved({ chat, item, near, last, look, onReply, onSaving }: AskedProps & Pick<MessagesProps, "onSaving"> & { look: string }) {
  const one = item.saving!;
  const reply = () => onReply(item.id);
  return (
    <SavingLine
      one={one}
      by={item.by && (item.by.id === chat.person.id ? "Você" : item.by.name)}
      day={one.date === dayOf(item.message_at) ? null : daySaid(one.date, chat.day)}
      look={`${look}${room(item, near)}${chat.goal?.place === item.id ? " found" : ""}`}
      place={item.id}
      onSaving={onSaving}
      reactions={<Reactions chat={chat} item={item} />}
    >
      <React to={`ao ${movementOf(one)}`} {...{ chat, item, last }} />
      <Reply to={`ao ${movementOf(one)}`} last={last} onReply={reply} />
    </SavingLine>
  );
}

interface BubbleProps {
  chat: Chat;
  message: Message;
  first: boolean; // the one above is from someone else, so the name is said
  ends: boolean; // and so is the one below
  near: boolean;
  last: boolean;
  onQuote: (place: number) => void;
  onReply: (place: number) => void;
  onOptions: (row: HTMLElement) => void;
  onRegister: MessagesProps["onRegister"];
  onOpen: MessagesProps["onOpen"];
}

/** What the room around an item depends on: the pill of its reactions, and whether it belongs with
 * what is above it. */
const room = (item: Item | undefined, near: boolean) =>
  `${item?.reactions.length ? " reacted" : ""}${near ? " near" : ""}`;

function Bubble({ chat, message, first, ends, near, last, onQuote, onReply, onOptions, onRegister, onOpen }: BubbleProps) {
  const { place, item, mine, name: who, text, at, quote, found, files, audio, progress } = message;
  const isNheww = who === "nheww";
  const kind = `message ${mine ? "mine" : isNheww ? "nheww" : "others"}${room(item, near)}${found ? " found" : ""}`;
  const said = shorten(audio && !text ? saysAudio(audio) : withFiles(item ? inLine(item) : text, files), 60);
  const time = <time dateTime={at.toISOString()}>{hourOf(at)}</time>;
  // nheww's name is over every answer: there is no bubble that would tell where one begins.
  // Of the others it is seen in the first of several, and heard with each.
  const name = isNheww ? (
    <span class="who">
      <Star />
      {who}
      <span class="time">{time}</span>
    </span>
  ) : (
    <span class={`who${mine || !first ? " hidden" : ""}`}>{who}</span>
  );
  const face = !mine && !isNheww && ends && item?.author && <Avatar of={item.author} />;
  if (item?.deleted) {
    return (
      <li class={`${kind} deleted`} data-place={place} tabIndex={-1}>
        {face}
        <div class="bubble">
          {name}
          <span class="text">{DELETED}</span>
          <span class="time">{time}</span>
        </div>
      </li>
    );
  }
  return (
    <li class={kind} data-place={place} data-sending={message.sending} tabIndex={-1}>
      {isNheww ? name : face}
      <div class="bubble">
        {!isNheww && name}
        {quote && (
          <button type="button" class={`quote${lookOf(quote)}`} onClick={() => onQuote(quote.place)}>
            <span class="hidden">Em resposta a </span>
            <b>{quote.name}</b> <span class="said">{inOnePiece(quote.text)}</span>
          </button>
        )}
        {files.length > 0 && <Files files={files} whose={mine ? "sua" : `de ${who}`} />}
        {audio && <SpokenMark audio={audio} />}
        {item?.conferencia && <ConferenciaItem one={item.conferencia} today={chat.day} onReply={() => onReply(item.id)} onRegister={onRegister} />}
        {(text || !(files.length || audio)) && !item?.conferencia && <Words item={item ?? { text, blocks: [], author: chat.person }} />}
        {!isNheww && <span class="time">
          {time}
          {progress !== undefined && (
            <progress value={progress} aria-label="Enviando" title="Enviando" />
          )}
          {mine && progress === undefined && (
            <Ticks tick={place === undefined ? "waiting" : chat.tick(place)} />
          )}
        </span>}
        {item?.question && <Answers {...{ chat, item }} question={item.question} />}
        {item?.merge && <Merge offer={item.merge} />}
        {item?.fixo && <FixoOffer item={item} what={item.fixo} />}
        {item?.opens && <Opener what={item.opens} onOpen={onOpen} />}
        {item?.download && (
          <div class="answers">
            <a class="main" href={placeToDownload(item.download)} aria-label="Baixar lançamentos">
              Baixar
            </a>
          </div>
        )}
        {item && <Reactions chat={chat} item={item} />}
        <Options
          of={`${mine ? "da sua mensagem" : `da mensagem de ${who}`}: ${said}`}
          {...{ last, onOptions }}
        />
      </div>
      {item && (
        <React
          to={`${mine ? "à sua mensagem" : `à mensagem de ${who}`}: ${said}`}
          {...{ chat, item, last }}
        />
      )}
      {place !== undefined && (
        <Reply to={`a ${mine ? "você" : who}: ${said}`} last={last} onReply={() => onReply(place)} />
      )}
    </li>
  );
}

interface LineProps {
  chat?: Chat;
  message?: Pick<Message, "place" | "found" | "item">; // where it is in the conversa; the Painel has none
  entry: Entry;
  near?: boolean;
  filled?: boolean; // it was pending until this moment
  last?: boolean;
  look?: string; // is it in one receipt with the one above, or below?
  children?: ComponentChildren; // what is over it
  under?: ComponentChildren; // what the bank says of it
  after?: ComponentChildren; // what can be done with it here
  onReply?: (place: number) => void;
  onEdit: (what: Editable) => void;
  onOpen?: (number: number) => void;
}

/** A lançamento: one line, which opens to show the rest of it. */
export function Line(props: LineProps) {
  const { message, entry, near = false, filled = false, last = false, look = "" } = props;
  const { chat, onReply, onEdit, onOpen, children, under, after } = props;
  const { place, found, item } = message ?? {};
  const [open, setOpen] = useState(false);
  const row = useRef<HTMLDivElement>(null);
  const { kind, amount, counterparty, categories, category, method, excluded, edited, done } = entry;
  // In the conversa what is hollow waits for a detail, or for somebody to confirm it.
  const coming = !message && entry.coming && !excluded;
  const later = wayOf(kind) === "in" ? "a receber" : "a vencer";
  const told = done === "restaurado" ? done : (edited || done === "atualizado") && "atualizado";
  // First, so that it is next to the name on any screen. The Painel lists them under their days.
  const day = chat && item && otherDay(item, chat.day);
  const meta = [
    kind === "transfer" && "Transferência interna",
    kind === "refund" && "Estorno",
    category,
    method,
    !!message && entry.person,
    coming && later,
    excluded ? !message && "excluído" : told,
  ];
  // The newest thing in the conversa can be corrected at once; and what somebody is at does not go from under them.
  const was = useRef(false);
  const offered = !!message && !excluded && (last || (was.current && !!row.current?.contains(document.activeElement)));
  was.current = offered;
  const toggle = () => {
    if (!open) onOpen?.(entry.number);
    setOpen(!open);
  };
  const state = `message entry${excluded ? " excluded" : ""}${coming ? " ahead" : ""}${look}${room(item, near)}${found ? " found" : ""}${filled ? " filled" : ""}`;
  return (
    <li class={state} data-place={place} tabIndex={-1}>
      <div class="line" ref={row}>
        {(children || item?.by) && (
          <p class="happened">
            {children && <b>{children}</b>}{" "}
            {item?.by && <span class="by">{item.by.id === chat?.person.id ? "Você" : item.by.name} adicionou</span>}
          </p>
        )}
        <button type="button" aria-expanded={open} onClick={toggle}>
          <Kind
            of={kind}
            category={categories[0]}
            state={excluded ? "out" : coming ? "ahead" : false}
            is={excluded ? "Excluído" : coming ? "Ainda não chegou" : "Registrado"}
          />
          <What name={counterparty} day={day} rest={meta} />
          <Amount
            of={amount}
            way={wayOf(kind)}
            says={kind === "income" ? "recebido" : kind === "refund" && "devolvido"}
          />
          <Arrow />
        </button>
        {under && <p class="under">{under}</p>}
        {after}
        {open ? (
          <EntryDetails entry={entry} onEdit={() => onEdit(entry)} />
        ) : (
          (done === "a excluir" || offered) && (
            <Exclusion entry={entry}>
              {offered && (
                <button type="button" onClick={() => onEdit(entry)}>
                  Editar
                </button>
              )}
            </Exclusion>
          )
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
      <Icon of="down" size={18} />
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
      <Icon of="smile" size={18} />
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
      <Icon of="reply" size={18} />
    </button>
  );
}
