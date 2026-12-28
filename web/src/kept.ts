// What this device keeps of the casa between visits: the last messages, the last Painel, the messages
// that were not sent yet, the one being written, and how far the person has read. All of it is in one database of the
// browser (IndexedDB), belongs to one login, and goes with it: `forget`. A browser may refuse to
// keep anything; then it lasts as long as the page.
//
// It takes files as they are (a Blob), so:
// - Pictures and documents that wait to be sent are in `Waiting`, with their message. So is audio.
// - The copies of the casa's records (#18) get a store of their own in STORES, with VERSION one higher.
// Nothing else is needed for them to go when the person logs out: `forget` empties every store.
import type { Item, Painel, Person, PersonReach, Piece } from "./api-types";

/** A picture or a document (picture.ts) or an audio (recorder.ts) that is ready to be sent. */
export interface Chosen {
  kind: "image" | "pdf" | "voice"; // an audio is alone in its message, which has no text
  name: string | null; // of a document
  blob: Blob;
  original: string; // the hash of what was chosen, by which the same one is recognised; "" of an audio
  width: number | null; // null: this browser cannot open it
  height: number | null;
  seconds?: number; // of an audio
  sent?: string; // the program has it, under this name
}

export interface Waiting {
  key: string;
  text: string;
  at: number; // when it was written, by this device's clock
  reply_to?: number; // the place of the message it replies to
  files?: Chosen[];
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
const PAINEL = 1;

/** Whose all of this is. `login` is another one each time somebody logs in. */
interface Owner {
  person: Person;
  login: string;
}

// To change this, add: a device may go back to an earlier version of the app, which then finds what
// a later one left (`open`).
const VERSION = 2;
const STORES: Record<string, IDBObjectStoreParameters> = {
  kept: {}, // "owner", "last", "painel", "draft", "reply", "read", "reached", "installRefused", "notify", "calledBack"
  waiting: { keyPath: "key" }, // each its own record: two tabs cannot erase each other's
  taps: { keyPath: "place" }, // the same, of answers that were tapped (2)
};

// --- the database -------------------------------------------------------------------------------

let connection: Promise<IDBDatabase> | undefined;

function open(version?: number): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const asked = indexedDB.open("nheww", version);
    asked.onupgradeneeded = () => {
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

function empty(stores: IDBTransaction) {
  for (const name of stores.objectStoreNames) stores.objectStore(name).clear();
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

/** Remove everything. Whoever is still writing as the one who was logged in writes nothing. */
export async function forget() {
  let had: boolean | undefined;
  try {
    had = await transaction<boolean>(
      (stores, result) => {
        const owner = stores.objectStore("kept").get("owner");
        owner.onsuccess = () => {
          result(owner.result !== undefined);
          empty(stores);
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

// --- what is kept ---------------------------------------------------------------------------------

export class Kept {
  /** Not sent yet when this was opened, in the order they were written. */
  waiting: Waiting[] = [];
  taps: Tap[] = [];
  last: Last | null = null;
  /** How far everyone had the conversa when the device was last connected. */
  reached: PersonReach[] = [];
  painel: KeptPainel | null = null;
  private noInstall = false;
  private noLonger: string[] = [];
  private wantsNotices: boolean | null = null;
  private answered: number | null = null;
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
    get("last", (last: Last) => {
      // An earlier version of the app kept it without what the items have by now.
      const whole = (item: Item) => ({ ...item, reactions: item.reactions ?? [], deleted: item.deleted ?? false });
      this.last = { ...last, items: last.items.map(whole), quoted: last.quoted.map(whole) };
    });
    get("calledBack", (keys) => (this.noLonger = keys));
    get("painel", ({ version, ...painel }: KeptPainel & { version: number }) => {
      if (version === PAINEL) this.painel = painel;
    });
    get("draft", (draft) => (this.text = draft));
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

  get draft(): string {
    return this.text;
  }

  set draft(text: string) {
    this.text = text;
    this.put("draft", text);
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
