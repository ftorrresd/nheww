// What this device keeps of the casa between visits: the last messages, the last Painel, the messages
// that were not sent yet, the one being written with its files, and how far the person has read. All of it is in one database of the
// browser (IndexedDB), belongs to one login, and goes with it: `forget`. A browser may refuse to
// keep anything; then it lasts as long as the page.
//
// It takes files as they are (a Blob), so:
// - Pictures and documents that wait to be sent are in `Waiting`, with their message. So is audio.
// - What is new gets a store of its own in STORES, with VERSION one higher. Nothing else is needed for
//   it to go when the person logs out: `forget` empties every store.
// - What another app shared is in `shared`, put there by the service worker (worker/sw.ts), perhaps
//   while nobody is logged in: it has rules of its own, in `forget` and `takeShared`.
import type { Item, Painel, Person, PersonReach, Piece } from "./api-types";

/** A picture or a document (picture.ts) or an audio (recorder.ts) that is ready to be sent. */
export interface Chosen {
  kind: "image" | "document" | "voice"; // an audio is alone in its message, which has no text
  name: string | null; // of a document
  blob: Blob;
  original: string; // the hash of what was chosen, by which the same one is recognised; "" of an audio
  width: number | null; // null: this browser cannot open it
  height: number | null;
  seconds?: number; // of an audio
  recorded?: number; // when its recording stopped, by this device's clock
  sent?: string; // the program has it, under this name
}

export interface Waiting {
  key: string;
  text: string;
  at: number; // when it was written, by this device's clock
  reply_to?: number; // the place of the message it replies to
  asked?: number; // what a conferência asked when it was begun
  files?: Chosen[];
}

/** What another app shared, until the app shows it. */
interface Shared {
  key: string;
  at: number; // by this device's clock
  person: number | null; // who was logged in; null: nobody
  text: string;
  files: File[];
}

/** A file that was chosen or shared, as it came, while it is made ready to be sent. */
export interface Raw {
  key: string;
  file: File;
}

/** An answer tapped on the item at `place`, which the program does not have yet. */
export interface Tap {
  place: number;
  question: number;
  option: number | null; // null: the pending entry is given up
  at: number;
}

/** The conversa as it was when the device was last connected. */
export interface Last extends Piece {
  people: Person[];
}

/** The last figures that were seen. An app of another version may not know what to do with them:
 * PAINEL goes up whenever something in `Painel` (wire.py) is no longer what it was, or is new. */
export interface KeptPainel {
  period: string; // as it was asked for
  at: number; // when, by this device's clock
  answer: Painel;
}
const PAINEL = 5;

/** Whose all of this is. `login` is another one each time somebody logs in. */
interface Owner {
  person: Person;
  login: string;
}

// To change this, add: a device may go back to an earlier version of the app, which then finds what
// a later one left (`open`).
const VERSION = 4;
// Below this it is of a casa that is no more: nheww began again on an empty database (#73). None of it is
// shown, also without a connection, nor sent.
const FIRST = 4;
const STORES: Record<string, IDBObjectStoreParameters> = {
  kept: {}, // "owner", "last", "painel", "draft", "attached", "audio", "reply", "read", "reached", "installRefused", "notify", "calledBack", "timezone", "ahead"
  waiting: { keyPath: "key" }, // each its own record: two tabs cannot erase each other's
  taps: { keyPath: "place" }, // the same, of answers that were tapped
  chosen: { keyPath: "original" }, // the files of the message being written; "attached" is their order
  raw: { keyPath: "key" }, // files that are being made ready
  shared: { keyPath: "key" },
};

/** What an app of before #93 kept has the text of the one categoria there could be, and no list. */
function withCategories(item: Item): Item {
  const listed = <T extends { category: string | null; categories?: string[] }>(one: T): T =>
    one.categories ? one : { ...one, categories: one.category ? [one.category] : [] };
  return {
    ...item,
    entry: item.entry && listed(item.entry),
    pending: item.pending && listed(item.pending),
    previsto: item.previsto && listed(item.previsto),
  };
}

// --- the database -------------------------------------------------------------------------------

let connection: Promise<IDBDatabase> | undefined;

function open(version?: number): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const asked = indexedDB.open("nheww", version);
    asked.onupgradeneeded = ({ oldVersion }) => {
      if (oldVersion < FIRST) {
        for (const name of [...asked.result.objectStoreNames]) asked.result.deleteObjectStore(name);
      }
      for (const [name, how] of Object.entries(STORES)) {
        if (!asked.result.objectStoreNames.contains(name)) asked.result.createObjectStore(name, how);
      }
    };
    asked.onsuccess = () => {
      const database = asked.result;
      database.onclose = () => (connection = undefined);
      database.onversionchange = () => {
        database.close(); // a tab with a newer app is waiting to add to it
        connection = undefined;
      };
      resolve(database);
    };
    asked.onerror = () => reject(asked.error);
  });
}

async function connect(): Promise<IDBDatabase> {
  connection ??= open(VERSION).catch((problem: DOMException) => {
    if (problem.name === "VersionError") return open(); // made by a later version of the app
    throw problem;
  });
  try {
    return await connection;
  } catch (problem) {
    connection = undefined;
    throw problem;
  }
}

/** Do `work` whole or not at all. What it gives to `result` is the answer. */
async function transaction<T>(
  work: (stores: IDBTransaction, result: (value: T) => void) => void,
  names = (_: IDBDatabase) => Object.keys(STORES),
): Promise<T | undefined> {
  const begin = async () => {
    const database = await connect();
    return database.transaction(names(database), "readwrite");
  };
  const stores = await begin().catch(() => {
    connection = undefined; // an iPhone may have closed it while the app was away
    return begin();
  });
  return new Promise((resolve, reject) => {
    let value: T | undefined;
    stores.oncomplete = () => resolve(value);
    stores.onabort = () => reject(stores.error);
    work(stores, (found) => (value = found));
  });
}

/** Every store there is, also one that a later version of the app made. */
const all = (database: IDBDatabase) => [...database.objectStoreNames];

/** What was shared is not touched: whose it is has rules of its own. */
function empty(stores: IDBTransaction) {
  for (const name of stores.objectStoreNames) {
    if (name !== "shared") stores.objectStore(name).clear();
  }
}

let writes: Promise<unknown> = Promise.resolve();

/** When everything written so far is in the database. */
export const written = () => writes;

// --- between tabs ---------------------------------------------------------------------------------

type Told = { read: number; login: string } | "forgotten";

const tabs = new BroadcastChannel("nheww");
let current: Kept | undefined;
let forgotten = () => {};

tabs.onmessage = ({ data }: MessageEvent<Told>) => {
  if (data === "forgotten") forgotten();
  else current?.readElsewhere(data.login, data.read);
};

/** Another tab of this browser logged out. */
export function whenForgotten(then: () => void) {
  forgotten = then;
}

/** Remove everything. Whoever is still writing as the one who was logged in writes nothing.
 *
 * `sharing`: the person has just shared something, and found out that they have to log in. That
 * waits for them. So does what was shared here while nobody was logged in. */
export async function forget(sharing: boolean) {
  let had: boolean | undefined;
  try {
    had = await transaction<boolean>(
      (stores, result) => {
        const owner = stores.objectStore("kept").get("owner");
        owner.onsuccess = () => {
          const someone = owner.result !== undefined;
          result(someone);
          empty(stores);
          if (someone && !sharing) stores.objectStore("shared").clear();
          else eachShared(stores, (shared, remove) => isOld(shared) && remove());
        };
      },
      all,
    );
  } catch {
    indexedDB.deleteDatabase("nheww");
  }
  current = undefined;
  if (had) tabs.postMessage("forgotten" satisfies Told);
}

// --- what another app shared ------------------------------------------------------------------------

// How long it waits for somebody to log in.
const LOGIN = 60 * 60_000;
// One more than a message can have (MOST in attach.tsx), so that the app says that there are too many.
const MOST_SHARED = 11;
// Far more than a message can have. Another site can make the browser share too (worker/sw.ts).
const LONGEST_SHARED = 100_000;

const isOld = ({ at }: Shared) => Math.abs(Date.now() - at) > LOGIN;

function eachShared(stores: IDBTransaction, then: (shared: Shared, remove: () => void) => void) {
  const store = stores.objectStore("shared");
  const all = store.getAll();
  all.onsuccess = () => {
    for (const shared of all.result as Shared[]) then(shared, () => store.delete(shared.key));
  };
}

let named = 0;
/** They are read in the order of their names. */
const inOrder = () =>
  `${Date.now()}-${String(named++).padStart(6, "0")}-${crypto.randomUUID().slice(0, 8)}`;

/** Called by the service worker. Fails when the device keeps nothing, or has no room. */
export async function keepShared(text: string, files: File[]) {
  await transaction((stores) => {
    const found = stores.objectStore("kept").get("owner");
    found.onsuccess = () => {
      const person = (found.result as Owner | undefined)?.person.id ?? null;
      stores.objectStore("shared").put({
        key: inOrder(),
        at: Date.now(),
        person,
        text: text.slice(0, LONGEST_SHARED),
        files: files.slice(0, MOST_SHARED),
      } satisfies Shared);
    };
  });
}

/** Something was shared a moment ago, and waits for somebody to log in. */
export async function sharedWaits(): Promise<boolean> {
  const waits = await transaction<boolean>((stores, result) =>
    eachShared(stores, (shared) => !isOld(shared) && result(true)),
  ).catch(() => false);
  return waits ?? false;
}

// --- what is kept ---------------------------------------------------------------------------------

export class Kept {
  /** Not sent yet when this was opened, in the order they were written. */
  waiting: Waiting[] = [];
  taps: Tap[] = [];
  last: Last | null = null;
  /** How far everyone had the conversa when the device was last connected. */
  reached: PersonReach[] = [];
  painel: KeptPainel | null = null;
  private zone: string | null = null;
  private noInstall = false;
  private recorded: Chosen | null = null;
  private noLonger: string[] = [];
  private wantsNotices: boolean | null = null;
  private answered: number | null = null;
  private offBy = 0;
  /** The files of the message being written. */
  attached: Chosen[] = [];
  private text = "";
  private place: number | null = null;

  private constructor(private readonly owner: Owner) {
    current = this;
  }

  /** What there is for a person who is logged in. Anything of someone else's goes. */
  static async open(person: Person): Promise<Kept> {
    const kept = new Kept({ person, login: crypto.randomUUID() });
    try {
      await transaction((stores) => {
        const values = stores.objectStore("kept");
        const found = values.get("owner");
        found.onsuccess = () => {
          const owner = found.result as Owner | undefined;
          if (owner?.person.id === person.id) {
            kept.owner.login = owner.login;
            kept.load(stores);
          } else {
            empty(stores);
          }
          values.put(kept.owner, "owner");
        };
      }, all);
    } catch {
      // Nothing is kept.
    }
    return kept;
  }

  /** What there is for whoever was logged in the last time, without asking the program. */
  static async lastOpen(): Promise<{ person: Person; kept: Kept } | null> {
    try {
      const owner = await transaction<Owner | undefined>((stores, result) => {
        const found = stores.objectStore("kept").get("owner");
        found.onsuccess = () => result(found.result as Owner | undefined);
      });
      return owner ? { person: owner.person, kept: await Kept.open(owner.person) } : null;
    } catch {
      return null;
    }
  }

  private load(stores: IDBTransaction) {
    const get = (name: string, then: (value: never) => void) => {
      const asked = stores.objectStore("kept").get(name);
      asked.onsuccess = () => asked.result !== undefined && then(asked.result as never);
    };
    get("last", (last: Last) => (this.last = { ...last, items: last.items.map(withCategories), quoted: last.quoted.map(withCategories) }));
    get("calledBack", (keys) => (this.noLonger = keys));
    get("painel", ({ version, ...painel }: KeptPainel & { version: number }) => {
      if (version === PAINEL) this.painel = painel;
    });
    get("timezone", (zone) => (this.zone = zone));
    get("ahead", (ahead) => (this.offBy = ahead));
    get("draft", (draft) => (this.text = draft));
    let order: string[] = [];
    get("attached", (found) => (order = found));
    const chosen = stores.objectStore("chosen").getAll();
    chosen.onsuccess = () => {
      const files = chosen.result as Chosen[];
      this.attached = order.flatMap((one) => files.filter(({ original }) => original === one));
    };
    get("audio", (audio) => (this.recorded = audio));
    get("reply", (reply) => (this.answered = reply));
    get("read", (read) => (this.place = read));
    get("reached", (reached) => (this.reached = reached));
    get("installRefused", (refused) => (this.noInstall = refused));
    get("notify", (wants) => (this.wantsNotices = wants));
    const waiting = stores.objectStore("waiting").getAll();
    waiting.onsuccess = () => {
      this.waiting = (waiting.result as Waiting[]).sort((a, b) => a.at - b.at);
    };
    const taps = stores.objectStore("taps").getAll();
    taps.onsuccess = () => (this.taps = (taps.result as Tap[]).sort((a, b) => a.at - b.at));
  }

  private write(work: (stores: IDBTransaction) => void) {
    writes = transaction((stores) => {
      const owner = stores.objectStore("kept").get("owner");
      owner.onsuccess = () => {
        if ((owner.result as Owner | undefined)?.login === this.owner.login) work(stores);
      };
    }).catch(() => {}); // full, or not allowed
  }

  private put(name: string, value: unknown) {
    this.write((stores) => stores.objectStore("kept").put(value, name));
  }

  wait(message: Waiting) {
    this.write((stores) => stores.objectStore("waiting").put(message));
  }

  sent(key: string) {
    this.write((stores) => stores.objectStore("waiting").delete(key));
  }

  tap(tap: Tap) {
    this.write((stores) => stores.objectStore("taps").put(tap));
  }

  tapSent(place: number) {
    this.write((stores) => stores.objectStore("taps").delete(place));
  }

  keepLast(last: Last) {
    this.put("last", last);
  }

  keepReached(reached: PersonReach[]) {
    this.put("reached", reached);
  }

  keepPainel(painel: KeptPainel) {
    this.put("painel", { ...painel, version: PAINEL });
  }

  /** The casa's clock, as the program last told it, for the days and hours that are shown without a
   * connection. null: nothing told it yet. */
  get timezone(): string | null {
    return this.zone;
  }

  set timezone(zone: string | null) {
    if (!zone || zone === this.zone) return;
    this.zone = zone;
    this.put("timezone", zone);
  }

  /** How far the program's clock was ahead of this device's when they were last compared (clock.ts). */
  get ahead(): number {
    return this.offBy;
  }

  set ahead(milliseconds: number) {
    this.offBy = milliseconds;
    this.put("ahead", milliseconds);
  }

  get draft(): string {
    return this.text;
  }

  set draft(text: string) {
    this.text = text;
    this.put("draft", text);
  }

  attach(files: Chosen[]) {
    const before = this.attached;
    this.attached = files;
    this.write((stores) => {
      const store = stores.objectStore("chosen");
      for (const file of before) if (!files.includes(file)) store.delete(file.original);
      for (const file of files) if (!before.includes(file)) store.put(file);
      stores.objectStore("kept").put(files.map(({ original }) => original), "attached");
    });
  }

  /** An audio whose recording stopped before the person sent it. */
  get audio(): Chosen | null {
    return this.recorded;
  }

  set audio(audio: Chosen | null) {
    if (!audio && !this.recorded) return;
    this.recorded = audio;
    this.put("audio", audio);
  }

  /** Files that are going to be made ready: a page that ends before that (another app shares
   * something, say) leaves them here for the next one. */
  hold(files: File[]): Raw[] {
    const raw = files.map((file) => ({ key: inOrder(), file }));
    this.write((stores) => {
      for (const one of raw) stores.objectStore("raw").put(one);
    });
    return raw;
  }

  /** It is among the attached ones now, or cannot be sent. */
  letGo(raw: Raw) {
    this.write((stores) => stores.objectStore("raw").delete(raw.key));
  }

  /** Take what another app shared to the message being written: the text goes after what is written,
   * and the files are given back to be made ready, after any that were left halfway.
   *
   * What was shared while somebody was logged in is only for them. While nobody was, it is for who
   * logs in next, on the page that the sharing opened (`sharing`) and within the hour. The rest goes. */
  async takeShared(sharing: boolean): Promise<{ found: boolean; text: string; raw: Raw[] }> {
    const taken = { found: false, text: "", raw: [] as Raw[] };
    const me = this.owner.person.id;
    this.write((stores) => {
      const halfway = stores.objectStore("raw");
      const left = halfway.getAll();
      left.onsuccess = () => {
        // Only once more: one that is too much for this phone would end every page that tries.
        halfway.clear();
        taken.raw.push(...(left.result as Raw[]));
      };
      eachShared(stores, (shared, remove) => {
        const { person, text, files } = shared;
        if (person === null && !sharing && !isOld(shared)) return; // another page is at the login
        remove();
        if (person === null ? isOld(shared) : person !== me) return;
        taken.found = true;
        for (const file of files) {
          const raw = { key: inOrder(), file };
          halfway.put(raw);
          taken.raw.push(raw);
        }
        if (!text) return;
        taken.text = [taken.text, text].filter(Boolean).join("\n");
        this.text = [this.text, text].filter(Boolean).join("\n");
        stores.objectStore("kept").put(this.text, "draft");
      });
    });
    await writes;
    return taken;
  }

  /** The place of the message that the one being written replies to. */
  get reply(): number | null {
    return this.answered;
  }

  set reply(place: number | null) {
    this.answered = place;
    this.put("reply", place);
  }

  /** The keys of the messages whose sending was cancelled. The program may have one all the same:
   * it had arrived, and the answer had not. */
  get calledBack(): string[] {
    return this.noLonger;
  }

  callBack(key: string) {
    this.noLonger = [...this.noLonger, key].slice(-50);
    this.put("calledBack", this.noLonger);
  }

  /** The person was told how to install the app, and said "not now". */
  get installRefused(): boolean {
    return this.noInstall;
  }

  set installRefused(refused: boolean) {
    this.noInstall = refused;
    this.put("installRefused", refused);
  }

  /** The person turned notifications on here, or said "not now" or off; null: not asked yet. */
  get notify(): boolean | null {
    return this.wantsNotices;
  }

  set notify(wants: boolean) {
    this.wantsNotices = wants;
    this.put("notify", wants);
  }

  /** The place of the last message the person read, here or on another device; null on a device
   * that never showed any. */
  get read(): number | null {
    return this.place;
  }

  set read(place: number) {
    this.place = place;
    this.put("read", place);
    tabs.postMessage({ read: place, login: this.owner.login } satisfies Told);
  }

  readElsewhere(login: string, place: number) {
    if (login === this.owner.login) this.place = Math.max(place, this.place ?? 0);
  }

  /** How many messages and taps wait to be sent, also from other tabs. */
  async countWaiting(): Promise<number> {
    const count = await transaction<number>((stores, result) => {
      const messages = stores.objectStore("waiting").count();
      const taps = stores.objectStore("taps").count();
      taps.onsuccess = () => result(messages.result + taps.result);
    }).catch(() => 0);
    return count ?? 0;
  }
}
