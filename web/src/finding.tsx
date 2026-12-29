// The page that searches the conversa: over it on a phone, and beside it, in the place of the Painel,
// where there is room. The search of the lançamentos alone, with filters and a total, is in search.tsx.
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Result, Span } from "./api-types";
import type { Chat } from "./chat";
import { dayOf, hourOf } from "./clock";
import { type Finder, keyOf, rangesIn } from "./finder";
import { inOnePiece } from "./links";
import { daySaid } from "./periods";
import { backTo, SEARCH } from "./place";
import { useVisibleScreen } from "./screen";

const NEAR = 1; // screens from the end of the list, where the next round is asked for
const NAME = "Buscar na conversa";
const FIELD = ".finding input";

/** In the bar at the top of the conversa. */
export function SearchButton({ open }: { open: boolean }) {
  return (
    <a
      class="icon"
      href={SEARCH}
      aria-label={NAME}
      title={NAME}
      onClick={(event) => {
        if (open) {
          event.preventDefault(); // it is beside the conversa already
          document.querySelector<HTMLElement>(FIELD)?.focus();
        } else backTo(event, SEARCH);
      }}
    >
      <Glass />
    </a>
  );
}

const Glass = () => (
  <svg aria-hidden="true" viewBox="0 0 20 20" width="20" height="20">
    <circle cx="8.8" cy="8.8" r="5.8" />
    <path d="M13.2 13.2L17.5 17.5" />
  </svg>
);

/** On a phone, over a message the person went to from the list: the way back to it. */
export function BackToSearch({ onClose }: { onClose: () => void }) {
  return (
    <nav class="back-to-search" aria-label="Busca">
      <a class="back" href={SEARCH} onClick={(event) => backTo(event, SEARCH)}>
        <svg aria-hidden="true" viewBox="0 0 18 18" width="18" height="18">
          <path d="M11.5 3.5L6 9l5.5 5.5" />
        </svg>
        Voltar para a busca
      </a>
      <Close onClose={onClose} />
    </nav>
  );
}

function Close({ onClose }: { onClose: () => void }) {
  return (
    <button type="button" class="close icon" aria-label="Fechar a busca" title="Fechar a busca" onClick={onClose}>
      <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18">
        <path d="M4 4l12 12M16 4L4 16" />
      </svg>
    </button>
  );
}

interface FindingProps {
  chat: Chat;
  finder: Finder;
  wide: boolean;
  shown: number | null; // the message that was gone to, which is beside the list on a wide screen
  onOpen: (place: number) => void;
  onClose: () => void;
}

export function Finding({ chat, finder, wide, shown, onOpen, onClose }: FindingProps) {
  const [, render] = useState(0);
  const page = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLInputElement>(null);
  useVisibleScreen(page);
  useEffect(() => finder.watch(() => render((n) => n + 1)), [finder]);
  useEffect(() => chat.watch(() => render((n) => n + 1)), [chat]);
  const { typed, results, count, asked, problem, withoutConnection } = finder;

  // Back from a message: the same words, at the same place.
  useLayoutEffect(() => {
    page.current!.scrollTop = finder.scrolled;
    const last = finder.opened && page.current!.querySelector<HTMLElement>(`[data-result="${finder.opened}"]`);
    (last || field.current)?.focus({ preventScroll: true });
  }, []);
  useEffect(() => {
    if (!wide) document.title = `${NAME} · nheww`;
  }, [wide]);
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
      class="painel finding"
      ref={page}
      role={wide ? "region" : "main"}
      aria-label={wide ? "Busca na conversa" : undefined}
      tabIndex={-1}
      onScroll={() => {
        if (!page.current) return;
        finder.scrolled = page.current.scrollTop;
        more();
      }}
    >
      <div class="top">
        {!wide && (
          <a class="back" href="#" onClick={(event) => backTo(event, "#")}>
            <svg aria-hidden="true" viewBox="0 0 18 18" width="18" height="18">
              <path d="M11.5 3.5L6 9l5.5 5.5" />
            </svg>
            Conversa
          </a>
        )}
        <div class="head">
          <h1>{NAME}</h1>
          {wide && <Close onClose={onClose} />}
        </div>
        <form
          role="search"
          onSubmit={(event) => {
            event.preventDefault();
            finder.look();
            if (!wide) field.current!.blur(); // the keyboard goes, and the list is seen
          }}
        >
          <label class="field">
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
                : "Encontre o que vocês escreveram, os lançamentos e o que está dentro das fotos e dos PDFs."}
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
                current={wide && one.place === shown && keyOf(one) === finder.opened}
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

function Found({ one, chat, current, onOpen }: { one: Result; chat: Chat; current: boolean; onOpen: () => void }) {
  const { kind, file_kind, author, at, title, amount, text, state } = one;
  const who = author ? (author.id === chat.person.id ? "Você" : author.name) : "nheww";
  const when = `${daySaid(dayOf(at), chat.day)}, ${hourOf(at)}`;
  const entry = kind === "entry";
  return (
    <button
      type="button"
      class={`result${entry ? ` is-entry${state ? LOOKS[state] : ""}` : ""}`}
      data-result={keyOf(one)}
      aria-current={current ? "true" : undefined}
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
