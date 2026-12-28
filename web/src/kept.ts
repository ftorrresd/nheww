// What this browser keeps for a person between visits: the messages that were not sent yet, the
// one being written, and how far they have read. A browser may refuse to keep anything; then it
// lasts as long as the page.

export interface Waiting {
  key: string;
  text: string;
  at: number; // when it was written, by this device's clock
  reply_to?: number; // the place of the message it replies to
}

export class Kept {
  private readonly prefix: string;

  constructor(person: number) {
    this.prefix = `nheww:${person}:`;
  }

  /** In the order they were written. Each has an entry of its own: two tabs of the same browser
   * cannot erase each other's. */
  waiting(): Waiting[] {
    const start = `${this.prefix}waiting:`;
    try {
      return Object.keys(localStorage)
        .filter((name) => name.startsWith(start))
        .map((name) => ({
          key: name.slice(start.length),
          ...(JSON.parse(localStorage.getItem(name)!) as Omit<Waiting, "key">),
        }))
        .sort((a, b) => a.at - b.at);
    } catch {
      return [];
    }
  }

  wait({ key, ...message }: Waiting) {
    this.set(`waiting:${key}`, JSON.stringify(message));
  }

  sent(key: string) {
    this.set(`waiting:${key}`, "");
  }

  get draft(): string {
    return this.get("draft") ?? "";
  }

  set draft(text: string) {
    this.set("draft", text);
  }

  /** The place of the message that the one being written replies to. */
  get reply(): number | null {
    return Number(this.get("reply")) || null;
  }

  set reply(place: number | null) {
    this.set("reply", place === null ? "" : String(place));
  }

  /** The place of the last message that was read; null on a device that never showed any. */
  get read(): number | null {
    const place = this.get("read");
    return place === null ? null : Number(place);
  }

  set read(place: number) {
    this.set("read", String(place));
  }

  private get(name: string): string | null {
    try {
      return localStorage.getItem(this.prefix + name);
    } catch {
      return null;
    }
  }

  private set(name: string, value: string) {
    try {
      if (value) localStorage.setItem(this.prefix + name, value);
      else localStorage.removeItem(this.prefix + name);
    } catch {
      // Full, or not allowed.
    }
  }
}
