// How an item of the conversa is said in short, wherever another one refers to it: above the text
// field, inside the bubble of a reply, and in the name of the reply button. It is always read from
// the item as it is now.
import type { Entry, File, Item } from "./api-types";
import type { Chat } from "./chat";

const list = new Intl.ListFormat("pt-BR");
const LONGEST = 200; // more than two lines on any screen

export interface Brief {
  name: string;
  text: string;
}

export function brief(chat: Chat, place: number): Brief {
  const item = chat.original(place);
  // Only for a message that waits to be sent on a device that was just opened.
  if (!item) return { name: "Mensagem anterior", text: "Carregando…" };
  if (item.entry) return { name: item.entry.counterparty, text: says(item) };
  return { name: chat.mine(item) ? "Você" : (item.author?.name ?? "nheww"), text: says(item) };
}

/** One line for each kind of item, added by the ticket that brings it to the app. */
function says(item: Item): string {
  if (item.entry) return amountAndCategory(item.entry);
  return shorten(withFiles(item.text, item.files));
}

/** "Foto: almoço de ontem", "2 fotos e fatura.pdf", "Comprovante apagado" */
export function withFiles(text: string, files: Pick<File, "kind" | "name" | "erased">[]): string {
  const there = files.filter(({ erased }) => !erased);
  const erased = files.length - there.length;
  const pictures = there.filter(({ kind }) => kind === "image").length;
  const documents = there.filter(({ kind }) => kind === "pdf").map(({ name }) => name ?? "Documento");
  const what = [
    pictures === 1 ? "Foto" : pictures ? `${pictures} fotos` : "",
    ...documents,
    erased === 1 ? "Comprovante apagado" : erased ? `${erased} comprovantes apagados` : "",
  ];
  return [list.format(what.filter(Boolean)), text].filter(Boolean).join(": ");
}

function amountAndCategory({ amount, category, excluded }: Entry): string {
  return [`R$ ${amount}`, category, excluded && "excluído"].filter(Boolean).join(", ");
}

/** What a screen reader says of an item that arrives. */
export function announce({ author, entry, text, files }: Item): string {
  if (!entry) return `${author?.name ?? "nheww"}: ${withFiles(text, files)}`;
  const done = entry.done === "a excluir" ? "para excluir" : entry.done;
  return `Lançamento ${done}: ${entry.counterparty}, ${amountAndCategory(entry)}`;
}

/** On one line, and cut between characters as people see them: an emoji can be many. */
export function shorten(text: string, longest = LONGEST): string {
  const line = text.trim().replace(/\s+/g, " ");
  if (line.length <= longest) return line;
  let short = "";
  let left = longest;
  for (const { segment } of new Intl.Segmenter("pt-BR").segment(line)) {
    if (left-- === 0) return `${short.trimEnd()}…`;
    short += segment;
  }
  return line;
}
