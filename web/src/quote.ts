// How an item of the conversa is said in short, wherever another one refers to it: above the text
// field, inside the bubble of a reply, and in the name of the reply button. It is always read from
// the item as it is now.
import type { Item } from "./api-types";
import type { Chat } from "./chat";

const LONGEST = 200; // more than two lines on any screen

export interface Brief {
  name: string;
  text: string;
}

export function brief(chat: Chat, place: number): Brief {
  const item = chat.original(place);
  // Only for a message that waits to be sent on a device that was just opened.
  if (!item) return { name: "Mensagem anterior", text: "Carregando…" };
  return { name: chat.mine(item) ? "Você" : (item.author?.name ?? "nheww"), text: says(item) };
}

/** One line for each kind of item, added by the ticket that brings it to the app. */
function says(item: Item): string {
  return shorten(item.text);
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
