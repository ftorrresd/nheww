// How an item of the conversa is said in short, wherever another one refers to it: above the text
// field, inside the bubble of a reply, and in the name of the reply button. It is always read from
// the item as it is now.
import type { ConferenciaShown, Entry, File, Item, Pending } from "./api-types";
import { saysAudio } from "./audio";
import type { Chat } from "./chat";
import { dayOf } from "./clock";
import { previstoSaid } from "./fixos";
import { savingSaid } from "./metas";
import { daySaid } from "./periods";
import { inLine } from "./tables";

const list = new Intl.ListFormat("pt-BR");
const LONGEST = 200; // more than two lines on any screen

/** In the place of a message its writer deleted, and in the quotes of it. */
export const DELETED = "Mensagem apagada";

export interface Brief {
  name: string;
  text: string;
  /** Of a lançamento, which has a colour of its own: registered, expected or pending, or of no account. */
  entry?: "filled" | "pale" | "out";
}

/** The classes of what refers to it (styles/conversa.css). */
export const lookOf = ({ entry }: Brief) => (entry ? ` is-entry is-${entry}` : "");

export function brief(chat: Chat, place: number): Brief {
  const item = chat.original(place);
  // Only for a message that waits to be sent on a device that was just opened.
  if (!item) return { name: "Mensagem anterior", text: "Carregando…" };
  if (item.entry) return { name: item.entry.counterparty, text: says(item), entry: item.entry.excluded ? "out" : "filled" };
  if (item.pending) return { name: titleOf(item.pending), text: says(item), entry: item.pending.discarded_by ? "out" : "pale" };
  if (item.previsto) {
    const entry = { waiting: "pale", confirmed: "filled", dismissed: "out" } as const;
    return { name: item.previsto.name, text: previstoSaid(item.previsto, chat), entry: entry[item.previsto.state] };
  }
  if (item.conferencia) return { name: "Conferência de extratos", text: contasOf(item.conferencia) };
  if (item.saving) return { name: item.saving.name, text: savingSaid(item.saving), entry: item.saving.excluded ? "out" : "filled" };
  return { name: chat.mine(item) ? "Você" : (item.author?.name ?? "nheww"), text: says(item) };
}

const contasOf = ({ extratos, readings, undone_by }: ConferenciaShown) =>
  list.format([...extratos.map(({ conta }) => conta), ...readings.map(({ conta, file }) => conta ?? file)]) +
  (undone_by === null ? "" : ", desfeita");

/** One line for each kind of item, added by the ticket that brings it to the app. */
function says(item: Item): string {
  if (item.entry) return amountAndCategory(item.entry);
  if (item.pending) return amountAndState(item.pending);
  if (item.deleted) return DELETED;
  if (item.audio && !item.text) return saysAudio(item.audio);
  return shorten(withFiles(inLine(item), item.files));
}

/** "Foto: almoço de ontem", "2 fotos e fatura.pdf", "Comprovante apagado" */
export function withFiles(text: string, files: Pick<File, "kind" | "name" | "erased">[]): string {
  const there = files.filter(({ erased }) => !erased);
  const erased = files.length - there.length;
  const pictures = there.filter(({ kind }) => kind === "image").length;
  const documents = there.filter(({ kind }) => kind === "document").map(({ name }) => name ?? "Documento");
  const what = [
    pictures === 1 ? "Foto" : pictures ? `${pictures} fotos` : "",
    ...documents,
    erased === 1 ? "Comprovante apagado" : erased ? `${erased} comprovantes apagados` : "",
  ];
  return [list.format(what.filter(Boolean)), text].filter(Boolean).join(": ");
}

/** An estorno is told from a purchase by its word. */
export const amountOf = ({ kind, amount }: Pick<Entry | Pending, "kind" | "amount">): string =>
  `R$ ${amount}${kind === "refund" ? " de estorno" : ""}`;

function amountAndCategory(entry: Entry): string {
  const { category, excluded } = entry;
  return [amountOf(entry), category, excluded && "excluído"].filter(Boolean).join(", ");
}

/** The day of a lançamento, pending or not, when it is not the one of the message it came from: one that
 * was misunderstood is then noticed at once. In words of today, for the line and for who listens. */
export function otherDay(item: Item, today: string): string | null {
  const date = (item.entry ?? item.pending)?.date;
  return date && date !== dayOf(item.message_at) ? daySaid(date, today) : null;
}

/** What a pending lançamento is called with what is known of it. */
export function titleOf({ counterparty, description, category }: Pending): string {
  return counterparty ?? description ?? category ?? "Lançamento";
}

function amountAndState(pending: Pending): string {
  const state = pending.discarded_by ? "descartado" : "ainda não registrado";
  return [pending.amount && amountOf(pending), state].filter(Boolean).join(", ");
}

// What nheww writes over the line of a lançamento when all there is to say is that it was done (engine.py, prompts.py).
const ONLY_DONE = /^✅ (Registrei [^.:,\n]+(, [^.:,\n]+)?|(Atualizei|Restaurei) o lançamento|Salvei os lançamentos)\.$/;

/** What a screen reader says of an item that arrives, of a pending lançamento that is settled, and
 * of an audio that has its words. Nothing where the line that comes with it says the same and more. */
export function announce(item: Item, today: string): string {
  const { author, entry, pending, text, files, audio, deleted } = item;
  if (deleted) return `${author?.name}: ${DELETED}`;
  const day = otherDay(item, today);
  const when = day ? `, ${day}` : "";
  if (pending) return `${titleOf(pending)}${when}, ${amountAndState(pending)}. ${text}`.trim();
  if (item.previsto) return `${text}.`;
  if (item.saving) return text;
  if (audio) return `${author?.name ?? "nheww"}: ${text || saysAudio(audio)}`;
  if (!entry && !author && ONLY_DONE.test(text)) return "";
  if (!entry) return `${author?.name ?? "nheww"}: ${withFiles(inLine(item), files)}`;
  const done = entry.done === "a excluir" ? "para excluir" : entry.done;
  if (item.by) return `${item.by.name} adicionou: ${entry.counterparty}${when}, ${amountAndCategory(entry)}`;
  return `Lançamento ${done}: ${entry.counterparty}${when}, ${amountAndCategory(entry)}`;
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
