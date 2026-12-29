import type { ComponentChildren } from "preact";
import { useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Chat } from "./chat";
import { saysDoing } from "./doing";
import { SearchButton } from "./finding";
import { useGestures } from "./gestures";
import { InstallHint } from "./install";
import { Mark } from "./logo";
import type { Editable } from "./entry";
import { openMenu } from "./menu";
import { Messages } from "./messages";
import type { Moving } from "./metas";
import { NotifyHint, useOnScreen } from "./notifications";
import type { Panel } from "./painel";
import { type Beside, MonthLine } from "./painel-line";
import { announce } from "./quote";
import { useVisibleScreen } from "./screen";
import { useScroll } from "./scroll";
import { ThemeButton } from "./theme-button";
import { Title } from "./title";
import { Writing } from "./writing";

interface ConversaProps {
  chat: Chat;
  panel: Panel;
  covered: boolean;
  beside?: Beside; // on a wide screen
  searching?: boolean; // the search is beside it
  instead?: ComponentChildren; // of the line of the month
  onEdit: (what: Editable) => void; // of a lançamento
  onSaving: (what: Moving) => void; // of the money of a meta
}

const names = new Intl.ListFormat("pt-BR");

/** The page of the conversa: the bar at the top, the month, the messages, the text bar. While it is
 * `covered` it stays as it is, with its place and what is being written. */
export function Conversa({ chat, panel, covered, beside, searching = false, instead, onEdit, onSaving }: ConversaProps) {
  useState(() => chat.resume()); // before the first render: what was read is known
  const [, render] = useState(0);
  const page = useRef<HTMLDivElement>(null);
  const { list, away, look, toEnd } = useScroll(chat);
  const field = useRef<HTMLTextAreaElement>(null);
  const reply = (place: number) => {
    chat.answer(place);
    field.current?.focus();
  };
  /** What can be done with the item in this row. -> false if there is nothing. */
  const options = (row: HTMLElement, held = false): boolean => {
    const { place, sending } = row.dataset;
    const item = place ? chat.original(Number(place)) : undefined;
    const message = chat.waiting.find(({ key }) => key === sending);
    if (item ? item.deleted : !message) return false;
    openMenu({ chat, item, message, row, onReply: reply, onEdit, onSaving }, held);
    return true;
  };
  useGestures(list, reply, options);
  useVisibleScreen(page);
  useOnScreen(covered);
  useLayoutEffect(
    () =>
      chat.watch(() => {
        look(); // a scroll the browser did not tell of yet
        render((n) => n + 1);
      }),
    [chat, look],
  );

  useLayoutEffect(() => {
    chat.covered = covered;
    if (covered) chat.recorder.interrupt();
    return covered ? () => chat.resume() : undefined; // like coming back to the app
  }, [chat, covered]);

  const { unread } = chat;
  const doing = saysDoing(chat.doing, chat.people, chat.working); // both empty without a connection
  const empty = chat.open && !chat.items.length && !chat.waiting.length;
  return (
    <div class="conversa" ref={page} inert={covered}>
      <header>
        <Mark />
        <div>
          <Title shown={!covered}>Casa</Title>
          <p role="status" class={doing ? "working" : ""}>
            {doing || status(chat)}
          </p>
        </div>
        <SearchButton open={searching} />
        <ThemeButton />
        <a class="icon me" href="#conta" aria-label={`${chat.person.name}, sua conta`}>
          <span aria-hidden="true">{[...chat.person.name][0]?.toUpperCase()}</span>
        </a>
      </header>
      {instead ?? <MonthLine {...{ panel, beside }} />}
      <main>
        <InstallHint kept={chat.kept}>
          <NotifyHint chat={chat} />
        </InstallHint>
        {/* It scrolls, so the keyboard has to reach it */}
        <div
          class="messages"
          ref={list}
          tabIndex={0}
          role="group"
          aria-label="Conversa"
          onScroll={look}
        >
          <Messages chat={chat} onReply={reply} onEdit={onEdit} onSaving={onSaving} onOptions={options} />
          {empty && <p class="empty">Nenhuma mensagem ainda.</p>}
        </div>
        <p class="hidden" role="log">
          {chat.arrived.map((item) => announce(item, chat.day)).join("\n")}
        </p>
        <div class="bottom">
          {away && (
            <button type="button" class="newest" aria-label={newest(unread)} onClick={toEnd}>
              {unread > 0 && <span>{unread}</span>}
              <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18">
                <path d="M4 7l6 6 6-6" />
              </svg>
            </button>
          )}
          {chat.lost && (
            <p class="error lost" role="alert">
              {chat.lost}
            </p>
          )}
          <Writing chat={chat} field={field} onWrite={toEnd} />
        </div>
      </main>
    </div>
  );
}

function status({ connected, offline, people }: Chat): string {
  if (!connected) return offline ? "Sem conexão" : "Conectando…";
  return names.format(people.map((person) => person.name));
}

function newest(unread: number): string {
  if (unread === 0) return "Ir para a mensagem mais recente";
  return unread === 1 ? "Ir para a mensagem nova" : `Ir para as ${unread} mensagens novas`;
}
