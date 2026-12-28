// The conversa as this device has it: what was said, what still has to be sent, and the
// connection that keeps it up to date. It lives for as long as the person is logged in, whatever
// page is open; the page (conversa.tsx) shows it and is told when it changed.
import { conversa, live, older, Refused, write } from "./api";
import type { Item, News, Person } from "./api-types";
import { Kept, type Waiting } from "./kept";

// The program says something at least every 15 s (BEAT in web/conversa.py).
const SILENCE = 40_000; // the connection is dead, whatever the browser thinks
const ASLEEP = 25_000; // the device was not listening: what comes now is what was missed
const LONGEST_PAUSE = 15_000; // between two attempts
const NEVER_ACCEPTED = [413, 415, 422];

/** The pause before trying again, longer every time. It can be cut short. */
class Pause {
  private next = 1000;
  private skip = false;
  private end = () => {};

  async wait() {
    if (this.skip) {
      this.skip = false;
      return;
    }
    await new Promise<void>((resolve) => {
      const timer = setTimeout(resolve, this.next);
      this.end = () => {
        clearTimeout(timer);
        resolve();
      };
    });
    this.skip = false;
    this.next = Math.min(this.next * 2, LONGEST_PAUSE);
  }

  /** Try now: the pause that is on is over, or the next one does not begin. */
  cut() {
    this.next = 1000;
    this.skip = true;
    this.end();
  }

  worked() {
    this.next = 1000;
    this.skip = false;
  }
}

export class Chat {
  people: Person[] = [];
  /** What was said, by place, without holes from the oldest one loaded to the newest. */
  items: Item[] = [];
  /** What this person wrote and the program does not have yet. */
  waiting: Waiting[];
  /** The conversa was opened; until then `items` says nothing. */
  open = false;
  /** There are older messages than the ones in `items`. */
  more = false;
  connected = false;
  /** The place of the first message that was unread when the conversa was last opened. */
  mark: number | null = null;
  /** How many times the conversa was opened: also when the person comes back to it, or the
   * device to the network. */
  openings = 0;
  /** A message the program did not accept, back to be written again. */
  returned: { error: string } | null = null;
  /** The last message that arrived from someone else, for a screen reader. */
  arrived: Item | null = null;

  readonly kept: Kept;
  private readonly known = new Map<number, Item>();
  private before: number | null = null;
  private at = 0; // the feed goes on from here
  private lastRead: number | null;
  private heard = 0; // when the program last said something
  private line = new AbortController();
  private silence: ReturnType<typeof setTimeout> | undefined;
  private readonly listening = new Pause();
  private readonly sending = new Pause();
  private delivering = false;
  private loading = false;
  private stopped = false;
  private readonly watchers = new Set<() => void>();

  constructor(readonly person: Person) {
    this.kept = new Kept(person.id);
    this.waiting = this.kept.waiting();
    this.lastRead = this.kept.read;
  }

  /** -> what stops it. */
  start(): () => void {
    const back = () => {
      if (document.visibilityState !== "visible") return;
      this.resume();
      // A phone that slept may still believe in a connection that is long gone.
      if (Date.now() - this.heard > ASLEEP) this.line.abort();
      this.tryNow();
    };
    const online = () => this.tryNow();
    const offline = () => this.line.abort();
    document.addEventListener("visibilitychange", back);
    addEventListener("online", online);
    addEventListener("offline", offline);
    void this.listen();
    void this.deliver();
    return () => {
      this.stopped = true;
      document.removeEventListener("visibilitychange", back);
      removeEventListener("online", online);
      removeEventListener("offline", offline);
      clearTimeout(this.silence);
      this.line.abort();
      this.tryNow();
    };
  }

  watch(watcher: () => void): () => void {
    this.watchers.add(watcher);
    return () => this.watchers.delete(watcher);
  }

  private changed() {
    for (const watcher of this.watchers) watcher();
  }

  private tryNow() {
    this.listening.cut();
    this.sending.cut();
  }

  // --- listening ---------------------------------------------------------------------------

  private async listen() {
    while (!this.stopped) {
      this.line = new AbortController();
      this.stillAlive();
      try {
        if (!this.open) await this.load();
        let first = true;
        for await (const news of live(this.at, this.line.signal)) {
          if (this.stopped) return;
          const missed = first || Date.now() - this.heard > ASLEEP;
          first = false;
          this.stillAlive();
          this.listening.worked();
          if (!this.connected) {
            this.connected = true;
            this.sending.cut();
            this.changed();
          }
          if (news.at < this.at) {
            this.open = false; // another conversa: a copy of the database was restored
            break;
          }
          this.take(news, missed);
        }
      } catch (problem) {
        if (!(problem instanceof Refused)) throw problem;
      }
      this.line.abort(); // also when it was left with the connection still open
      if (this.stopped) return;
      this.connected = false;
      this.changed();
      await this.listening.wait();
    }
  }

  private stillAlive() {
    this.heard = Date.now();
    clearTimeout(this.silence);
    this.silence = setTimeout(() => this.line.abort(), SILENCE);
  }

  private async load() {
    const opening = await conversa(this.lastRead);
    if (this.stopped) return;
    this.known.clear();
    this.people = opening.people;
    this.before = opening.before;
    this.at = opening.at;
    this.open = true;
    this.merge(opening.items);
    const last = this.items.at(-1)?.id ?? 0;
    // On a device that never showed the conversa, what is there is not news.
    this.setRead(Math.min(this.lastRead ?? last, last));
    this.opened();
  }

  private take(news: News, missed: boolean) {
    this.at = news.at;
    if (!news.items.length) return;
    const had = this.items.at(-1)?.id ?? 0;
    this.merge(news.items);
    const fresh = news.items.filter((item) => item.id > had && !this.mine(item));
    this.arrived = fresh.at(-1) ?? this.arrived;
    if (missed && fresh.length) this.opened();
    else this.changed();
  }

  private merge(items: Item[]) {
    for (const item of items) {
      if ((this.known.get(item.id)?.changed ?? 0) < item.changed) this.known.set(item.id, item);
      if (this.mine(item) && item.key) this.kept.sent(item.key);
    }
    // One older than what is loaded is known, and shown when its page is: a page that was on its
    // way when the item changed would bring it as it was.
    this.items = [...this.known.values()]
      .filter((item) => item.id >= (this.before ?? 0))
      .sort((a, b) => a.id - b.id);
    this.more = this.before !== null;
    const sent = new Set(items.filter((item) => this.mine(item)).map((item) => item.key));
    this.waiting = this.waiting.filter((message) => !sent.has(message.key));
  }

  mine(item: Item): boolean {
    return item.author?.id === this.person.id;
  }

  /** Load the page before the oldest message there is. */
  async older() {
    if (this.before === null || this.loading) return;
    this.loading = true;
    try {
      const page = await older(this.before);
      this.before = page.before;
      this.merge(page.items);
      this.changed();
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      // Scrolling asks again.
    } finally {
      this.loading = false;
    }
  }

  // --- reading -------------------------------------------------------------------------------

  /** The messages of others that were not on the screen yet. */
  get unread(): number {
    const read = this.lastRead ?? 0;
    return this.items.filter((item) => item.id > read && !this.mine(item)).length;
  }

  /** Is this place among the ones not read yet? */
  isUnread(place: number): boolean {
    return place > (this.lastRead ?? 0);
  }

  /** The person has read up to this place. */
  seen(place: number) {
    if (!this.isUnread(place)) return;
    this.setRead(place);
    this.changed();
  }

  /** The person came back to the conversa. */
  resume() {
    if (!this.open) return;
    // Another tab may have shown more meanwhile.
    this.setRead(Math.max(this.lastRead ?? 0, this.kept.read ?? 0));
    this.opened();
  }

  private setRead(place: number) {
    this.lastRead = place;
    this.kept.read = place;
  }

  private opened() {
    const first = this.items.find((item) => this.isUnread(item.id) && !this.mine(item));
    // After a very long time away the first one is on a page that is not loaded.
    const certain = this.before === null || !this.isUnread(this.before);
    this.mark = first && certain ? first.id : null;
    this.openings++;
    this.changed();
  }

  // --- writing -------------------------------------------------------------------------------

  write(text: string) {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    const key = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    // Two written in the same millisecond keep their order.
    const at = Math.max(Date.now(), (this.waiting.at(-1)?.at ?? 0) + 1);
    const message = { key, text, at };
    this.kept.wait(message);
    this.waiting = [...this.waiting, message];
    this.mark = null;
    this.returned = null;
    this.changed();
    void this.deliver();
  }

  /** Send what is waiting, one at a time and in order, until nothing is. */
  private async deliver() {
    if (this.delivering) return;
    this.delivering = true;
    try {
      while (!this.stopped && this.waiting.length) {
        const { key, text } = this.waiting[0]!;
        try {
          this.merge([await write({ key, text })]);
          this.sending.worked();
          this.changed();
        } catch (problem) {
          if (!(problem instanceof Refused)) throw problem;
          if (NEVER_ACCEPTED.includes(problem.status)) this.giveBack(key, text, problem.message);
          else if (!this.stopped) await this.sending.wait();
        }
      }
    } finally {
      this.delivering = false;
    }
  }

  private giveBack(key: string, text: string, error: string) {
    this.kept.sent(key);
    this.waiting = this.waiting.filter((message) => message.key !== key);
    this.kept.draft = [text, this.kept.draft].filter(Boolean).join("\n");
    this.returned = { error };
    this.changed();
  }
}
