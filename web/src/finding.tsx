// The page that searches the conversa, over it. The search of the lançamentos alone, with filters and a total, is in search.tsx.
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Result, Span } from "./api-types";
import type { Chat } from "./chat";
import { dayOf, hourOf } from "./clock";
import { type Finder, keyOf, rangesIn } from "./finder";
import { Icon } from "./icons";
import { inOnePiece } from "./links";
import { daySaid } from "./periods";
import { backTo, SEARCH } from "./place";
import { placeOf } from "./search";
import type { Where } from "./shell";

const NEAR = 1; // screens from the end of the list, where the next round is asked for
const NAME = "Buscar na conversa";

/** In the header: the conversa is searched from the conversa, and the lançamentos from the Painel. In the search it
 * is the way out of it, and where one can already search there is none. */
export function SearchButton({ where, searching }: { where: Where; searching: boolean }) {
  if (searching) {
    return (
      <a class="icon" href="#" aria-label={CLOSE} title={CLOSE} onClick={(event) => backTo(event, "#")}>
        <Icon of="close" />
      </a>
    );
  }
  if (where === "entries") return null;
  const [name, href] = where !== "conversa" && where !== "account" ? ["Buscar lançamentos", placeOf({})] : [NAME, SEARCH];
  return (
    <a class="icon" href={href} aria-label={name} title={name} onClick={(event) => backTo(event, href)}>
      <Icon of="search" />
    </a>
  );
}

/** Over a message the person went to from the list: the way back to it. */
export function BackToSearch({ onClose }: { onClose: () => void }) {
  return (
    <nav class="back-to-search" aria-label="Busca">
      <a class="back" href={SEARCH} onClick={(event) => backTo(event, SEARCH)}>
        <Icon of="left" size={18} />
        Voltar para a busca
      </a>
      <Close onClose={onClose} />
    </nav>
  );
}

const CLOSE = "Fechar a busca";

function Close({ onClose }: { onClose: () => void }) {
  return (
    <button type="button" class="icon" aria-label={CLOSE} title={CLOSE} onClick={onClose}>
      <Icon of="close" />
    </button>
  );
}

interface FindingProps {
  chat: Chat;
  finder: Finder;
  onOpen: (place: number) => void;
}

export function Finding({ chat, finder, onOpen }: FindingProps) {
  const [, render] = useState(0);
  const page = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => finder.watch(() => render((n) => n + 1)), [finder]);
  useEffect(() => chat.watch(() => render((n) => n + 1)), [chat]);
  const { typed, results, count, asked, problem, withoutConnection } = finder;

  // Back from a message: the same words, at the same place.
  useLayoutEffect(() => {
    page.current!.scrollTop = finder.scrolled;
    const last = finder.opened && page.current!.querySelector<HTMLElement>(`[data-result="${finder.opened}"]`);
    (last || field.current)?.focus({ preventScroll: true });
  }, []);
  // What was typed without a connection, or got no answer, is looked for once there is one.
  useEffect(() => {
    if (chat.connected && (finder.waits || problem)) finder.retry();
  }, [chat.connected]);

  /** Another round, once for each that is drawn and for each time the person scrolls there. */
  const more = () => {
    const { scrollHeight, scrollTop, clientHeight } = page.current!;
    if (!finder.problem && scrollHeight - scrollTop - clientHeight < clientHeight * NEAR) finder.next();
  };
  const top = useRef(asked);
  useLayoutEffect(() => {
    if (top.current !== asked) page.current!.scrollTop = 0; // these are other results
    top.current = asked;
    more();
  }, [results]);

  return (
    <div
      class="page finding"
      ref={page}
      role="main"
      tabIndex={-1}
      onScroll={() => {
        if (!page.current) return;
        finder.scrolled = page.current.scrollTop;
        more();
      }}
    >
      <h1>{NAME}</h1>
      <div class="top">
        <form
          role="search"
          onSubmit={(event) => {
            event.preventDefault();
            finder.look();
            field.current!.blur(); // the keyboard goes, and the list is seen
          }}
        >
          <label class="field search">
            <Icon of="search" size={18} />
            <span class="hidden">{NAME}</span>
            <input
              ref={field}
              type="search"
              value={typed}
              maxLength={200}
              placeholder="Palavra, loja ou valor"
              autocomplete="off"
              autocapitalize="none"
              enterkeyhint="search"
              onInput={(event) => finder.type(event.currentTarget.value)}
            />
          </label>
        </form>
      </div>
      {/* Always there, so that a screen reader hears of what changes in it */}
      <div class="outcome" role="status">
        {withoutConnection ? (
          <p class="note">Sem conexão. Para buscar, você precisa de internet.</p>
        ) : results === null ? (
          !problem && (
            <p class="note">
              {typed.trim()
                ? "Buscando…"
                : "Encontre o que vocês escreveram, os lançamentos e o que está dentro das fotos e dos documentos."}
            </p>
          )
        ) : count > 0 ? (
          <p class="note">{count === 1 ? "1 resultado" : `${count.toLocaleString("pt-BR")} resultados`}</p>
        ) : (
          <>
            <p>
              <b>Nada encontrado para “{asked}”.</b>
            </p>
            <p class="note">Tente outra palavra, ou só o começo dela.</p>
          </>
        )}
      </div>
      {results !== null && results.length > 0 && (
        <ul aria-label="Resultados" aria-busy={finder.waits}>
          {results.map((one) => (
            <li key={keyOf(one)}>
              <Found
                one={one}
                chat={chat}
                onOpen={() => {
                  finder.opened = keyOf(one);
                  onOpen(one.place);
                }}
              />
            </li>
          ))}
        </ul>
      )}
      {problem && !withoutConnection ? (
        <div class="trouble">
          <p class="error" role="alert">
            {problem.message}
          </p>
          <button type="button" class="quiet" onClick={finder.retry}>
            Tentar de novo
          </button>
        </div>
      ) : (
        finder.more && <p class="note older">Carregando mais resultados…</p>
      )}
    </div>
  );
}

const STATES = { excluded: "excluído", pending: "ainda não registrado", discarded: "descartado" };
const LOOKS = { excluded: " is-out", pending: " is-pale", discarded: " is-out" };

/** The words are found, and the file they were read from is not there to be opened. */
function goneSaid({ kind, file_kind, gone }: Result): string {
  if (!gone) return "";
  const [what, erased] =
    kind === "entry" ? ["Comprovante ", "apagado"] : ["", file_kind === "image" ? "Apagada" : "Apagado"];
  if (gone === "expired") return `${what}${erased} depois de 6 meses`;
  return what ? `${what}não está mais no nheww` : "Não está mais no nheww";
}

function Found({ one, chat, onOpen }: { one: Result; chat: Chat; onOpen: () => void }) {
  const { kind, file_kind, author, at, title, amount, text, state } = one;
  const who = author ? (author.id === chat.person.id ? "Você" : author.name) : "nheww";
  const when = `${daySaid(dayOf(at), chat.day)}, ${hourOf(at)}`;
  const entry = kind === "entry";
  return (
    <button
      type="button"
      class={`result${entry ? ` is-entry${state ? LOOKS[state] : ""}` : ""}`}
      data-result={keyOf(one)}
      onClick={onOpen}
    >
      {entry ? (
        <span class="first">
          <b>
            <Marked spans={title} />
          </b>{" "}
          <span class="amount">
            <Marked spans={amount} />
          </span>
        </span>
      ) : (
        <span class="first">
          <span class={`who${author ? "" : " nheww"}`}>{who}</span> <span class="when">{when}</span>
        </span>
      )}{" "}
      {kind === "file" && (
        <b class="file">
          {title.length ? <Marked spans={title} /> : file_kind === "image" ? "Foto" : "Documento"}
        </b>
      )}{" "}
      {text.length > 0 && (
        <span class="said">
          <Marked spans={text} />
        </span>
      )}{" "}
      {one.gone && <span class="when is-gone">{goneSaid(one)}</span>}{" "}
      {entry && <span class="when">{[who, when, state && STATES[state]].filter(Boolean).join(", ")}</span>}
    </button>
  );
}

function Marked({ spans }: { spans: Span[] }) {
  return <>{spans.map(({ text, match }) => (match ? <mark>{text}</mark> : inOnePiece(text)))}</>;
}

/** Marks the words in the message the person went to, for as long as the search is open. It paints over the
 * page (the CSS Custom Highlight API), so no kind of item has to know of it, and whatever changes in the
 * item is marked again. A browser without it still shows which message it is. */
export function MarkFound({ finder, place }: { finder: Finder; place: number }) {
  useEffect(() => {
    const list = document.querySelector(".messages")!;
    const { words } = finder;
    let looked = false;
    const paint = () => {
      const row = list.querySelector(`[data-place="${place}"]`);
      const ranges = row ? rangesIn(row, words) : [];
      if (typeof Highlight !== "undefined") CSS.highlights.set("found", new Highlight(...ranges));
      if (!row || looked) return;
      looked = true;
      // The word is in what the line does not say, such as the description: it opens.
      if (!ranges.length) row.querySelector<HTMLElement>('.line > button[aria-expanded="false"]')?.click();
    };
    paint();
    const changes = new MutationObserver(paint);
    changes.observe(list, { childList: true, characterData: true, subtree: true });
    return () => {
      changes.disconnect();
      if (typeof Highlight !== "undefined") CSS.highlights.delete("found");
    };
  }, [finder, finder.words, place]);
  return null;
}
