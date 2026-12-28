// Telling the program how far this person has the conversa: the last item this device has, and the
// last one that was on its screen (chat.ts knows both). The program keeps the furthest of all the
// person's devices, and says it back in the feed. So nothing is queued here: whatever it does not
// have yet, also what was read days ago without a connection, is told when there is one.
import { Refused, reach } from "./api";
import type { Reach } from "./api-types";

const SOON = 250; // what arrives and is drawn at once goes in one request
const EVERY = 2000; // between two requests, however much is read

export class Telling {
  private told: Reach = { delivered: 0, read: 0 }; // what the program has of this person
  private last = -Infinity;
  private timer: ReturnType<typeof setTimeout> | undefined;

  /** `now`: how far it is; null while there is no connection. */
  constructor(private readonly now: () => Reach | null) {}

  /** The program said what it has. `anew`: whatever it had before. */
  heard({ delivered, read }: Reach, anew = false) {
    this.told = anew
      ? { delivered, read }
      : { delivered: Math.max(delivered, this.told.delivered), read: Math.max(read, this.told.read) };
  }

  /** Something may have changed. */
  look() {
    if (this.timer !== undefined || !this.news()) return;
    const wait = Math.max(this.last + EVERY - performance.now(), SOON);
    this.timer = setTimeout(() => void this.tell(), wait);
  }

  /** Now, if there is anything to tell: the page may be put to sleep in a moment. */
  async tell() {
    this.stop();
    const news = this.news();
    if (!news) return;
    const before = this.told;
    this.told = news;
    this.last = performance.now();
    try {
      await reach(news);
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      this.told = before; // the next sign of life of the feed looks again
    }
  }

  stop() {
    clearTimeout(this.timer);
    this.timer = undefined;
  }

  private news(): Reach | null {
    const now = this.now();
    return now && (now.delivered > this.told.delivered || now.read > this.told.read) ? now : null;
  }
}
