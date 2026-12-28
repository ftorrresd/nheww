import { useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Chat } from "./chat";
import { saysDoing } from "./doing";
import { EditEntry } from "./edit";
import { useGestures } from "./gestures";
import { InstallHint } from "./install";
import { Mark } from "./logo";
import { Messages } from "./messages";
import { announce } from "./quote";
import { useVisibleScreen } from "./screen";
import { useScroll } from "./scroll";
import { Title } from "./title";
import { Writing } from "./writing";

const names = new Intl.ListFormat("pt-BR");

/** The page of the conversa: the bar at the top, the messages, the text bar. */
export function Conversa({ chat }: { chat: Chat }) {
  useState(() => chat.resume()); // before the first render: what was read is known
  const [, render] = useState(0);
  const page = useRef<HTMLDivElement>(null);
  const { list, away, look, toEnd } = useScroll(chat);
  const field = useRef<HTMLTextAreaElement>(null);
  const [editing, setEditing] = useState<number>(); // the number of a lançamento
  const reply = (place: number) => {
    chat.answer(place);
    field.current?.focus();
  };
  useGestures(list, reply);
  useVisibleScreen(page);
  useLayoutEffect(
    () =>
      chat.watch(() => {
        look(); // a scroll the browser did not tell of yet
        render((n) => n + 1);
      }),
    [chat, look],
  );

  const { unread } = chat;
  const doing = saysDoing(chat.doing, chat.people, chat.working); // both empty without a connection
  const empty = chat.open && !chat.items.length && !chat.waiting.length;
  return (
    <div class="conversa" ref={page}>
      <header>
        <Mark />
        <div>
          <Title>Casa</Title>
          <p role="status" class={doing ? "working" : ""}>
            {doing || status(chat)}
          </p>
        </div>
        <a href="#conta" aria-label={`${chat.person.name}, sua conta`}>
          {chat.person.name}
        </a>
      </header>
      <main>
        <InstallHint kept={chat.kept} />
        {/* It scrolls, so the keyboard has to reach it */}
        <div
          class="messages"
          ref={list}
          tabIndex={0}
          role="group"
          aria-label="Conversa"
          onScroll={look}
        >
          <Messages chat={chat} onReply={reply} onEdit={setEditing} />
          {empty && <p class="empty">Nenhuma mensagem ainda.</p>}
        </div>
        <p class="hidden" role="log">
          {chat.arrived.map(announce).join("\n")}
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
      {editing !== undefined && (
        <EditEntry
          number={editing}
          revision={chat.revisionOf(editing)}
          onClose={() => setEditing(undefined)}
        />
      )}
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
