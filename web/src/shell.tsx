// What is around every place of the app: the rail, which on a narrow screen is a menu, and the header.
import { useEffect, useRef, useState } from "preact/hooks";
import type { Chat } from "./chat";
import { saysDoing } from "./doing";
import { SearchButton } from "./finding";
import { Art, Logo } from "./logo";
import { overlay } from "./overlay";
import type { Panel } from "./painel";
import { MonthFigure, useFigures } from "./painel-line";
import { backTo, parts, SEARCH, searchAt } from "./place";
import { ALL, placeOf } from "./search";
import { ThemeSwitch } from "./theme-button";

export type Where = "conversa" | "painel" | "entries" | "account";

/** The place of the rail that an address is in. The search of the conversa is in the conversa. */
export function whereIs(place: string): Where {
  const { painel, of } = parts(place);
  if (painel) return of === ALL ? "entries" : "painel";
  return place === "#conta" ? "account" : "conversa";
}

const PLACES: { is: Where; name: string; shape: string; href: string }[] = [
  { is: "conversa", name: "Conversa", shape: "circle", href: "#" },
  { is: "painel", name: "Painel", shape: "square", href: "#/painel" },
  { is: "entries", name: "Lançamentos", shape: "triangle", href: placeOf({}) },
  { is: "account", name: "Sua conta", shape: "half", href: "#conta" },
];

interface PlacesProps {
  panel: Panel;
  where: Where;
  onGo?: () => void;
}

function Places({ panel, where, onGo }: PlacesProps) {
  useFigures(panel);
  return (
    <nav class="places" aria-label="Lugares do app">
      <ul>
        {PLACES.map(({ is, name, shape, href }) => (
          <li key={is}>
            <a
              href={href}
              aria-current={is === where ? "page" : undefined}
              onClick={(event) => {
                onGo?.(); // first: the focus is the place's then
                if (is === "conversa") backTo(event, href);
              }}
            >
              <span class={`shape ${shape}`} aria-hidden="true" />
              <span>{name}</span> {is === "painel" && <MonthFigure panel={panel} />}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

const PLUS = (
  <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
    <path d="M5 12h14M12 5v14" />
  </svg>
);

/** From 851 px on, always there. */
export function Rail({ panel, where, onAdd }: PlacesProps & { onAdd: () => void }) {
  return (
    <div class="rail">
      <div class="brand">
        <Logo />
      </div>
      <button type="button" class="main" onClick={onAdd}>
        {PLUS}
        Adicionar lançamento
      </button>
      <Places {...{ panel, where }} />
      <Art />
    </div>
  );
}

/** The same places on a narrow screen, with the choice of the mode, which has no room in the header there. */
function openMenu(panel: Panel, where: Where) {
  overlay(
    "Menu",
    (close) => (
      <div class="rail">
        <div class="brand">
          <Logo />
          <button type="button" class="icon" aria-label="Fechar o menu" onClick={close}>
            <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18">
              <path d="M4 4l12 12M16 4L4 16" />
            </svg>
          </button>
        </div>
        <Places {...{ panel, where }} onGo={close} />
        <ThemeSwitch />
        <Art />
      </div>
    ),
    { look: "drawer" },
  );
}

interface HeaderProps {
  chat: Chat;
  panel: Panel;
  rail: boolean;
  where: Where;
  place: string;
  onAdd: () => void;
}

/** The name of the place, and what is at hand in all of them. In the Painel the heading of the page is the period or
 * the list that is shown; everywhere else it is this name. */
export function Header({ chat, panel, rail, where, place, onAdd }: HeaderProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  const { name } = PLACES.find(({ is }) => is === where)!;
  const searching = place === SEARCH;
  const takes = !searching && (where === "conversa" || where === "account");
  useEffect(() => {
    document.title = `${searching ? "Buscar na conversa" : name} · nheww`;
    // So that a screen reader says where one is, and the next Tab starts there.
    if (takes) heading.current?.focus();
  }, [name, searching]);
  return (
    <header class="header">
      {!rail && (
        <button
          type="button"
          class="icon"
          aria-label="Menu"
          aria-haspopup="dialog"
          onClick={() => openMenu(panel, where)}
        >
          <svg aria-hidden="true" viewBox="0 0 24 24" width="22" height="22">
            <path d="M4 7h16M4 12h16M4 17h10" />
          </svg>
        </button>
      )}
      <div class="name">
        {where === "painel" ? (
          <p class="where">{name}</p>
        ) : (
          <h1 ref={heading} tabIndex={-1}>
            {searching ? "Buscar na conversa" : name}
          </h1>
        )}
        {where === "conversa" && !searching && <Status chat={chat} />}
      </div>
      {/* Over a message that was found there is a line with the way back. */}
      {searchAt(place).found === null && <SearchButton {...{ where, searching }} />}
      {rail ? (
        <ThemeSwitch />
      ) : (
        <button type="button" class="main" aria-label="Adicionar lançamento" onClick={onAdd}>
          {PLUS}
        </button>
      )}
    </header>
  );
}

const names = new Intl.ListFormat("pt-BR");

/** Who is in the conversa, or what they are doing. */
function Status({ chat }: { chat: Chat }) {
  const [, render] = useState(0);
  useEffect(() => chat.watch(() => render((n) => n + 1)), [chat]);
  const { connected, offline, people, working } = chat;
  const doing = saysDoing(chat.doing, people, working); // empty without a connection
  const who = names.format(people.map((person) => person.name));
  return (
    <p role="status" class={`status${doing ? " working" : ""}`}>
      {doing || (connected ? who : offline ? "Sem conexão" : "Conectando…")}
    </p>
  );
}
