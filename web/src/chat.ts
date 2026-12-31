// The conversa as this device has it: what was said, what still has to be sent, and the
// connection that keeps it up to date. It lives for as long as the person is logged in, whatever
// page is open; the page (conversa.tsx) shows it and is told when it changed.
import {
  around,
  conversa,
  discard,
  erase,
  live,
  mine,
  newer,
  older,
  react,
  Refused,
  tap,
  upload,
  write,
} from "./api";
import type { Item, Mine, News, Person, PersonDoing, PersonReach, Piece } from "./api-types";
import { aheadBy, setAhead, setClock, today } from "./clock";
import { Doing } from "./doing";
import type { Chosen, Kept, Raw, Tap, Waiting } from "./kept";
import { Telling } from "./reach";
import { Recorder } from "./recorder";
import type { Tick } from "./ticks";
import { inTheMiddle, lookForNewVersion } from "./update";

// The program says something at least every 15 s (BEAT in web/conversa.py).
const SILENCE = 40_000; // the connection is dead, whatever the browser thinks
const ASLEEP = 25_000; // the device was not listening: what comes now is what was missed
const LONGEST_PAUSE = 15_000; // between two attempts
const KEPT = 50; // messages that stay on the device, to be there without a connection
const MARKED = 1500; // how long the message one went to stands out
const COMPLAINT = 5000; // how long it is said that one could not go
const NEVER_ACCEPTED = [413, 415, 422];
const OWN = 10; // pictures of some 1 MB each, and as many as one message can have
const GONE = 409; // the program no longer has a file that was sent
const TOO_LATE = 409; // someone else answered before
const NOT_RECEIVED = "Não recebi o que você compartilhou. Compartilhe de novo.";
const FILLING = 1000; // longer than the row takes to fill (styles/lancamento.css)

/** The pause before trying again, longer every time. It can be cut short. */
class Pause {
  private next = 1000;
  private skip = false;
  private end = () => {};

  /** `timed` false: until it is cut short. */
  async wait(timed = true) {
    if (this.skip) {
      this.skip = false;
      return;
    }
    await new Promise<void>((resolve) => {
      const timer = timed ? setTimeout(resolve, this.next) : undefined;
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

/** A stretch of the conversa that is loaded without holes, between two places; null is the end
 * of the conversa on that side. */
interface Stretch {
  before: number | null;
  after: number | null;
  loading: boolean;
}

/** Something this person sent, as the up arrow brings it back. */
export interface Sent {
  place: number; // Infinity: the program does not have it yet
  key?: string | null;
  text: string;
}

const stretch = (before: number | null, after: number | null): Stretch => ({
  before,
  after,
  loading: false,
});

export class Chat {
  people: Person[] = [];
  /** What was said, by place, without holes: up to the newest, unless `inPast`. */
  items: Item[] = [];
  /** What this person wrote and the program does not have yet. */
  waiting: Waiting[];
  /** The answers this person tapped and the program does not have yet. */
  taps: Tap[];
  /** The places of the lançamentos that were pending, or a previsto, until a moment ago. */
  filled = new Set<number>();
  /** The conversa was opened; until then `items` is what this device had kept. */
  open = false;
  /** There are older messages than the ones in `items`. */
  more = false;
  connected = false;
  /** The last attempt to connect failed, or the device says that it has no network. */
  offline = false;
  /** The place of the first message that was unread when the conversa was last opened. */
  mark: number | null = null;
  /** How many times the conversa was opened: also when the person comes back to it, or the
   * device to the network. */
  openings = 0;
  /** A message the program did not accept, back to be written again. */
  returned: { error: string } | null = null;
  /** The place of the message that the one being written replies to. */
  reply: number | null;
  /** The message the person went to. It stands out for a moment. */
  goal: { place: number } | null = null;
  /** Why going to a message did not work, for a moment. */
  lost: string | null = null;
  /** What arrived last from someone else, for a screen reader. */
  arrived: Item[] = [];
  /** What goes with the message being written, and how many more are being made ready. */
  chosen: Chosen[] = [];
  inPreparation = 0;
  /** Files another app shared, or that a page before this one did not finish, for attach.tsx. */
  raw: Raw[] = [];
  /** Something in the message being written came from another app. */
  fromOutside = false;
  /** How much of the files of a message has gone, from 0 to 1, while they are being sent. */
  readonly progress = new Map<string, number>();
  /** The pictures this page sent, by the key of their message and in the place each has in it: they
   * are not fetched back. Only the latest: the app stays open for days, and this is its memory. */
  readonly own = new Map<string, (Blob | undefined)[]>();
  /** nheww is working on somebody's message. Known only while connected. */
  working = false;
  /** What the others are doing. Likewise. */
  doing: PersonDoing[] = [];
  /** What this person is doing. */
  readonly mineDoing = new Doing();
  /** The audio that is being recorded, if any. */
  readonly recorder = new Recorder(this);
  /** How far each person has the conversa, on any of their devices. */
  reached: PersonReach[];
  /** What the feed last said of the figures: they are up to date with these two (painel.ts). */
  ledger = 0;
  today = "";
  /** On a phone the Painel lies over the conversa: what arrives is not being read. */
  covered = false;

  private readonly known = new Map<number, Item>();
  private latest: Item[] = []; // the newest messages, also while `items` are older ones
  private newest = stretch(null, null);
  private past: Stretch | null = null; // around an old message, far from the newest
  /** What this person sent before the newest messages, as far back as the arrow went. */
  private sentEarlier: Mine | null = null;
  private fetching: Promise<boolean> | null = null; // more of it is on its way
  private wanted: number | null = null; // where a notification leads, until it is shown
  private trip = 0; // to the last message the person asked for
  private at = 0; // the feed goes on from here
  private asked?: number; // when the person began to write
  private restored = ""; // which conversa it is: another one after a copy was put back
  private lastRead: number | null;
  private old = 0; // up to here nothing is news, read or not: it was there before this person was
  private readonly telling = new Telling(() =>
    this.connected && this.open
      ? { delivered: this.latest.at(-1)?.id ?? 0, read: this.lastRead ?? 0 }
      : null,
  );
  private heard = 0; // when the program last said something
  private line = new AbortController();
  private silence: ReturnType<typeof setTimeout> | undefined;
  private readonly listening = new Pause();
  private readonly sending = new Pause();
  private readonly tapping = new Pause();
  private choosing = false;
  private delivering = false;
  private stopped = false;
  private readonly watchers = new Set<() => void>();

  constructor(
    readonly person: Person,
    readonly kept: Kept,
  ) {
    this.waiting = kept.waiting;
    this.taps = kept.taps;
    this.lastRead = kept.read;
    this.reply = kept.reply;
    this.chosen = kept.attached;
    if (kept.audio) this.recorder.resume(kept.audio);
    this.reached = kept.reached;
    if (kept.last) {
      this.people = kept.last.people;
      this.newest = stretch(kept.last.items[0]?.id ?? null, null); // there may be older ones
      this.merge(kept.last);
    }
  }

  /** The day it is in the casa: as the program says, and without it by the time that has passed since. */
  get day(): string {
    return (this.connected && this.today) || today();
  }

  /** -> what stops it. */
  start(): () => void {
    const back = () => {
      if (document.visibilityState !== "visible") {
        void this.telling.tell();
        return;
      }
      this.resume();
      // A phone that slept may still believe in a connection that is long gone.
      if (Date.now() - this.heard > ASLEEP) this.line.abort();
      this.tryNow();
    };
    const online = () => this.tryNow();
    const offline = () => {
      this.offline = true;
      this.line.abort();
      this.changed();
    };
    document.addEventListener("visibilitychange", back);
    addEventListener("online", online);
    addEventListener("offline", offline);
    inTheMiddle("chosen", this.chosen.length > 0);
    void this.listen();
    void this.deliver();
    void this.deliverTaps();
    return () => {
      this.stopped = true;
      inTheMiddle("chosen", false);
      this.recorder.cancel();
      document.removeEventListener("visibilitychange", back);
      removeEventListener("online", online);
      removeEventListener("offline", offline);
      clearTimeout(this.silence);
      this.telling.stop();
      this.line.abort();
      this.tryNow();
    };
  }

  watch(watcher: () => void): () => void {
    this.watchers.add(watcher);
    return () => this.watchers.delete(watcher);
  }

  private changed() {
    this.telling.look();
    for (const watcher of this.watchers) watcher();
  }

  private tryNow() {
    this.listening.cut();
    this.sending.cut();
    this.tapping.cut();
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
          // Not of a later one: it may have waited here while the phone slept.
          if (first) setAhead((this.kept.ahead = aheadBy(news.now)));
          const missed = first || Date.now() - this.heard > ASLEEP;
          first = false;
          this.stillAlive();
          this.listening.worked();
          if (!this.connected) {
            this.connected = true;
            this.offline = false;
            void lookForNewVersion(); // nheww stops and starts to change version
            this.sending.cut();
            this.tapping.cut();
            this.changed();
            void this.recall();
          }
          if (news.at < this.at || news.restored !== this.restored) {
            this.open = false; // another conversa: a copy of the database was restored
            break;
          }
          this.take(news, missed);
          if (missed) this.goWanted();
        }
      } catch (problem) {
        if (!(problem instanceof Refused)) throw problem;
      }
      this.line.abort(); // also when it was left with the connection still open
      if (this.stopped) return;
      this.offline = !this.connected || !navigator.onLine;
      this.connected = false;
      this.working = false;
      this.doing = [];
      this.changed();
      this.goWanted();
      // A device has few feeds (DEVICE_FEEDS in web/conversa.py), and the oldest gives way. A page
      // nobody looks at does not take its place back until someone does (`back`, above).
      await this.listening.wait(document.visibilityState === "visible");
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
    this.newest = stretch(opening.before, null);
    this.past = null;
    this.sentEarlier = null;
    this.trip++;
    this.at = opening.at;
    this.restored = opening.restored;
    this.open = true;
    this.merge(opening);
    this.keep();
    this.hear(opening.reached);
    const mine = this.reachOf(this.person.id);
    this.telling.heard(mine, true);
    const last = this.latest.at(-1)?.id ?? 0;
    // To someone who never saw the conversa, what is there is not news. It is not read either,
    // until it is on the screen.
    if (this.lastRead === null && !mine.read && last) this.old = last;
    else this.setRead(Math.min(Math.max(this.lastRead ?? 0, mine.read), last));
    this.opened();
  }

  private take(news: News, missed: boolean) {
    this.at = news.at;
    this.kept.timezone = news.timezone;
    setClock(news.timezone);
    const { working, ledger, today } = this;
    this.working = news.working;
    this.ledger = news.ledger;
    this.today = news.today;
    const others = [this.doing, this.reached, this.people];
    this.doing = news.doing;
    this.people = news.people;
    this.hear(news.reached);
    const mine = this.reachOf(this.person.id);
    this.telling.heard(mine);
    if (mine.read > (this.lastRead ?? 0)) this.setRead(mine.read); // on another device
    if (!news.items.length) {
      const same =
        working === news.working &&
        ledger === news.ledger &&
        today === news.today &&
        JSON.stringify(others) === JSON.stringify([this.doing, this.reached, this.people]);
      if (!same) this.changed();
      this.telling.look(); // what could not be told before
      return;
    }
    const had = this.latest.at(-1)?.id ?? 0;
    const settled = this.merge(news);
    this.keep();
    const fresh = news.items.filter((item) => item.id > had && !this.did(item));
    // Of a long absence only the last one: nobody listens to all of them.
    const told = [...settled, ...fresh];
    if (told.length) this.arrived = missed ? told.slice(-1) : told;
    if (missed && fresh.length) this.opened();
    else this.changed();
  }

  /** Leave the last messages on the device, with the ones that are quoted there or in what still
   * has to be sent. */
  private keep() {
    if (!this.open) return;
    const items = this.latest.slice(-KEPT);
    const quoted = new Map<number, Item>();
    const quote = (place: number | null | undefined) => {
      const item = place ? this.known.get(place) : undefined;
      if (item && !items.includes(item)) quoted.set(item.id, item);
    };
    for (const item of items) quote(item.quote);
    for (const message of this.waiting) quote(message.reply_to);
    quote(this.reply);
    this.kept.keepLast({ people: this.people, items, quoted: [...quoted.values()] });
  }

  /** -> the lançamentos among them that were pending here, or expected, and were recorded or given up, and the
   * audios that came to something. */
  private merge({ items, quoted }: Piece): Item[] {
    const settled = items.filter((item) => {
      const known = this.known.get(item.id);
      if (known?.audio && item.audio && known.changed < item.changed) {
        const { state } = item.audio;
        return state !== known.audio.state && state !== "waiting" && state !== "later";
      }
      if (known?.previsto) return item.entry !== null;
      const before = known?.pending;
      return before && !before.discarded_by && (!item.pending || item.pending.discarded_by);
    });
    this.fill(settled.filter((item) => item.entry).map((item) => item.id));
    for (const item of [...items, ...quoted]) {
      if ((this.known.get(item.id)?.changed ?? 0) < item.changed) this.known.set(item.id, item);
      const waited = this.mine(item) && this.waiting.some((message) => message.key === item.key);
      if (waited) this.kept.sent(item.key!);
      if (item.deleted) this.own.delete(item.key!);
      else if (this.mine(item) && this.kept.calledBack.includes(item.key!)) this.takeAway(item.id);
    }
    this.arrived = this.arrived.filter((item) => !this.known.get(item.id)?.deleted);
    this.arrange();
    const sent = new Set(items.filter((item) => this.mine(item)).map((item) => item.key));
    for (const key of sent) this.progress.delete(key!);
    this.waiting = this.waiting.filter((message) => !sent.has(message.key));
    return settled;
  }

  /** Their coins fill, once. */
  private fill(places: number[]) {
    if (!places.length) return;
    this.filled = new Set([...this.filled, ...places]);
    setTimeout(() => {
      this.filled = new Set([...this.filled].filter((place) => !places.includes(place)));
      this.changed();
    }, FILLING);
  }

  /** One that is in no stretch is known, and shown when its page is: a page that was on its way
   * when the item changed would bring it as it was, and a quote shows it already. */
  private arrange() {
    const known = [...this.known.values()].sort((a, b) => a.id - b.id);
    const within = ({ before, after }: Stretch) =>
      known.filter(({ id }) => id >= (before ?? 0) && id <= (after ?? Infinity));
    this.latest = within(this.newest);
    this.items = this.past ? within(this.past) : this.latest;
    this.more = this.open && (this.past ?? this.newest).before !== null;
  }

  mine(item: Item): boolean {
    return item.author?.id === this.person.id;
  }

  /** It is no news to this person: they wrote it, or added it with the form. */
  private did(item: Item): boolean {
    return this.mine(item) || item.by?.id === this.person.id;
  }

  /** Load the page before the oldest message there is. */
  older = () =>
    this.extend(async (loaded) => {
      if (loaded.before === null) return null;
      const page = await older(loaded.before);
      loaded.before = page.before;
      return page;
    });

  /** Load the page after the last one, when that is not the newest. */
  newer = () =>
    this.extend(async (loaded) => {
      if (loaded.after === null) return null;
      const page = await newer(loaded.after);
      loaded.after = page.after;
      return page;
    });

  /** -> whether it could be loaded; null when there was nothing to load, or it is on its way. */
  private async extend(load: (loaded: Stretch) => Promise<Piece | null>): Promise<boolean | null> {
    const loaded = this.past ?? this.newest;
    if (!this.open || loaded.loading) return null;
    loaded.loading = true;
    try {
      const page = await load(loaded);
      // The person may have left it, or the conversa may be another one by now.
      if (!page || (loaded !== this.past && loaded !== this.newest)) return null;
      this.join();
      this.merge(page);
      this.changed();
      return true;
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      return false;
    } finally {
      loaded.loading = false;
    }
  }

  // --- going to a message --------------------------------------------------------------------

  /** `items` are older ones, and there are others between them and the newest. */
  get inPast(): boolean {
    return this.past !== null;
  }

  /** Any item this device has heard of, as it is now. */
  original(place: number): Item | undefined {
    return this.known.get(place);
  }

  /** The latest change to a lançamento that this device has heard of. */
  revisionOf(number: number): number | undefined {
    const heard = [...this.known.values()].filter(({ entry }) => entry?.number === number);
    return heard.length ? Math.max(...heard.map(({ entry }) => entry!.revision)) : undefined;
  }

  /** The same of what was put into a meta. */
  savingRevision(number: number): number | undefined {
    const heard = [...this.known.values()].filter(({ saving }) => saving?.number === number);
    return heard.length ? Math.max(...heard.map(({ saving }) => saving!.revision)) : undefined;
  }

  /** Go to a message. One that is far from what is loaded comes with the ones around it, and
   * what lies in between only when the person scrolls there. */
  async show(place: number) {
    const trip = ++this.trip;
    if (this.wanted !== place) this.wanted = null; // the person chose to go elsewhere
    const among = (items: Item[]) => items.some((item) => item.id === place);
    this.lost = null;
    if (!among(this.items)) {
      if (among(this.latest)) this.past = null;
      else {
        try {
          const page = await around(place);
          if (trip !== this.trip) return;
          this.past = stretch(page.before, page.after);
          this.join();
          this.merge(page);
        } catch (problem) {
          if (!(problem instanceof Refused)) throw problem;
          if (trip !== this.trip) return;
          if (problem.status === 0 && this.wanted === place) return; // once there is a connection
          this.wanted = null;
          this.complain(problem.message);
          return;
        }
      }
      this.arrange();
    }
    this.wanted = null;
    const goal = { place };
    this.goal = goal;
    this.changed();
    setTimeout(() => {
      if (this.goal !== goal) return;
      this.goal = null;
      this.changed();
    }, MARKED);
  }

  /** Go to a message as soon as it can be done: when a notification is tapped the app may only be
   * opening, or the phone may have no network yet. */
  goTo(place: number) {
    this.wanted = place;
    if (this.connected || this.offline) this.goWanted();
  }

  private goWanted() {
    const place = this.wanted;
    if (place === null) return;
    // Without a connection only what is here can be shown; the rest waits for one.
    if (this.connected || this.latest.some((item) => item.id === place)) void this.show(place);
  }

  /** Say for a moment that something did not work. */
  complain(why: string) {
    this.lost = why;
    this.changed();
    setTimeout(() => {
      if (this.lost !== why) return;
      this.lost = null;
      this.changed();
    }, COMPLAINT);
  }

  /** Back to the newest messages. */
  leavePast() {
    this.wanted = null;
    this.trip++;
    if (!this.past) return;
    this.past = null;
    this.arrange();
    this.changed();
  }

  /** The old messages have reached the newest: from here on they are one stretch. */
  private join() {
    if (!this.past || (this.past.after ?? Infinity) < (this.newest.before ?? 0)) return;
    this.newest.before = this.past.before;
    this.past = null;
  }

  // --- reading -------------------------------------------------------------------------------

  /** Nobody is looking at the messages. */
  get hidden(): boolean {
    return document.hidden || this.covered;
  }

  /** The messages of others that were not on the screen yet. */
  get unread(): number {
    return this.latest.filter((item) => this.isUnread(item.id) && !this.did(item)).length;
  }

  /** Is this place among the ones not read yet? */
  isUnread(place: number): boolean {
    return place > Math.max(this.lastRead ?? 0, this.old);
  }

  /** The person has read up to this place. */
  seen(place: number) {
    // In the moment before the conversa opens, what is kept is not being read.
    if (place <= (this.lastRead ?? 0) || !(this.open || this.offline)) return;
    this.setRead(place);
    this.changed();
  }

  /** The person came back to the conversa. */
  resume() {
    if (!this.open && !this.items.length) return;
    // Another tab may have shown more meanwhile.
    this.setRead(Math.max(this.lastRead ?? 0, this.kept.read ?? 0));
    this.opened();
  }

  private setRead(place: number) {
    this.lastRead = place;
    this.kept.read = place;
  }

  private hear(reached: PersonReach[]) {
    if (JSON.stringify(reached) !== JSON.stringify(this.reached)) this.kept.keepReached(reached);
    this.reached = reached;
  }

  private reachOf(person: number): PersonReach {
    return this.reached.find((one) => one.person === person) ?? { person, delivered: 0, read: 0 };
  }

  /** What became of the message this person wrote at a place: how far the others have it, all of
   * them. nheww does not count, nor does someone who never opened the conversa: they would hold
   * every tick back. Alone in the casa, a message stays "sent". */
  tick(place: number): Tick {
    const others = this.reached.filter(({ person }) => person !== this.person.id);
    if (!others.length) return "sent";
    if (others.every(({ read }) => read >= place)) return "read";
    return others.every(({ delivered }) => delivered >= place) ? "delivered" : "sent";
  }

  private opened() {
    const first = this.latest.find((item) => this.isUnread(item.id) && !this.did(item));
    // After a very long time away the first one is on a page that is not loaded.
    const { before } = this.newest;
    const certain = before === null || !this.isUnread(before);
    this.mark = first && certain ? first.id : null;
    this.openings++;
    this.changed();
  }

  // --- writing -------------------------------------------------------------------------------

  /** What is being written replies to this message, or to none. */
  answer(place: number | null) {
    this.reply = place;
    this.asked = place === null ? undefined : this.asks();
    this.kept.reply = place;
    this.keep();
    this.changed();
  }

  /** The question of a conferência that is on the screen. Somebody else may answer it while this person writes, and what
   * they write is then of no other. */
  private asks(): number | undefined {
    return [...this.known.values()].find((item) => item.conferencia?.asks)?.conferencia?.asks?.id;
  }

  beginsToWrite() {
    this.asked = this.asks();
  }

  /** What is not sent yet was kept with the place of the message it replies to and no more. */
  private async recall() {
    const places = new Set([this.reply, ...this.waiting.map((message) => message.reply_to)]);
    try {
      for (const place of places) {
        if (!place || this.known.has(place)) continue;
        this.merge(await around(place));
        if (this.reply === place && !this.known.has(place)) this.answer(null);
        this.changed();
      }
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      // The next connection asks again.
    }
  }

  // --- what was sent before ------------------------------------------------------------------

  /** What this person sent that has words, by place, up to what still waits here. Without holes. */
  private sent(): Sent[] {
    const start = this.newest.before ?? 0;
    const earlier = this.sentEarlier?.texts ?? [];
    return [
      ...earlier.filter(({ place }) => place < start && !this.known.get(place)?.deleted),
      ...this.latest
        .filter((item) => this.mine(item) && !item.deleted)
        .map(({ id, key, text }) => ({ place: id, key, text })),
      ...this.waiting.map(({ key, text }) => ({ place: Infinity, key, text })),
    ].filter(({ text }) => text.trim());
  }

  /** -> the one before it and the one after it, also when it was deleted meanwhile. */
  private besides(one: Sent): [Sent | undefined, Sent | undefined] {
    const all = this.sent();
    // One that waited has a place by now.
    const here = all.findIndex(({ place, key }) => (key && key === one.key) || (place === one.place && place < Infinity));
    if (here >= 0) return [all[here - 1], all[here + 1]];
    return [all.filter(({ place }) => place < one.place).at(-1), all.find(({ place }) => place > one.place)];
  }

  /** null: the last one of all. */
  sentBefore(one: Sent | null): Sent | undefined {
    return one ? this.besides(one)[0] : this.sent().at(-1);
  }

  sentAfter(one: Sent): Sent | undefined {
    return this.besides(one)[1];
  }

  /** Fetch more of what this person sent, before all that is here. -> whether there was more. */
  olderSent(): Promise<boolean> {
    this.fetching ??= this.fetchSent().finally(() => (this.fetching = null));
    return this.fetching;
  }

  private async fetchSent(): Promise<boolean> {
    const { newest, sentEarlier: had } = this;
    const start = newest.before;
    if (start === null || had?.before === null) return false;
    const before = Math.min(had?.before ?? start, start);
    try {
      const page = await mine(before);
      if (newest !== this.newest || had !== this.sentEarlier) return false;
      this.sentEarlier = { texts: [...page.texts, ...(had?.texts ?? [])], before: page.before };
      return page.texts.length > 0;
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      this.complain(problem.message);
      return false;
    }
  }

  preparing(more: number) {
    this.inPreparation += more;
    this.changed();
  }

  /** The same one twice is one. */
  attach(file: Chosen) {
    if (this.chosen.some(({ original }) => original === file.original)) return;
    this.setChosen([...this.chosen, file]);
  }

  takeOut(file: Chosen) {
    this.setChosen(this.chosen.filter((other) => other !== file));
  }

  private setChosen(files: Chosen[]) {
    this.chosen = files;
    this.kept.attach(files);
    inTheMiddle("chosen", files.length > 0);
    this.changed();
  }

  /** What another app shared goes next to what is being written, and waits there to be sent.
   * `sharing`: the person has just shared something, and is told when it did not arrive. */
  async takeShared(sharing: boolean) {
    const { found, text, raw } = await this.kept.takeShared(sharing);
    if (this.stopped) return;
    this.raw = [...this.raw, ...raw];
    this.fromOutside ||= found;
    if (text) this.returned = { error: "" };
    else if (sharing && !found) this.returned = { error: NOT_RECEIVED };
    this.changed();
  }

  /** One that waits for the person to send it or not. */
  keepAudio(audio: Chosen | null) {
    this.kept.audio = audio;
  }

  /** It goes by itself, whatever is being written. */
  sendAudio(audio: Chosen) {
    this.put("", [audio]);
  }

  write(text: string) {
    this.put(text, this.chosen); // it is kept as one that waits before it is not being written any more
    this.setChosen([]);
    this.fromOutside = false;
    this.changed();
  }

  private put(text: string, files: Chosen[]) {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    const key = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    // Two written in the same millisecond keep their order.
    const at = Math.max(Date.now(), (this.waiting.at(-1)?.at ?? 0) + 1);
    const message: Waiting = {
      key,
      text,
      at,
      ...(this.reply && { reply_to: this.reply }),
      ...((this.asked ?? this.asks()) && { asked: this.asked ?? this.asks() }),
      ...(files.length && { files }),
    };
    this.kept.wait(message);
    this.waiting = [...this.waiting, message];
    this.mark = null;
    this.returned = null;
    this.mineDoing.over();
    this.answer(null);
    void this.deliver();
  }

  /** Send what is waiting, one at a time and in order, until nothing is. */
  private async deliver() {
    if (this.delivering) return;
    this.delivering = true;
    try {
      while (!this.stopped && this.waiting.length) {
        const message = this.waiting[0]!;
        const { key, text, reply_to = null, asked = null } = message;
        const calledBack = () => this.kept.calledBack.includes(key);
        let going: Chosen | undefined;
        try {
          for (going of message.files ?? []) {
            if (!calledBack()) await this.sendFile(message, going);
          }
          going = undefined;
          if (calledBack()) continue;
          const files = (message.files ?? []).map(({ sent, name, original }) => ({
            file: sent!,
            name: name?.slice(0, 300) ?? null,
            original: original || null,
          }));
          // An audio may have waited here before it was sent.
          const made = message.files?.[0]?.recorded ?? message.at;
          const item = await write({ key, text, reply_to, asked, files }, made);
          if (message.files && !item.audio && !calledBack()) this.keepOwn(key, message.files);
          this.merge({ items: [item], quoted: [] });
          this.keep();
          this.sending.worked();
          this.changed();
        } catch (problem) {
          if (!(problem instanceof Refused)) throw problem;
          this.progress.delete(key);
          this.changed();
          if (calledBack()) continue;
          if (problem.status === GONE) {
            // They waited here for more than a day after they were sent: once more, all of them.
            for (const file of message.files ?? []) delete file.sent;
          }
          if (NEVER_ACCEPTED.includes(problem.status)) {
            const about = going?.name ? `“${going.name}”: ` : "";
            this.giveBack(message, about + problem.message, going);
          }
          else if (!this.stopped) await this.sending.wait();
        }
      }
    } finally {
      this.delivering = false;
    }
  }

  private keepOwn(key: string, files: Chosen[]) {
    // One that this browser cannot open has no width, and is shown as the program made it.
    this.own.set(key, files.map(({ blob, width }) => (width ? blob : undefined)));
    const pictures = () => [...this.own.values()].flat().filter(Boolean).length;
    for (const oldest of this.own.keys()) {
      if (pictures() <= OWN) break;
      this.own.delete(oldest);
    }
  }

  /** One that the program has already is not sent again, also after the app was closed. */
  private async sendFile(message: Waiting, file: Chosen) {
    if (file.sent) return;
    const files = message.files!;
    const total = files.reduce((sum, { blob }) => sum + blob.size, 0);
    const before = files.reduce((sum, { blob, sent }) => sum + (sent ? blob.size : 0), 0);
    const tell = (gone: number) => {
      this.progress.set(message.key, Math.min(1, (before + gone) / total));
      this.changed();
    };
    tell(0);
    file.sent = (await upload(file.blob, file.kind !== "voice", tell)).file;
    tell(file.blob.size);
    if (this.waiting.includes(message)) this.kept.wait(message);
  }

  /** Do not send it: it goes back to where it was written. */
  callBack(key: string) {
    const message = this.waiting.find((one) => one.key === key);
    if (!message) return this.complain("Esta mensagem já foi enviada.");
    this.kept.callBack(key);
    this.progress.delete(key);
    this.giveBack(message);
    this.changed();
    this.sending.cut();
  }

  // --- reacting and deleting -----------------------------------------------------------------

  /** The person's reaction to an item, seen at once; null takes it back. */
  async react(place: number, emoji: string | null) {
    const before = this.known.get(place);
    if (!before) return;
    const { person } = this;
    const mine = before.reactions.findIndex((one) => one.person.id === person.id);
    const reactions = [...before.reactions];
    if (mine < 0) reactions.push({ person, emoji: emoji! });
    else reactions.splice(mine, 1, ...(emoji ? [{ person, emoji }] : []));
    const shown = { ...before, reactions };
    this.known.set(place, shown);
    this.arrange();
    this.changed();
    try {
      this.merge({ items: [await react({ place, emoji })], quoted: [] });
      this.keep();
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      // Unless news of it came meanwhile, it is as it was.
      if (this.known.get(place) === shown) this.known.set(place, before);
      this.arrange();
      this.complain(problem.message);
    }
    this.changed();
  }

  /** Delete what this person wrote, for everyone. Throws when it could not be done. */
  async erase(place: number) {
    this.merge({ items: [await erase({ place })], quoted: [] });
    this.keep();
    this.changed();
  }

  /** One whose sending was cancelled had arrived. Tried again whenever it is seen. */
  private takeAway(place: number) {
    void this.erase(place).catch((problem) => {
      if (!(problem instanceof Refused)) throw problem;
    });
  }

  // --- answering with a tap ------------------------------------------------------------------

  /** Tap the answer with this number, or give the pending lançamento up (null). */
  choose(item: Item, question: number, option: number | null) {
    if (this.taps.some((one) => one.place === item.id)) return;
    const chosen = { place: item.id, question, option, at: Date.now() };
    this.kept.tap(chosen);
    this.taps = [...this.taps, chosen];
    this.changed();
    void this.deliverTaps();
  }

  /** The program says at once whether one counts: someone else may have been there before. */
  private async deliverTaps() {
    if (this.choosing) return;
    this.choosing = true;
    try {
      while (!this.stopped && this.taps.length) {
        const { place, question, option, at } = this.taps[0]!;
        try {
          const item = await (option === null ? discard({ place }) : tap({ question, option }, at));
          this.tapSent(place);
          this.merge({ items: [item], quoted: [] });
          this.keep();
          this.tapping.worked();
          this.changed();
        } catch (problem) {
          if (!(problem instanceof Refused)) throw problem;
          if (problem.status === TOO_LATE || NEVER_ACCEPTED.includes(problem.status)) {
            this.tapSent(place);
            this.complain(problem.message);
          } else if (!this.stopped) await this.tapping.wait();
        }
      }
    } finally {
      this.choosing = false;
    }
  }

  private tapSent(place: number) {
    this.kept.tapSent(place);
    this.taps = this.taps.filter((one) => one.place !== place);
  }

  /** `refused`: the file that is why. The others are ready to be sent without it. */
  private giveBack({ key, text, reply_to, files }: Waiting, error?: string, refused?: Chosen) {
    const back = (files ?? []).filter((file) => file !== refused && file.kind !== "voice");
    this.setChosen([...back, ...this.chosen]);
    this.kept.sent(key);
    this.waiting = this.waiting.filter((message) => message.key !== key);
    this.kept.draft = [text, this.kept.draft].filter(Boolean).join("\n");
    this.returned = { error: error ?? "" };
    this.answer(this.reply ?? reply_to ?? null);
  }
}
