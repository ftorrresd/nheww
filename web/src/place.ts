// Where the person is in the app. The page is in the address after "#", so "back" works and the
// program serves one page only:
//   ""                          the conversa
//   "#/mensagem/123"            the conversa, at one of its messages: a notification leads here
//   "#/compartilhado"           the conversa, with what another app shared next to what is being written
//   "#/busca"                   the search of the conversa. What is looked for is not in the address
//   "#/busca/123"               one of its messages, reached from there
//   "#conta"                    the account
//   "#/painel/2026-03"          the Painel of a period; without one, of this month
//   "#/painel/2026-03/spending" the lançamentos behind a figure of it
//   "#/painel/tudo/lancamentos?texto=mercado" the full list, with its filters (search.tsx). They stay
//                               on this side of the "#", so no server ever sees them in an address
//   "#/painel/2026-03/lancamentos?baixar=xlsx" the same, and "Baixar" is open over it (download.tsx)
//   "#/painel/2026-03/categorias" the list of categorias, which is the same in every period
//   "#/painel/2026-03/fixos"    the list of fixos, likewise
//   "#/painel/fatura/3-2027-01" one fatura of a cartão, by the month it closes in: a notification
//                               leads here
//   "#/painel/meta/3"           what went into a meta, and came out of it
//   "#/painel/conferencia/3"    a conferência of extratos: its item in the conversa leads here
//   "#/cotas", "#/metas",       one part of the Painel by itself, as it is now: they are places of the rail
//   "#/fixos", "#/categorias",  "#/contas" has the cartões too, each under the conta that pays it
//   "#/contas"
//   "#/relatorios"              what nheww tells by itself: in the menu only, and of no period
import { useEffect, useState } from "preact/hooks";

const PARTS = ["cotas", "metas", "fixos", "categorias", "contas", "relatorios"] as const;
/** What of the Painel is a place of its own too. */
export type Part = (typeof PARTS)[number];
export const isPart = (of: string | undefined): of is Part => PARTS.some((one) => one === of);

/** What an address of the Painel says. It begins with "#/" so that nothing that reads the page takes
 * it for a link to a place further down in it. */
export function parts(place: string): { painel: boolean; period: string; of?: string; query: string } {
  const [path = "", query = ""] = place.split("?");
  const [, name, period = "", of] = path.split("/");
  if (isPart(name)) return { painel: true, period: "", of: name, query };
  return { painel: name === "painel", period, of, query };
}

/** Beside the filters of the full list, the format of a file: such an address opens "Baixar" over it, with all of it
 * chosen. It says nothing of a lançamento and goes on working, and the file has what the ledger has when it is asked for. */
export const DOWNLOAD = "baixar";
export const toDownload = (place: string) => new URLSearchParams(parts(place).query).get(DOWNLOAD);

/** The place in the conversa that an address leads to. */
export function messageAt(place: string): number | null {
  const found = /^#\/mensagem\/(\d{1,15})$/.exec(place);
  return found && Number(found[1]);
}

export const SEARCH = "#/busca";
export const foundAt = (place: number) => `${SEARCH}/${place}`;

/** Is the conversa being searched, and which message was reached from there? */
export function searchAt(place: string): { searching: boolean; found: number | null } {
  const at = /^#\/busca(?:\/(\d{1,15}))?$/.exec(place);
  return { searching: at !== null, found: at?.[1] ? Number(at[1]) : null };
}

/** Where sharing from another app leads (worker/sw.ts, and web/share.py on the server). */
export const SHARED = "#/compartilhado";

const watchers = new Set<(place: string) => void>();
let shown = location.hash;

/** Each entry of the browser's history says which place it was opened from. */
interface Origin {
  from: string | null;
}
if (!history.state) history.replaceState({ from: null } satisfies Origin, "");

addEventListener("hashchange", () => {
  if (!history.state) history.replaceState({ from: shown } satisfies Origin, "");
  move(location.hash);
});

function move(place: string) {
  shown = place;
  for (const watcher of watchers) watcher(place);
}

export function usePlace(): string {
  const [place, setPlace] = useState(shown);
  useEffect(() => {
    watchers.add(setPlace);
    setPlace(shown);
    return () => void watchers.delete(setPlace);
  }, []);
  return place;
}

/** Show another place in this one's stead: "back" goes to where one was before either. */
export function swap(place: string) {
  history.replaceState(history.state, "", place);
  move(place);
}

const page = (place: string) => {
  const { painel, of } = parts(place);
  return painel ? `painel${of ? " list" : ""}` : place.replace(/^#$/, "");
};

/** A link to the page one came from is the same as "back", or the history would grow with every
 * visit and "back" go in circles. */
export function backTo(event: MouseEvent, place: string) {
  const { from } = history.state as Origin;
  const plain = !event.ctrlKey && !event.metaKey && !event.shiftKey;
  if (!plain || from === null || page(from) !== page(place)) return;
  event.preventDefault();
  history.back();
}
