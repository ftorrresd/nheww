// The figures of the Painel as this device has them. The program works all of them out (money.py);
// here they are asked for again when the live feed says that the ledger changed or the day did.
// It lives as long as the conversa, so that both know the same, whichever is on the screen.
import { behind, cartoes, categories, contas, cotas, entryDetail, fixos, metas, painel, Refused, relatorios, search } from "./api";
import type { Behind, Cartoes, Categories, Contas, Cotas, Entry, Fixos, Fresh, Metas, Painel, Relatorios } from "./api-types";
import { type FaturaList, faturaAt, inFatura } from "./cartoes";
import type { Chat } from "./chat";
import { conferenciaAt, type ConferenciaList, inConferencia } from "./conferencias";
import type { Kept } from "./kept";
import { inMeta, metaAt, type MetaList } from "./metas";
import { isPart, parts } from "./place";
import { ALL, wantedAt } from "./search";

const FIRST = 100; // lançamentos of a list; each "show more" is MORE times as many
const MORE = 4;
/** What the address says, in place of a figure, for the list of categorias. */
export const CATEGORIES = "categorias";
/** And for the one of fixos. */
export const FIXOS = "fixos";
/** And for the one of relatórios. */
export const RELATORIOS = "relatorios";
/** An amount without its sign: one that is less than nothing is said in words. */
export const positive = (amount: string) => amount.replace("-", "");
/** Of a spending: did more come back in estornos than was spent? */
export const cameBack = (spending: string) => spending.startsWith("-");
const APART = 1000; // ms between two answers about the same, while a long document is being recorded

/** Something the program was asked, kept up to date for as long as it is wanted. */
export class Current<T extends Fresh> {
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

  /** What the program answered to a change made here is the latest there is. */
  take(answer: T) {
    this.seen = answer;
    this.since = Date.now();
    this.changed();
  }

  stop() {
    this.wanted = null;
    clearTimeout(this.later);
  }
}

/** What a list of the Painel can be of. */
type Listed = Behind | FaturaList | MetaList | ConferenciaList;

export class Panel {
  /** The Painel's own address, also while only the conversa is on the screen. */
  place = "#/painel";
  readonly figures: Current<Painel>;
  readonly list: Current<Listed>;
  readonly categories: Current<Categories>;
  /** For the form of one, while it is open. */
  readonly cotas: Current<Cotas>;
  /** The cota whose choices are open, and what was just done to one. They outlive the page. */
  cota: number | null = null;
  said = "";
  readonly fixos: Current<Fixos>;
  readonly relatorios: Current<Relatorios>;
  /** For the forms of a conta and of a cartão, while one is open, and what was just done to one. */
  readonly contas: Current<Contas>;
  readonly cartoes: Current<Cartoes>;
  contaSaid = "";
  /** The same of the metas. */
  readonly metas: Current<Metas>;
  metaSaid = "";
  /** All of these, for what is done to each. */
  private readonly sources: readonly Pick<Current<Fresh>, "problem" | "refresh" | "stop">[];
  /** When what is shown was up to date, by this device's clock. */
  at = 0;
  /** The page one is at: "" is the figures, whatever their period, and otherwise the list of one,
   * or the one of categorias, of fixos or of relatórios. */
  of = "";
  /** How far down the person was, by page. */
  readonly scrolls = new Map<string, number>();
  /** The figure whose list was open last. */
  opened: string | null = null;
  /** The lançamentos somebody opened in the list they are at. */
  private readonly held = new Set<number>();
  /** The ones of them that were excluded since: they stay where they were until the person leaves
   * the list, so that it can be undone there. */
  private excluded: Entry[] = [];
  /** What was just done on this page, in words. */
  told = "";
  private order: number[] = []; // of the lines, as they were last shown
  private readonly sizes = new Map<string, number>();
  private readonly watchers = new Set<() => void>();

  constructor(
    readonly chat: Chat,
    kept: Kept,
  ) {
    const { changed } = this;
    const load = async (period: string) => {
      const answer = await painel(period);
      this.at = Date.now();
      kept.keepPainel({ period, at: this.at, answer });
      return answer;
    };
    this.figures = new Current(chat, load, changed);
    this.list = new Current(
      chat,
      async (wanted) => {
        const [path, query] = wanted.split("?");
        const [period, of, size] = path!.split("/");
        const answer = inFatura(path!)
          ? await faturaAt(of!)
          : inMeta(path!)
            ? await metaAt(of!)
          : inConferencia(path!)
            ? await conferenciaAt(of!)
          : of === ALL
            ? await search({ ...wantedAt(period!, query!), size: Number(size) })
            : await behind(period!, of!, Number(size));
        const { place: here } = this;
        const excluded = await this.excludedOf(answer.entries);
        if (this.place === here) this.excluded = excluded;
        return answer;
      },
      changed,
    );
    this.categories = new Current(chat, categories, changed);
    this.cotas = new Current(chat, cotas, changed);
    this.fixos = new Current(chat, fixos, changed);
    this.relatorios = new Current(chat, relatorios, changed);
    this.contas = new Current(chat, contas, changed);
    this.cartoes = new Current(chat, cartoes, changed);
    this.metas = new Current(chat, metas, changed);
    this.sources = [this.figures, this.list, this.categories, this.cotas, this.fixos, this.relatorios, this.contas, this.cartoes, this.metas];
    if (kept.painel) {
      this.figures.seen = kept.painel.answer;
      this.figures.answers = kept.painel.period;
      this.at = kept.painel.at;
    }
  }

  private readonly changed = () => {
    for (const watcher of this.watchers) watcher();
  };

  /** -> what stops it. */
  start(): () => void {
    let { connected } = this.chat;
    const stop = this.chat.watch(() => {
      if (this.chat.connected && !connected) {
        for (const source of this.sources) source.problem = null;
      }
      connected = this.chat.connected;
      for (const source of this.sources) void source.refresh();
    });
    this.go(this.place);
    return () => {
      stop();
      for (const source of this.sources) source.stop();
    };
  }

  watch(watcher: () => void): () => void {
    this.watchers.add(watcher);
    return () => this.watchers.delete(watcher);
  }

  openCota(which: number | null) {
    this.cota = which;
    for (const watcher of this.watchers) watcher();
  }

  /** What was done to a cota, for the person who did it. */
  tellOfCota(said: string) {
    this.said = said;
    for (const watcher of this.watchers) watcher();
  }

  /** And to a conta or a cartão. */
  tellOfConta(said: string) {
    this.contaSaid = said;
    this.changed();
  }

  /** And to a meta, or to what is in one. */
  tellOfMeta(said: string) {
    this.metaSaid = said;
    this.changed();
  }

  /** Have what an address of the Painel shows. */
  go(place: string) {
    const { period, of, query } = parts(place);
    const all = of === ALL;
    // The full list is one page, whatever its filters.
    const here = all ? `#/painel//${ALL}` : of ? place : "";
    const other = here !== this.of || (all && place !== this.place);
    if (other) this.told = this.said = this.contaSaid = this.metaSaid = "";
    this.place = place;
    if (other) {
      this.held.clear();
      this.excluded = this.order = [];
    }
    this.of = here;
    if (of && place.startsWith("#/painel")) this.opened = of;
    // A fatura, a meta and a conferência are of no month. The figures of the list are most often there, asked for as
    // "this month".
    if (all || inFatura(place) || inMeta(place) || inConferencia(place)) this.figures.want(this.figures.wanted ?? "");
    else if (!of || this.figures.seen?.period.text !== period) this.figures.want(period);
    this.categories.want(of === CATEGORIES || all ? CATEGORIES : null);
    this.fixos.want(of === FIXOS ? of : null);
    this.relatorios.want(of === RELATORIOS ? of : null);
    this.list.want(
      of && !isPart(of)
        ? `${period}/${of}/${this.sizes.get(place) ?? FIRST}?${query}`
        : null,
    );
  }

  /** Say on the page one is at what was just done there. */
  tell(what: string) {
    this.told = what;
    this.changed();
  }

  showMore() {
    this.sizes.set(this.place, (this.sizes.get(this.place) ?? FIRST) * MORE);
    this.go(this.place);
  }

  /** A lançamento was opened in the list. */
  hold(number: number) {
    this.held.add(number);
  }

  /** Of the ones that were opened and are not in the list any more, those that were excluded. */
  private async excludedOf(entries: Entry[]): Promise<Entry[]> {
    const there = new Set(entries.map(({ number }) => number));
    const gone = [...this.held].filter((number) => !there.has(number));
    const now = await Promise.all(
      gone.map((number) =>
        entryDetail(number).catch((problem: unknown) => {
          if (problem instanceof Refused && problem.status === 404) return null; // for good
          throw problem;
        }),
      ),
    );
    return now.flatMap((detail) => (detail?.entry.excluded ? [detail.entry] : []));
  }

  /** The lines of the list: what makes up the figure, and what was just excluded, in its place. */
  lines({ entries }: Behind): Entry[] {
    const lines = [...entries];
    const there = new Set(entries.map(({ number }) => number));
    for (const entry of this.excluded) {
      if (there.has(entry.number)) continue;
      const above = this.order.slice(0, this.order.indexOf(entry.number)).reverse();
      const after = lines.findIndex(({ number }) =>
        number === above.find((one) => lines.some((line) => line.number === one)),
      );
      lines.splice(after + 1, 0, entry);
    }
    this.order = lines.map(({ number }) => number);
    return lines;
  }

  /** The latest change to a lançamento that the list has heard of. */
  revisionOf(number: number): number | undefined {
    const all = [...(this.listed?.entries ?? []), ...this.excluded];
    return all.find((entry) => entry.number === number)?.revision;
  }

  /** The same of what was put into a meta. */
  savingRevision(number: number): number | undefined {
    return this.listed?.savings.find((one) => one.number === number)?.revision;
  }

  /** The list of the address one is at, once there is one. The full list stays as it was until what
   * was just asked for is there. */
  get listed(): Listed | null {
    const { period, of } = parts(this.place);
    const { seen, answers } = this.list;
    const one = of === ALL ? answers?.split("/")[1] === ALL : answers?.startsWith(`${period}/${of}/`);
    return seen && one ? seen : null;
  }
}
