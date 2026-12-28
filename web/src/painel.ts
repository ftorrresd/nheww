// The figures of the Painel as this device has them. The program works all of them out (money.py);
// here they are asked for again when the live feed says that the ledger changed or the day did.
// It lives as long as the conversa, so that both know the same, whichever is on the screen.
import { behind, painel, Refused } from "./api";
import type { Behind, Fresh, Painel } from "./api-types";
import type { Chat } from "./chat";
import type { Kept } from "./kept";

const FIRST = 100; // lançamentos of a list; each "show more" is MORE times as many
const MORE = 4;
const APART = 1000; // ms between two answers about the same, while a long PDF is being recorded

/** Something the program was asked, kept up to date for as long as it is wanted. */
class Current<T extends Fresh> {
  wanted: string | null = null;
  /** The last answer, and what it answers: it stays while the next one is on its way. */
  seen: T | null = null;
  answers: string | null = null;
  problem: Refused | null = null;
  private since = 0; // when it came; 0: before this visit
  private asking = false;
  private later: ReturnType<typeof setTimeout> | undefined;

  constructor(
    private readonly chat: Chat,
    private readonly ask: (wanted: string) => Promise<T>,
    private readonly changed: () => void,
  ) {}

  want(wanted: string | null) {
    if (wanted === this.wanted) return;
    this.wanted = wanted;
    this.problem = null;
    void this.refresh();
  }

  /** What is on the screen is not the latest answer to what is wanted. */
  get behind(): boolean {
    const { seen, since, answers, wanted, chat } = this;
    if (wanted === null) return false;
    return !seen || !since || answers !== wanted || seen.ledger < chat.ledger || seen.today < chat.today;
  }

  retry = () => {
    this.problem = null;
    void this.refresh();
    this.changed();
  };

  async refresh() {
    clearTimeout(this.later);
    const { wanted } = this;
    if (this.asking || this.problem || wanted === null || !this.behind) return;
    const wait = wanted === this.answers ? this.since + APART - Date.now() : 0;
    if (wait > 0) {
      this.later = setTimeout(() => void this.refresh(), Math.min(wait, APART));
      return;
    }
    this.asking = true;
    try {
      this.seen = await this.ask(wanted);
      this.answers = wanted;
      this.since = Date.now();
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      if (wanted === this.wanted) this.problem = problem;
      if (problem.status === 404 || problem.status === 422) this.seen = null;
    } finally {
      this.asking = false;
    }
    this.changed();
    void this.refresh(); // it may have changed, or something else be wanted, in the meantime
  }

  stop() {
    this.wanted = null;
    clearTimeout(this.later);
  }
}

export class Panel {
  /** The Painel's own address, also while only the conversa is on the screen. */
  place = "#painel";
  readonly figures: Current<Painel>;
  readonly list: Current<Behind>;
  /** When what is shown was up to date, by this device's clock. */
  at = 0;
  /** The page one is at: "" is the figures, whatever their period, and otherwise the list of one. */
  of = "";
  /** How far down the person was, by page. */
  readonly scrolls = new Map<string, number>();
  /** The figure whose list was open last. */
  opened: string | null = null;
  private readonly sizes = new Map<string, number>();
  private readonly watchers = new Set<() => void>();

  constructor(
    readonly chat: Chat,
    kept: Kept,
  ) {
    const changed = () => {
      for (const watcher of this.watchers) watcher();
    };
    const load = async (period: string) => {
      const answer = await painel(period);
      this.at = Date.now();
      kept.keepPainel({ period, at: this.at, answer });
      return answer;
    };
    this.figures = new Current(chat, load, changed);
    this.list = new Current(
      chat,
      (wanted) => {
        const [period, of, size] = wanted.split("/");
        return behind(period!, of!, Number(size));
      },
      changed,
    );
    if (kept.painel) {
      this.figures.seen = kept.painel.answer;
      this.figures.answers = kept.painel.period;
      this.at = kept.painel.at;
    }
  }

  /** -> what stops it. */
  start(): () => void {
    let { connected } = this.chat;
    const stop = this.chat.watch(() => {
      if (this.chat.connected && !connected) this.figures.problem = this.list.problem = null;
      connected = this.chat.connected;
      void this.figures.refresh();
      void this.list.refresh();
    });
    this.go(this.place);
    return () => {
      stop();
      this.figures.stop();
      this.list.stop();
    };
  }

  watch(watcher: () => void): () => void {
    this.watchers.add(watcher);
    return () => this.watchers.delete(watcher);
  }

  /** Have what an address of the Painel shows. */
  go(place: string) {
    this.place = place;
    const [, period = "", of] = place.split("/");
    this.of = of ? place : "";
    if (of) this.opened = of;
    // The figures of the list are most often there, asked for as "this month".
    if (!of || this.figures.seen?.period.text !== period) this.figures.want(period);
    this.list.want(of ? `${period}/${of}/${this.sizes.get(place) ?? FIRST}` : null);
  }

  showMore() {
    this.sizes.set(this.place, (this.sizes.get(this.place) ?? FIRST) * MORE);
    this.go(this.place);
  }

  /** The list of the address one is at, once there is one. */
  get listed(): Behind | null {
    const [, period, of] = this.place.split("/");
    const { seen, answers } = this.list;
    return seen && answers?.startsWith(`${period}/${of}/`) ? seen : null;
  }
}
