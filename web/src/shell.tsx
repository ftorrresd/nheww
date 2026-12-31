// What is around every place of the app: the header, and the ways to the places. On a wide screen those are the rail;
// on a narrow one three of them are tabs at the foot, and "Mais" opens the rail over the page.
import { useEffect, useRef, useState } from "preact/hooks";
import type { Person } from "./api-types";
import type { Chat } from "./chat";
import { saysDoing } from "./doing";
import { SearchButton } from "./finding";
import { Icon, type IconName } from "./icons";
import { Avatar, Logo } from "./logo";
import { overlay } from "./overlay";
import { backTo, isPart, type Part, parts, SEARCH, searchAt } from "./place";
import { ALL, placeOf } from "./search";
import { ThemeSwitch } from "./theme-button";

export type Where = "conversa" | "painel" | "entries" | "account" | Part;

/** The place of the rail that an address is in. The search of the conversa is in the conversa. */
export function whereIs(place: string): Where {
  const { painel, of } = parts(place);
  if (painel) return of === ALL ? "entries" : isPart(of) ? of : "painel";
  return place === "#conta" ? "account" : "conversa";
}

interface Place {
  is: Where;
  name: string;
  icon: IconName;
  href: string;
}
const PLACES: readonly Place[] = [
  { is: "conversa", name: "Conversa", icon: "conversa", href: "#" },
  { is: "painel", name: "Painel", icon: "painel", href: "#/painel" },
  { is: "entries", name: "Lançamentos", icon: "entries", href: placeOf({}) },
];
const PARTS: readonly Place[] = [
  { is: "cotas", name: "Cotas", icon: "cotas", href: "#/cotas" },
  { is: "metas", name: "Metas", icon: "metas", href: "#/metas" },
  { is: "fixos", name: "Fixos", icon: "fixos", href: "#/fixos" },
  { is: "categorias", name: "Categorias", icon: "tag", href: "#/categorias" },
  { is: "contas", name: "Contas e cartões", icon: "cartoes", href: "#/contas" },
  { is: "relatorios", name: "Relatórios", icon: "relatorios", href: "#/relatorios" },
];
const ACCOUNT = "Sua conta";
const nameOf = (where: Where) => [...PLACES, ...PARTS].find(({ is }) => is === where)?.name ?? ACCOUNT;

interface PlacesProps {
  me: Person;
  where: Where;
  onGo?: () => void;
}

const here = (is: Where, where: Where) => (is === where ? "page" : undefined);

function PlaceLink({ of: { is, name, icon, href }, where, onGo }: Pick<PlacesProps, "where" | "onGo"> & { of: Place }) {
  return (
    <a
      href={href}
      aria-current={here(is, where)}
      onClick={(event) => {
        onGo?.(); // first: the focus is the place's then
        if (is === "conversa") backTo(event, href);
      }}
    >
      <Icon of={icon} size={19} />
      <span>{name}</span>
    </a>
  );
}

const MAIN = "Menu principal"; // the rail or the tabs, whichever there is

function Places({ me, where, onGo, name = MAIN }: PlacesProps & { name?: string }) {
  return (
    <nav class="places" aria-label={name}>
      {[PLACES, PARTS].map((group, n) => (
        <ul key={n}>
          {group.map((one) => (
            <li key={one.is}>
              <PlaceLink of={one} {...{ where, onGo }} />
            </li>
          ))}
        </ul>
      ))}
      <div class="lower">
        <ThemeSwitch />
        <a class="me" href="#conta" aria-current={here("account", where)} onClick={onGo}>
          <Avatar of={me} />
          <span>
            <b>{me.name}</b> <span class="note">{ACCOUNT}</span>
          </span>
          <Icon of="right" size={16} />
        </a>
      </div>
    </nav>
  );
}

/** From 941 px on, always there. */
export function Rail(props: PlacesProps) {
  return (
    <div class="rail">
      <div class="brand">
        <Logo />
      </div>
      <Places {...props} />
    </div>
  );
}

function openMenu(props: PlacesProps) {
  overlay(
    "Menu",
    (close) => (
      <div class="rail">
        <div class="brand">
          <Logo />
          <button type="button" class="icon" aria-label="Fechar o menu" onClick={close}>
            <Icon of="close" />
          </button>
        </div>
        <Places {...props} onGo={close} name="Todas as páginas" />
      </div>
    ),
    { look: "drawer" },
  );
}

/** At the foot of a narrow screen. A keyboard takes their room (screen.ts). */
export function Tabs(props: PlacesProps) {
  const { where } = props;
  const other = !PLACES.some(({ is }) => is === where);
  return (
    <nav class="tabs" aria-label={MAIN}>
      {PLACES.map((one) => (
        <PlaceLink key={one.is} of={one} where={where} />
      ))}
      <button type="button" aria-haspopup="dialog" aria-current={other ? "true" : undefined} onClick={() => openMenu(props)}>
        <Icon of="more" size={19} />
        <span>Mais</span>
      </button>
    </nav>
  );
}

interface HeaderProps {
  chat: Chat;
  rail: boolean;
  where: Where;
  place: string;
  onAdd: () => void;
}

/** What is at hand in all the places. Each has its name as the heading of its page, but the conversa, which is seen
 * for what it is: its name is here, for a screen reader. */
export function Header({ chat, rail, where, place, onAdd }: HeaderProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  const searching = place === SEARCH;
  const name = searching ? "Buscar na conversa" : nameOf(where);
  useEffect(() => {
    document.title = `${name} · nheww`;
    heading.current?.focus(); // so that it is said where one is, and the next Tab starts there
  }, [name]);
  return (
    <header class="header">
      {!rail && <Logo />}
      {where === "conversa" && !searching && (
        <h1 class="hidden" ref={heading} tabIndex={-1}>
          {name}
        </h1>
      )}
      <Status chat={chat} faces={rail} />
      {/* Over a message that was found there is a line with the way back. */}
      {searchAt(place).found === null && <SearchButton {...{ where, searching }} />}
      <button type="button" class="main" aria-label="Adicionar lançamento" onClick={onAdd}>
        <Icon of="plus" size={18} />
        {rail && <span>Adicionar lançamento</span>}
      </button>
    </header>
  );
}

const names = new Intl.ListFormat("pt-BR");

/** Who is in the conversa, or what they are doing. */
function Status({ chat, faces }: { chat: Chat; faces: boolean }) {
  const [, render] = useState(0);
  useEffect(() => chat.watch(() => render((n) => n + 1)), [chat]);
  const { connected, offline, people, working } = chat;
  const doing = saysDoing(chat.doing, people, working); // empty without a connection
  const who = names.format(people.map((person) => person.name));
  return (
    <div class="here">
      {faces && (
        <span class="faces-of">
          {people.map((one) => (
            <Avatar key={one.id} of={one} />
          ))}
        </span>
      )}
      <p role="status" class={`status${doing ? " working" : ""}`}>
        {doing || (connected ? who : offline ? "Sem conexão" : "Conectando…")}
      </p>
    </div>
  );
}
