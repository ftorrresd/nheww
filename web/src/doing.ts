// What people are doing in the conversa at this moment: telling it, and saying it. Only that they
// do it is told, never a word of what they write.
import { doing, Refused } from "./api";
import type { Person, PersonDoing } from "./api-types";

type Activity = PersonDoing["what"];

// The program believes it for 6 s (STILL_AT_IT in store.py).
const EVERY = 4000;

/** For one and for several. Another activity ("gravando áudio…", #13) needs only its words here, and
 * a call of `Doing.tells` while it lasts. */
const WORDS: Record<Activity, [string, string]> = {
  writing: ["está digitando…", "estão digitando…"],
};

const names = new Intl.ListFormat("pt-BR");

export class Doing {
  private last = -Infinity;

  /** This person is at it. Call it as often as it is true: it is told now and then. */
  tells(what: Activity) {
    if (performance.now() - this.last < EVERY) return;
    this.last = performance.now();
    doing({ what }).catch((problem) => {
      if (!(problem instanceof Refused)) throw problem; // not worth telling later
    });
  }

  /** What came of it was sent, and the program knows that by itself. The next time is a new one. */
  over() {
    this.last = -Infinity;
  }
}

/** "Ana e nheww estão digitando…", or nothing. */
export function saysDoing(
  others: PersonDoing[],
  people: Person[],
  working: boolean, // nheww
): string {
  const by = new Map<Activity, string[]>();
  const add = (what: Activity, name: string) => by.set(what, [...(by.get(what) ?? []), name]);
  for (const { person, what } of others) {
    const name = people.find(({ id }) => id === person)?.name;
    if (name && what in WORDS) add(what, name); // the program may be newer than this page
  }
  if (working) add("writing", "nheww");
  return [...by]
    .map(([what, who]) => `${names.format(who)} ${WORDS[what][who.length > 1 ? 1 : 0]}`)
    .join(" ");
}
