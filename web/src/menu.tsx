// What a person can do with a message: react, reply, copy, delete. It opens over the page. A finger
// held on the message (gestures.ts) opens all of it. With a mouse or the keyboard the reactions are
// apart, behind the face beside the message, and its arrow and the right button open the rest.
import type { ComponentChildren } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { came, Refused, words } from "./api";
import type { Came, Item, Reaction } from "./api-types";
import { Files, waiting as notSent } from "./attachments";
import { SpokenMark } from "./audio";
import type { Chat } from "./chat";
import type { Waiting } from "./kept";
import type { Editable } from "./entry";
import { audioOf } from "./messages";
import { type Moving, movedWay } from "./metas";
import { overlay } from "./overlay";
import { brief, lookOf } from "./quote";
import { Words } from "./tables";

const FACES = ["👍", "❤️", "😂", "😮", "😢", "🙏"];
const LETTING_GO = 300; // ms after the finger that held is lifted, in which it presses nothing
const MARGIN = 8;

export interface Subject {
  chat: Chat;
  item?: Item;
  message?: Waiting; // one that was not sent yet
  row: HTMLElement; // where it is on the page
  onReply: (place: number) => void;
  onEdit: (what: Editable) => void; // of a lançamento
  onSaving: (what: Moving) => void; // of the money of a meta
}

/** `held`: by a finger, which is still on the screen, and has no other way to the reactions. */
export function openMenu(subject: Subject, held: boolean) {
  const { chat, item, row } = subject;
  if (held) ignoreLettingGo();
  overlay(
    item?.saving ? `Opções do que foi ${movedWay(item.saving)} meta` : item?.entry || item?.pending || item?.previsto ? "Opções do lançamento" : "Opções da mensagem",
    (close) => <Menu {...subject} held={held} close={close} />,
    { look: `menu${!item || chat.mine(item) ? " mine" : ""}`, shut: "Fechar as opções" },
  );
  // Where the finger was is now something else, and the page under it does not scroll.
  delete row.dataset.sliding;
}

/** The finger that opened the menu is over it, or over what closes it. Its going up is no press. */
function ignoreLettingGo() {
  const off = new AbortController();
  const how = { signal: off.signal, capture: true };
  const ignore = (event: Event) => {
    event.preventDefault();
    event.stopPropagation();
  };
  const up = () => setTimeout(() => off.abort(), LETTING_GO);
  addEventListener("click", ignore, how);
  addEventListener("contextmenu", ignore, how); // the browser's own menu for a finger that holds
  addEventListener("pointerup", up, how);
  addEventListener("pointercancel", up, how);
  addEventListener("touchend", up, how); // when the browser had taken the pointer away
  addEventListener("touchcancel", up, how);
}

function Menu({ held, close, ...subject }: Subject & { held: boolean; close: () => void }) {
  const { chat, item, message, row, onReply, onEdit, onSaving } = subject;
  const [stays, setStays] = useState<Came | null>(null); // what does, once the person wants to delete
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const box = usePlace(row, !item || chat.mine(item), stays);
  const text = item?.text ?? message?.text ?? "";
  const place = item?.id;
  const entry = item?.entry;
  const saving = item?.saving;

  const then = (what: () => void) => () => {
    close(); // first: what comes after may take the focus
    what();
  };
  async function act(what: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await what();
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      setError(words(problem));
    } finally {
      setBusy(false);
    }
  }
  const failed = error && (
    <p class="error" role="alert">
      {error}
    </p>
  );

  if (stays) {
    const erase = async () => {
      await chat.erase(place!);
      close();
    };
    return (
      <div class="choices" ref={box}>
        <Deleting {...{ stays, busy }} onDelete={() => act(erase)} onStay={close}>
          {failed}
        </Deleting>
      </div>
    );
  }
  return (
    <div class="choices" ref={box}>
      {item && held && (
        <Faces
          mine={reactionOf(chat, item)}
          onChoose={(emoji) => then(() => void chat.react(item.id, emoji))()}
        />
      )}
      <Preview {...{ chat, item, message }} />
      <div class="acts" role="group" aria-label="Ações">
        {place && (
          <button type="button" onClick={then(() => onReply(place))}>
            Responder
          </button>
        )}
        {entry && !entry.excluded && (
          <button type="button" onClick={then(() => onEdit(entry))}>
            Editar
          </button>
        )}
        {saving && !saving.excluded && !saving.fixed && (
          <button type="button" onClick={then(() => onSaving({ number: saving.number }))}>
            Editar
          </button>
        )}
        {text && !item?.pending && !item?.previsto && !saving && (
          <button type="button" onClick={then(() => void copy(chat, text))}>
            Copiar
          </button>
        )}
        {item && chat.mine(item) && (
          <button
            type="button"
            class="danger"
            aria-disabled={busy}
            onClick={() => act(async () => setStays(await came(item.id)))}
          >
            Apagar para todos
          </button>
        )}
        {message && (
          <button type="button" class="danger" onClick={then(() => chat.callBack(message.key))}>
            Cancelar envio
          </button>
        )}
        {failed}
      </div>
    </div>
  );
}

/** Over the message it is about, in its place, and all of it on the part of the screen the keyboard
 * leaves. `right`: on the side of one's own messages. */
function usePlace(row: HTMLElement, right: boolean, changed: unknown) {
  const box = useRef<HTMLDivElement>(null);
  const over = useRef(row.querySelector(".bubble, .line")!.getBoundingClientRect());
  useLayoutEffect(() => {
    row.dataset.open = ""; // it is seen in the menu, and not twice
    return () => void delete row.dataset.open;
  }, [row]);
  useLayoutEffect(() => {
    const side = right ? document.documentElement.clientWidth - over.current.right : over.current.left;
    box.current!.style[right ? "right" : "left"] = `${Math.max(12, side)}px`;
    const visible = window.visualViewport;
    const put = () => {
      const { offsetHeight: height, style } = box.current!;
      const faces = box.current!.querySelector<HTMLElement>(".faces")?.offsetHeight ?? 0;
      const [first, room] = [visible?.offsetTop ?? 0, visible?.height ?? innerHeight];
      const lowest = first + room - height - MARGIN;
      style.top = `${Math.max(first + MARGIN, Math.min(over.current.top - faces - MARGIN, lowest))}px`;
    };
    put();
    const sizes = new ResizeObserver(put); // a picture that arrives, words that did not fit
    sizes.observe(box.current!);
    visible?.addEventListener("resize", put);
    visible?.addEventListener("scroll", put);
    return () => {
      sizes.disconnect();
      visible?.removeEventListener("resize", put);
      visible?.removeEventListener("scroll", put);
    };
  }, [changed]);
  return box;
}

async function copy(chat: Chat, text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    chat.complain("Não deu para copiar. Segure a mensagem, selecione o texto e copie.");
  }
}

/** The reactions alone, beside the button that opens them. */
export function openFaces(chat: Chat, item: Item, button: HTMLElement) {
  overlay("Reagir", (close) => <Reacting {...{ chat, item, button, close }} />, {
    look: "menu reacting",
    shut: "Fechar as reações",
  });
}

interface ReactingProps {
  chat: Chat;
  item: Item;
  button: HTMLElement;
  close: () => void;
}

function Reacting({ chat, item, button, close }: ReactingProps) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    // Above the button, or below it when there is no room, and all of it on the screen.
    const put = () => {
      const { offsetWidth: width, offsetHeight: height, style } = box.current!;
      const at = button.getBoundingClientRect();
      const farthest = document.documentElement.clientWidth - width - MARGIN;
      const left = (at.left + at.right - width) / 2;
      style.left = `${Math.max(MARGIN, Math.min(left, farthest))}px`;
      const top = at.top - height >= MARGIN ? at.top - height : at.bottom;
      style.top = `${Math.max(MARGIN, Math.min(top, innerHeight - height - MARGIN))}px`;
    };
    put();
    // Words that did not fit, and the conversa, which moves the button when something arrives.
    const list = button.closest(".messages")!;
    const sizes = new ResizeObserver(put);
    for (const one of [box.current!, list, ...list.children]) sizes.observe(one);
    list.addEventListener("scroll", put, { passive: true });
    addEventListener("resize", put);
    return () => {
      sizes.disconnect();
      list.removeEventListener("scroll", put);
      removeEventListener("resize", put);
    };
  }, [button]);
  const choose = (emoji: string | null) => {
    close();
    void chat.react(item.id, emoji);
  };
  return (
    <div class="choices" ref={box}>
      <Faces mine={reactionOf(chat, item)} onChoose={choose} />
    </div>
  );
}

const reactionOf = (chat: Chat, item: Item) =>
  item.reactions.find(({ person }) => person.id === chat.person.id)?.emoji ?? null;

/** The common ones, the person's own if it is another, and a field for any. Choosing the one there
 * is takes it back. */
function Faces({ mine, onChoose }: { mine: string | null; onChoose: (emoji: string | null) => void }) {
  const [error, setError] = useState("");
  const faces = mine && !FACES.includes(mine) ? [...FACES, mine] : FACES;
  function typed(event: Event) {
    const field = event.currentTarget as HTMLInputElement;
    if ((event as InputEvent).isComposing || !field.value.trim()) return;
    const emoji = field.value.trim();
    field.value = "";
    if (isEmoji(emoji)) onChoose(emoji);
    else setError("Digite só um emoji.");
  }
  return (
    <div class="faces" role="group" aria-label="Reagir">
      {faces.map((face) => (
        <button
          key={face}
          type="button"
          aria-label={face === mine ? `Remover a reação ${face}` : `Reagir com ${face}`}
          aria-pressed={face === mine}
          onClick={() => onChoose(face === mine ? null : face)}
        >
          {face}
        </button>
      ))}
      {/* A field and not a button that shows one: a phone opens its keyboard at once */}
      <input
        type="text"
        aria-label="Outro emoji"
        placeholder="+"
        autoComplete="off"
        onInput={typed}
        onCompositionEnd={typed}
      />
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

/** The program is who knows (reactions.py). This only tells a letter from an emoji at once. */
function isEmoji(text: string): boolean {
  const one = [...new Intl.Segmenter("pt-BR").segment(text)].length === 1;
  return one && /\p{Extended_Pictographic}|\p{Regional_Indicator}{2}|\u20e3/u.test(text);
}

/** The message itself. Here a finger held on its words selects them, and on a link opens what the
 * phone has for links: on the page both are the menu's. */
function Preview({ chat, item, message }: Pick<Subject, "chat" | "item" | "message">) {
  if (item && (item.entry || item.pending || item.previsto || item.saving)) {
    const said = brief(chat, item.id);
    const { name, text } = said;
    return (
      <p class={`bubble${lookOf(said)}`}>
        <b>{name}</b> {text}
      </p>
    );
  }
  const mine = !item || chat.mine(item);
  const files = item?.files ?? message?.files?.filter(({ kind }) => kind !== "voice").map(notSent) ?? [];
  const audio = item ? item.audio : message && audioOf(message);
  const text = item?.text ?? message?.text ?? "";
  return (
    <div class="bubble">
      {files.length > 0 && (
        <Files files={files} whose={mine ? "sua" : `de ${item?.author?.name ?? "nheww"}`} />
      )}
      {audio && <SpokenMark audio={audio} />}
      {text && <Words item={item ?? { text, blocks: [], author: chat.person }} />}
    </div>
  );
}

interface DeletingProps {
  stays: Came;
  busy: boolean;
  onDelete: () => void;
  onStay: () => void;
  children: ComponentChildren;
}

function Deleting({ stays, busy, onDelete, onStay, children }: DeletingProps) {
  const stay = useRef<HTMLButtonElement>(null);
  useEffect(() => stay.current?.focus(), []);
  return (
    <div
      class="leaving"
      role="alertdialog"
      aria-label="Apagar esta mensagem para todos?"
      aria-describedby="deleting"
    >
      <strong>Apagar esta mensagem para todos?</strong>
      <p id="deleting">{["Não dá para desfazer.", ...whatStays(stays)].join(" ")}</p>
      {children}
      <div>
        <button type="button" class="main" ref={stay} onClick={onStay}>
          Cancelar
        </button>
        <button type="button" class="danger" aria-disabled={busy} onClick={onDelete}>
          Apagar
        </button>
      </div>
    </div>
  );
}

function whatStays({ entries, pending, savings }: Came): string[] {
  const said = [];
  if (entries === 1) said.push("O lançamento feito a partir dela continua registrado.");
  if (entries > 1) said.push(`Os ${entries} lançamentos feitos a partir dela continuam registrados.`);
  if (pending === 1) said.push("O lançamento que falta completar continua na conversa.");
  if (pending > 1) said.push(`Os ${pending} lançamentos que falta completar continuam na conversa.`);
  if (savings) said.push("O dinheiro que entrou ou saiu das metas por causa dela continua registrado.");
  return said;
}

// --- who reacted ------------------------------------------------------------------------------------

/** On the edge of the bubble or of the lançamento: each emoji once, and how many people. */
export function Reactions({ chat, item }: { chat: Chat; item: Item }) {
  const { reactions } = item;
  if (!reactions.length) return null;
  const emojis = [...new Set(reactions.map(({ emoji }) => emoji))];
  const open = () =>
    overlay("Reações", (close) => <Who {...{ chat, reactions, close }} place={item.id} />, {
      look: "menu who",
      shut: "Fechar as reações",
    });
  return (
    <button type="button" class="reactions" onClick={open}>
      <span class="hidden">{whoReacted(chat, reactions)}</span>
      <span class="pill" aria-hidden="true">
        {emojis.slice(0, 3).join("")}
        {reactions.length > 1 && <b>{reactions.length}</b>}
      </span>
    </button>
  );
}

const list = new Intl.ListFormat("pt-BR");
const nameOf = (chat: Chat, { person }: Reaction) =>
  person.id === chat.person.id ? "Você" : person.name;

/** "Bruno reagiu com 👍 e Você com 😂" */
function whoReacted(chat: Chat, reactions: Reaction[]): string {
  const [first, ...others] = reactions.map((one) => [nameOf(chat, one), one.emoji] as const);
  return list.format([
    `${first![0]} reagiu com ${first![1]}`,
    ...others.map(([name, emoji]) => `${name === "Você" ? "você" : name} com ${emoji}`),
  ]);
}

interface WhoProps {
  chat: Chat;
  reactions: Reaction[];
  place: number;
  close: () => void;
}

function Who({ chat, reactions, place, close }: WhoProps) {
  const takeBack = () => {
    close();
    void chat.react(place, null);
  };
  return (
    <div class="choices">
      <strong>Reações</strong>
      <ul>
        {reactions.map((one) => (
          <li key={one.person.id}>
            <span>{one.emoji}</span> {nameOf(chat, one)}
            {one.person.id === chat.person.id && (
              <button type="button" class="link" onClick={takeBack}>
                Remover
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
