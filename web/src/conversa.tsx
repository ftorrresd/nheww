import type { ComponentChildren } from "preact";
import { useLayoutEffect, useRef, useState } from "preact/hooks";
import type { ExtratoRead, Opens } from "./api-types";
import type { Chat } from "./chat";
import { useGestures } from "./gestures";
import { Icon } from "./icons";
import { InstallHint } from "./install";
import type { Editable } from "./entry";
import { openMenu } from "./menu";
import { Messages } from "./messages";
import type { Moving } from "./metas";
import { NotifyHint, useOnScreen } from "./notifications";
import type { Panel } from "./painel";
import { MonthLine } from "./painel-line";
import { announce } from "./quote";
import { useScroll } from "./scroll";
import { Writing } from "./writing";

interface ConversaProps {
  chat: Chat;
  panel: Panel;
  covered: boolean;
  instead?: ComponentChildren; // of the line of the month
  onEdit: (what: Editable) => void; // of a lançamento
  onSaving: (what: Moving) => void; // of the money of a meta
  onRegister: (what: ExtratoRead) => void; // the conta or the cartão of an extrato
  onOpen: (what: Opens) => void; // the form of what a line is about
}

/** The conversa: the month, the messages, the text field. While it is under another place (`covered`)
 * it stays as it is, with its place and what is being written. */
export function Conversa({ chat, panel, covered, instead, onEdit, onSaving, onRegister, onOpen }: ConversaProps) {
  useState(() => chat.resume()); // before the first render: what was read is known
  const [, render] = useState(0);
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
  const empty = chat.open && !chat.items.length && !chat.waiting.length;
  return (
    <div class="conversa" inert={covered}>
      {instead ?? <MonthLine panel={panel} />}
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
          <Messages chat={chat} onReply={reply} onOptions={options} {...{ onEdit, onSaving, onRegister, onOpen }} />
          {empty && (
            <Empty
              onTry={(idea) => {
                const box = field.current!;
                box.value = idea;
                box.dispatchEvent(new InputEvent("input", { bubbles: true })); // as if it had been typed
                box.focus();
              }}
            />
          )}
        </div>
        <p class="hidden" role="log">
          {chat.arrived
            .map((item) => announce(item, chat.day))
            .filter(Boolean)
            .join("\n")}
        </p>
        <div class="bottom">
          {away && (
            <button type="button" class="newest" aria-label={newest(unread)} onClick={toEnd}>
              {unread > 0 && <span>{unread}</span>}
              <Icon of="down" size={18} />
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

const IDEAS = ["Mercado 120 no débito", "Recebi 5.000 de salário", "Tênis de 300 em 3x", "Quanto já gastamos este mês?"];

/** Nothing was written yet: what can be. An idea only goes to the text field, to be changed there. */
function Empty({ onTry }: { onTry: (idea: string) => void }) {
  return (
    <div class="empty">
      <p>Conte o que entrou e o que saiu</p>
      <div class="ideas" role="group" aria-label="Exemplos">
        {IDEAS.map((idea) => (
          <button key={idea} type="button" onClick={() => onTry(idea)}>
            {idea}
          </button>
        ))}
      </div>
    </div>
  );
}

function newest(unread: number): string {
  if (unread === 0) return "Ir para a mensagem mais recente";
  return unread === 1 ? "Ver 1 mensagem nova" : `Ver as ${unread} mensagens novas`;
}
