// Searching the conversa, as this device has it: what is being looked for and what was found. The program
// does the finding (search.py). It is kept in memory alone, and is empty again once the person leaves the
// search: what they looked for is in no address and in no storage.
import { find, Refused } from "./api";
import type { Result } from "./api-types";
import type { Chat } from "./chat";
import { inTheMiddle } from "./update";

const PAUSE = 200; // ms without a key before what was typed is looked for

export const keyOf = ({ place, file }: Result) => `${place}-${file ?? ""}`;

export class Finder {
  typed = "";
  /** What `results` answers. They stay until the next answer is here. */
  asked = "";
  results: Result[] | null = null;
  count = 0;
  /** The words as the program looked for them (`Finds.words`). */
  words: string[] = [];
  problem: Refused | null = null;
  /** The result the person went to last, and how far down the list they were. */
  opened: string | null = null;
  scrolled = 0;
  private before: number | null = null;
  private trip = 0; // an answer to another one than the last came too late
  private looking: string | null = null; // the words on their way
  private loading: number | null = null; // the trip whose next round is on its way
  private timer: ReturnType<typeof setTimeout> | undefined;
  private readonly watchers = new Set<() => void>();

  constructor(private readonly chat: Chat) {}

  watch(changed: () => void) {
    this.watchers.add(changed);
    return () => void this.watchers.delete(changed);
  }

  private changed() {
    for (const watcher of this.watchers) watcher();
  }

  get more(): boolean {
    return this.before !== null;
  }

  /** What was typed has no answer yet. */
  get waits(): boolean {
    return this.typed.trim() !== this.asked;
  }

  type(typed: string) {
    this.typed = typed;
    inTheMiddle("searching", typed !== ""); // no address has it, and a reload would lose it
    clearTimeout(this.timer);
    if (typed.trim()) this.timer = setTimeout(this.look, PAUSE);
    else this.empty();
    this.changed();
  }

  /** Ask for what is typed now, unless it is what is there. */
  look = () => {
    clearTimeout(this.timer);
    const words = this.typed.trim();
    if (!words || words === this.looking) return;
    if (!this.waits && this.looking !== null) this.trip++; // back at what is there: the answer is not wanted
    this.looking = null;
    if (!this.waits || this.withoutConnection) return;
    this.looking = words;
    const trip = ++this.trip;
    void this.ask(trip, words, null, (found) => {
      this.asked = words;
      this.looking = null;
      this.results = found.results;
      this.words = found.words;
      // The person may have gone to one before this answer was here, and comes back to it.
      if (!found.results.some((one) => keyOf(one) === this.opened)) this.opened = null;
      this.scrolled = 0;
    });
  };

  /** The next round, one at a time. */
  next = () => {
    const { before, results } = this;
    if (before === null || this.loading === this.trip || this.waits || this.withoutConnection) return;
    this.loading = this.trip;
    void this.ask(this.trip, this.asked, before, (found) => {
      const there = new Set(results!.map(keyOf));
      this.results = [...results!, ...found.results.filter((one) => !there.has(keyOf(one)))];
    });
  };

  retry = () => {
    this.problem = null;
    if (this.waits) this.look();
    else this.next();
    this.changed();
  };

  /** The person left the search. */
  empty() {
    clearTimeout(this.timer);
    this.trip++;
    inTheMiddle("searching", false);
    this.looking = this.loading = null;
    this.typed = this.asked = "";
    this.results = this.problem = this.opened = this.before = null;
    this.words = [];
    this.count = this.scrolled = 0;
    this.changed();
  }

  get withoutConnection(): boolean {
    return this.chat.offline && !this.chat.connected;
  }

  private async ask(trip: number, words: string, before: number | null, take: (found: Awaited<ReturnType<typeof find>>) => void) {
    try {
      const found = await find({ words, before });
      if (trip !== this.trip) return;
      this.loading = null;
      take(found);
      this.count = found.count;
      this.before = found.before;
      this.problem = null;
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      if (trip !== this.trip) return;
      this.loading = this.looking = null;
      this.problem = problem;
    }
    this.changed();
  }
}

// --- the words in a text of the page ----------------------------------------------------------------

const plain = new Map<string, string>();

/** A character as the program compares it (`fold` in search.py): small, without its accent. */
function fold(char: string): string {
  let folded = plain.get(char);
  if (folded === undefined) {
    folded = char.normalize("NFKD").toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "");
    plain.set(char, folded);
  }
  return folded;
}

/** Where a text has one of the words, from its beginning: the same rule as `Word` in search.py. */
function matches(text: string, words: string[]): [number, number][] {
  let folded = "";
  const from: number[] = []; // of each folded character: where it is in the text
  const to: number[] = [];
  let at = 0;
  for (const char of text) {
    const piece = fold(char);
    if (piece) {
      for (let n = 0; n < piece.length; n++) {
        from.push(at);
        to.push(at + char.length);
      }
    } else if (to.length) to[to.length - 1] = at + char.length; // an accent by itself
    folded += piece;
    at += char.length;
  }
  const ways = words.map((word) => {
    const digit = /^\p{Nd}/u.test(word) ? String.raw`(?<!\p{Nd}[.,])` : "";
    const start = /^[\p{L}\p{N}]/u.test(word) ? String.raw`(?<![\p{L}\p{N}])` : "";
    return start + digit + word.replace(/[\\^$.*+?()[\]{}|]/g, String.raw`\$&`);
  });
  if (!ways.length) return [];
  return [...folded.matchAll(new RegExp(ways.join("|"), "gu"))].map((found) => [
    from[found.index]!,
    to[found.index + found[0].length - 1]!,
  ]);
}

// What is around an item and not in it
const APART = ".hidden, .time, .who, .by, .quote, .reactions, .react, .reply, .options, .actions";

/** The words in the item at a place, as ranges of the page. */
export function rangesIn(row: Element, words: string[]): Range[] {
  const ranges: Range[] = [];
  const texts = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const node = texts.currentNode as Text;
    if (node.parentElement!.closest(APART)) continue;
    for (const [start, end] of matches(node.data, words)) {
      const range = document.createRange();
      range.setStart(node, start);
      range.setEnd(node, end);
      ranges.push(range);
    }
  }
  return ranges;
}
