// Everything the web app asks of the program. The shapes come from it (api-types.ts).
import type {
  RelatorioChange,
  RelatorioOutdated,
  RelatorioSaid,
  Relatorios,
  RelatorioSeen,
  RelatorioTried,
  AbsentAnswered,
  Added,
  Alike,
  Around,
  AtalhoShown,
  Behind,
  Came,
  CartaoChange,
  CartaoOutdated,
  CartaoSeen,
  Cartoes,
  Categories,
  CategoryGiven,
  Choices,
  Confirmed,
  ContaChange,
  ContaOutdated,
  AnswerDone,
  AnswerTapped,
  AnswerWritten,
  ConferenciaBehind,
  ConferenciaShown,
  IsExtrato,
  JointGiven,
  IsOf,
  Contas,
  ContaSeen,
  CotaChange,
  CotaGiven,
  CotaOutdated,
  Cotas,
  CotaSeen,
  Delete,
  Devices,
  Discard,
  Dismissed,
  Doing,
  Download,
  Ending,
  EntryCorrection,
  EntryDetail,
  FaturaBehind,
  Find,
  Finds,
  FixoGiven,
  Fixos,
  Item,
  LoggedIn,
  LogIn,
  Merging,
  MetaBehind,
  MetaChange,
  MetaOutdated,
  Metas,
  MetaSeen,
  Mine,
  NewAtalho,
  NewCartao,
  NewConta,
  NewEntry,
  NewRelatorio,
  Newer,
  NewFixo,
  NewMessage,
  NewMeta,
  NewPassword,
  Notes,
  NewSaving,
  News,
  OfferTaken,
  OnScreen,
  Opening,
  Outdated,
  Page,
  Painel,
  Problem,
  Proposed,
  PushAddress,
  PushKey,
  Reach,
  React,
  Removing,
  SavingCorrection,
  SavingDetail,
  SavingOutdated,
  SavingsAlike,
  SavingSeen,
  Search,
  Seen,
  Tap,
  Unfit,
  Uploaded,
} from "./api-types";

/** Something that did not work, in words for the person. */
export class Refused extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly answer?: Partial<Outdated & CotaOutdated & CartaoOutdated & ContaOutdated & MetaOutdated & RelatorioOutdated & Unfit & Alike>, // what else the program said
  ) {
    super(message);
  }
}

export const LOGGED_OUT = "nheww:logged-out";

const NO_CONNECTION = "Não deu para falar com o nheww. Veja se você está com internet.";

declare global {
  // The first question of all, which src/early.ts asks before the app is there. Taken once.
  var whoIsHere: Promise<Response> | undefined;
}

/** The answer to it, for as long as `fetch` would wait for one of its own. */
function early(signal: AbortSignal): Promise<Response> | undefined {
  const { whoIsHere } = globalThis;
  globalThis.whoIsHere = undefined;
  const late = new Promise<never>((_, reject) => signal.addEventListener("abort", () => reject(signal.reason)));
  return whoIsHere && Promise.race([whoIsHere, late]);
}

async function ask(
  method: string,
  address: string,
  body?: unknown,
  signal?: AbortSignal,
  keepalive = false, // it goes even if the page is closed meanwhile
  told: Record<string, string> = {}, // more headers
  begun?: Promise<Response>, // it was asked already
): Promise<Response> {
  let answer: Response;
  try {
    answer = await (begun ??
      fetch(address, {
        method,
        signal,
        keepalive,
        ...(body === undefined
          ? {}
          : {
              body: JSON.stringify(body),
              headers: { "content-type": "application/json", ...told },
            }),
      }));
  } catch {
    throw new Refused(NO_CONNECTION, 0);
  }
  if (answer.ok) return answer;
  throw refused(answer.status, await answer.text().catch(() => ""));
}

function refused(status: number, answer: string): Refused {
  if (status === 401) dispatchEvent(new Event(LOGGED_OUT));
  let said: Problem & Partial<Outdated & CotaOutdated & CartaoOutdated & ContaOutdated & MetaOutdated & RelatorioOutdated & Unfit & Alike> = {
    error: "O nheww teve um problema. Tente de novo daqui a pouco.",
  };
  try {
    said = JSON.parse(answer);
  } catch {
    // Not from the program itself: the proxy in front, or a failure without words.
  }
  return new Refused(said.error, status, said);
}

async function read<T>(asked: Promise<Response>): Promise<T> {
  const answer = await asked;
  try {
    return (await answer.json()) as T;
  } catch {
    throw new Refused(NO_CONNECTION, 0); // lost in the middle of the answer
  }
}

export const me = (milliseconds: number) => {
  const signal = AbortSignal.timeout(milliseconds);
  return read<LoggedIn>(ask("GET", "/api/me", undefined, signal, false, {}, early(signal)));
};
export const logIn = (sent: LogIn) => read<LoggedIn>(ask("POST", "/api/login", sent));
export const changePassword = (sent: NewPassword) => ask("PUT", "/api/password", sent);
export const devices = () => read<Devices>(ask("GET", "/api/devices"));
export const disconnect = (id: number) => ask("DELETE", `/api/devices/${id}`);

export const atalho = () => read<AtalhoShown>(ask("GET", "/api/atalho"));
/** Makes one, in the place of the one there was. The code is told this once. */
export const makeAtalho = () => read<NewAtalho>(ask("POST", "/api/atalho"));
export const cancelAtalho = () => ask("DELETE", "/api/atalho");

export const remembered = () => read<Notes>(ask("GET", "/api/notes"));
export const forget = (id: number) => ask("DELETE", `/api/notes/${id}`);

/** A phone that changes networks can leave a request without an answer for minutes. */
const soon = () => AbortSignal.timeout(20_000);
const READING = 90_000;

/** Disconnects the device in use. The program knows which one that is, and the page may not have heard yet. */
export async function logOut(): Promise<void> {
  const signal = soon();
  const all = await read<Devices>(ask("GET", "/api/devices", undefined, signal));
  const here = all.devices.find((device) => device.this);
  if (here) await ask("DELETE", `/api/devices/${here.id}`, undefined, signal);
}

/** When the person made what is being sent, by this device's clock, and what that clock says now: the
 * program counts back from its own, so this one may be wrong. Headers, which a program of another
 * version ignores: a field it does not know is refused (`made_at` in web/wire.py). */
const madeAt = (at: number) => ({ "nheww-made-at": `${at}`, "nheww-clock": `${Date.now()}` });

/** The last messages, or as many as it takes to have everything since the last one read. */
export const conversa = (lastRead: number | null) =>
  read<Opening>(
    ask("GET", `/api/conversa${lastRead === null ? "" : `?read=${lastRead}`}`, undefined, soon()),
  );
export const older = (before: number) =>
  read<Page>(ask("GET", `/api/conversa/older?before=${before}`, undefined, soon()));
export const newer = (after: number) =>
  read<Newer>(ask("GET", `/api/conversa/newer?after=${after}`, undefined, soon()));
/** The messages before and after one of them, which is there as well. */
export const around = (place: number) =>
  read<Around>(ask("GET", `/api/conversa/around?place=${place}`, undefined, soon()));
/** What this person wrote before a place. */
export const mine = (before: number) =>
  read<Mine>(ask("GET", `/api/conversa/mine?before=${before}`, undefined, soon()));
/** What has these words. In the body: an address is something a server may write down. */
export const find = (sent: Find) =>
  read<Finds>(ask("POST", "/api/conversa/search", sent, soon()));
/** `at`: when it was written or recorded, by this device's clock. */
export const write = (sent: NewMessage, at: number) =>
  read<Item>(ask("POST", "/api/conversa", sent, soon(), false, madeAt(at)));

const STALLED = 45_000; // without a byte going out, or an answer once all of them are there

/** Send a file. `chosen`: from what is on the device, so an audio was not recorded here. `onProgress` is told how many of its bytes are gone: fetch cannot tell. */
export function upload(file: Blob, chosen: boolean, onProgress: (sent: number) => void): Promise<Uploaded> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    let timer: ReturnType<typeof setTimeout>;
    const alive = () => {
      clearTimeout(timer);
      timer = setTimeout(() => request.abort(), STALLED);
    };
    request.upload.onprogress = ({ loaded }) => {
      alive();
      onProgress(loaded);
    };
    request.onload = () => {
      const { status, responseText } = request;
      try {
        if (status !== 200) throw refused(status, responseText);
        resolve(JSON.parse(responseText) as Uploaded);
      } catch (problem) {
        reject(problem instanceof Refused ? problem : new Refused(NO_CONNECTION, 0));
      }
    };
    request.onerror = request.onabort = () => reject(new Refused(NO_CONNECTION, 0));
    request.onloadend = () => clearTimeout(timer);
    request.open("POST", `/api/files${chosen ? "?chosen" : ""}`);
    request.setRequestHeader("content-type", "application/octet-stream");
    alive();
    request.send(file);
  });
}

/** `at`: when it was tapped, by this device's clock. */
export const tap = (sent: Tap, at: number) =>
  read<Item>(ask("POST", "/api/conversa/answer", sent, soon(), false, madeAt(at)));
export const discard = (sent: Discard) =>
  read<Item>(ask("POST", "/api/conversa/discard", sent, soon()));
export const react = (sent: React) =>
  read<Item>(ask("POST", "/api/conversa/react", sent, soon()));
/** What stays when a message is deleted. */
export const came = (place: number) =>
  read<Came>(ask("GET", `/api/conversa/came?place=${place}`, undefined, soon()));
export const erase = (sent: Delete) =>
  read<Item>(ask("POST", "/api/conversa/delete", sent, soon()));
/** How far this device has the conversa, and has shown it. */
export const reach = (sent: Reach) => ask("POST", "/api/conversa/reached", sent, soon());
export const doing = (sent: Doing) => ask("POST", "/api/conversa/doing", sent, soon());

/** The figures of a period (Period in money.py has how one is written); "" is this month. */
export const painel = (period: string) =>
  read<Painel>(ask("GET", `/api/painel${period && `?period=${period}`}`, undefined, soon()));
/** The latest `size` lançamentos behind a figure, and what all of them come to. */
export const behind = (period: string, of: string, size: number) =>
  read<Behind>(
    ask("GET", `/api/painel/entries?period=${period}&of=${of}&size=${size}`, undefined, soon()),
  );

/** The full list, or what of it is wanted. */
export const search = (wanted: Search) =>
  read<Behind>(ask("POST", "/api/painel/search", wanted, soon()));

/** All of that as a file, with the name that the program gives it. */
export async function download(wanted: Partial<Download>): Promise<File> {
  const answer = await ask("POST", "/api/painel/download", wanted, AbortSignal.timeout(READING));
  const name = /filename="([^"]+)"/.exec(answer.headers.get("content-disposition") ?? "")?.[1] ?? "lancamentos";
  try {
    const got = await answer.blob();
    return new File([got], name, { type: got.type });
  } catch {
    throw new Refused(NO_CONNECTION, 0); // lost in the middle of it
  }
}

export const choices = () => read<Choices>(ask("GET", "/api/choices", undefined, soon()));
const ofAll = (whole?: boolean) => (whole ? "?whole=1" : "");
/** `whole`: the purchase it is a parcela of, with all of them. */
export const entryDetail = (number: number, whole?: boolean) =>
  read<EntryDetail>(ask("GET", `/api/entries/${number}${ofAll(whole)}`, undefined, soon()));
export const addEntry = (sent: NewEntry) =>
  read<Added>(ask("POST", "/api/entries", sent, soon()));
export const correct = (number: number, sent: EntryCorrection) =>
  read<EntryDetail>(ask("PATCH", `/api/entries/${number}`, sent, soon()));
export const exclude = (number: number, sent: Seen) =>
  read<EntryDetail>(ask("POST", `/api/entries/${number}/exclude`, sent, soon()));
export const restore = (number: number, whole?: boolean) =>
  read<EntryDetail>(ask("POST", `/api/entries/${number}/restore${ofAll(whole)}`, undefined, soon()));

/** The list of categorias. Whatever is done to it is answered with the list as it is then. */
export const categories = () =>
  read<Categories>(ask("GET", "/api/categories", undefined, soon()));
export const addCategory = (sent: CategoryGiven) =>
  read<Categories>(ask("POST", "/api/categories", sent, soon()));
export const changeCategory = (id: number, sent: CategoryGiven) =>
  read<Categories>(ask("PATCH", `/api/categories/${id}`, sent, soon()));
export const mergeCategory = (id: number, sent: Merging) =>
  read<Categories>(ask("POST", `/api/categories/${id}/merge`, sent, soon()));
export const removeCategory = (id: number, sent: Removing) =>
  read<Categories>(ask("POST", `/api/categories/${id}/remove`, sent, soon()));

/** The cotas as they are from this month on. Whatever is done to one is answered with all of them. */
export const cotas = () => read<Cotas>(ask("GET", "/api/cotas", undefined, soon()));
export const addCota = (sent: CotaGiven) => read<Cotas>(ask("POST", "/api/cotas", sent, soon()));
/** One that joins others. */
export const joinCotas = (sent: JointGiven) => read<Cotas>(ask("POST", "/api/cotas/join", sent, soon()));
export const changeCota = (id: number, sent: CotaChange) =>
  read<Cotas>(ask("PATCH", `/api/cotas/${id}`, sent, soon()));
export const removeCota = (id: number, sent: CotaSeen) =>
  read<Cotas>(ask("POST", `/api/cotas/${id}/remove`, sent, soon()));

/** The contas, with the agência and the number of each. No device keeps this. */
export const contas = () => read<Contas>(ask("GET", "/api/contas", undefined, soon()));
export const addConta = (sent: NewConta) => read<Contas>(ask("POST", "/api/contas", sent, soon()));
export const changeConta = (id: number, sent: ContaChange) =>
  read<Contas>(ask("PATCH", `/api/contas/${id}`, sent, soon()));
export const removeConta = (id: number, sent: ContaSeen) =>
  read<Contas>(ask("POST", `/api/contas/${id}/remove`, sent, soon()));
/** How they are, when somebody changed the conta, or whose principal one is which, and so nothing was done. */
export const contasNow = (problem: unknown) =>
  problem instanceof Refused ? problem.answer?.contas : undefined;

/** The credit cards. Whatever is done to one is answered with all of them. */
export const cartoes = () => read<Cartoes>(ask("GET", "/api/cartoes", undefined, soon()));
export const addCartao = (sent: NewCartao) => read<Cartoes>(ask("POST", "/api/cartoes", sent, soon()));
export const changeCartao = (id: number, sent: CartaoChange) =>
  read<Cartoes>(ask("PATCH", `/api/cartoes/${id}`, sent, soon()));
export const removeCartao = (id: number, sent: CartaoSeen) =>
  read<Cartoes>(ask("POST", `/api/cartoes/${id}/remove`, sent, soon()));
export const fatura = (cartao: string, month: string) =>
  read<FaturaBehind>(ask("GET", `/api/cartoes/${cartao}/faturas/${month}`, undefined, soon()));
/** How the cartão is, when somebody changed it meanwhile and so nothing was done to it. */
export const cartaoNow = (problem: unknown) =>
  problem instanceof Refused ? problem.answer?.cartao : undefined;

/** How the cota is, when somebody changed it meanwhile and so nothing was done to it. */
export const cotaNow = (problem: unknown) =>
  problem instanceof Refused ? problem.answer?.cota : undefined;

/** What nheww tells by itself. Whatever is done to one is answered with all of them. */
export const relatorios = () => read<Relatorios>(ask("GET", "/api/relatorios", undefined, soon()));
export const addRelatorio = (sent: NewRelatorio) => read<Relatorios>(ask("POST", "/api/relatorios", sent, soon()));
export const changeRelatorio = (id: number, sent: RelatorioChange) =>
  read<Relatorios>(ask("PATCH", `/api/relatorios/${id}`, sent, soon()));
export const removeRelatorio = (id: number, sent: RelatorioSeen) =>
  read<Relatorios>(ask("POST", `/api/relatorios/${id}/remove`, sent, soon()));
/** The model looks up several things for it, one after the other. */
export const tryRelatorio = (sent: RelatorioTried) =>
  read<RelatorioSaid>(ask("POST", "/api/relatorios/try", sent, AbortSignal.timeout(2 * READING)));
/** How it is, when somebody changed it meanwhile and so nothing was done to it. */
export const relatorioNow = (problem: unknown) =>
  problem instanceof Refused ? problem.answer?.relatorio : undefined;

/** What the casa saves for. Whatever is done to a meta is answered with all of them. */
export const metas = () => read<Metas>(ask("GET", "/api/metas", undefined, soon()));
export const addMeta = (sent: NewMeta) => read<Metas>(ask("POST", "/api/metas", sent, soon()));
export const changeMeta = (id: number, sent: MetaChange) =>
  read<Metas>(ask("PATCH", `/api/metas/${id}`, sent, soon()));
export const removeMeta = (id: number, sent: MetaSeen) =>
  read<Metas>(ask("POST", `/api/metas/${id}/remove`, sent, soon()));
export const metaDetail = (id: string) =>
  read<MetaBehind>(ask("GET", `/api/metas/${id}`, undefined, soon()));
/** How the meta is, when it changed meanwhile and so nothing was done to it. */
export const metaNow = (problem: unknown) =>
  problem instanceof Refused ? problem.answer?.meta : undefined;

/** What each movimento of its extratos is. Beginning and ending one is answered with how it is then. */
/** An answer to what a conferência asks: with a tap, or in words, which nheww reads before it answers. */
export const answerAsked = (id: number, sent: AnswerTapped) =>
  read<AnswerDone>(ask("POST", `/api/conferencias/doubts/${id}/tap`, sent, soon()));
export const answerInWords = (id: number, sent: AnswerWritten) =>
  read<AnswerDone>(ask("POST", `/api/conferencias/doubts/${id}/write`, sent, AbortSignal.timeout(READING)));
export const conferenciaDetail = (id: string) =>
  read<ConferenciaBehind>(ask("GET", `/api/conferencias/${id}`, undefined, soon()));
export const beginConferencia = (id: number) =>
  read<ConferenciaShown>(ask("POST", `/api/conferencias/${id}/begin`, undefined, soon()));
/** Before it begins: it goes, and all that was read. Whoever does so is on its page, or at its item. */
export const discardConferencia = (id: number) => ask("POST", `/api/conferencias/${id}/discard`, undefined, soon());
/** The answers to what nheww asks about a file, by its number: is it an extrato, and of which conta? null: of none of those. */
export const sayIsExtrato = (file: number, answer: boolean) =>
  ask("POST", `/api/conferencias/files/${file}/is-extrato`, { answer } satisfies IsExtrato, soon());
export const sayConta = (file: number, answer: number | null) =>
  ask("POST", `/api/conferencias/files/${file}/conta`, { answer } satisfies IsOf, soon());
/** What a file says of its conta or cartão, for the form of a new one. It has the whole number, and is kept nowhere. */
export const proposedOf = (file: number) =>
  read<Proposed>(ask("GET", `/api/conferencias/files/${file}/proposed`, undefined, soon()));
/** One of its files goes, before it is compared: one that is not read yet, or an extrato. */
export const discardFile = (file: number) => ask("POST", `/api/conferencias/files/${file}/discard`, undefined, soon());
export const discardExtrato = (id: number) => ask("POST", `/api/conferencias/extratos/${id}/discard`, undefined, soon());
/** Compare it in spite of its sum. */
export const goOnWith = (id: number) => ask("POST", `/api/conferencias/extratos/${id}/go-on`, undefined, soon());
export const endConferencia = (id: number) =>
  read<ConferenciaShown>(ask("POST", `/api/conferencias/${id}/end`, undefined, soon()));
/** What to do with lançamentos that the extratos do not have. */
export const answerAbsent = (id: number, sent: AbsentAnswered) =>
  read<AnswerDone>(ask("POST", `/api/conferencias/${id}/absent`, sent, soon()));
export const undoConferencia = (id: number) =>
  read<ConferenciaShown>(ask("POST", `/api/conferencias/${id}/undo`, undefined, soon()));

/** Money put into a meta or taken out of it. Whatever is done to it is answered with how it is then. */
export const addSaving = (meta: number, sent: NewSaving) =>
  read<SavingDetail>(ask("POST", `/api/metas/${meta}/savings`, sent, soon()));
export const savingDetail = (number: number) =>
  read<SavingDetail>(ask("GET", `/api/savings/${number}`, undefined, soon()));
export const correctSaving = (number: number, sent: SavingCorrection) =>
  read<SavingDetail>(ask("PATCH", `/api/savings/${number}`, sent, soon()));
export const excludeSaving = (number: number, sent: SavingSeen) =>
  read<SavingDetail>(ask("POST", `/api/savings/${number}/exclude`, sent, soon()));
export const restoreSaving = (number: number) =>
  read<SavingDetail>(ask("POST", `/api/savings/${number}/restore`, undefined, soon()));
/** As `now` and `alikeOf`, of one of these. */
export const savingNow = (problem: unknown) =>
  problem instanceof Refused ? (problem.answer as Partial<SavingOutdated> | undefined)?.now : undefined;
export const savingsAlike = (problem: unknown) =>
  problem instanceof Refused ? (problem.answer as Partial<SavingsAlike> | undefined)?.alike : undefined;

/** What the casa pays or receives every month. Whatever is done to one is answered with the list. */
export const fixos = () => read<Fixos>(ask("GET", "/api/fixos", undefined, soon()));
export const addFixo = (sent: NewFixo) => read<Fixos>(ask("POST", "/api/fixos", sent, soon()));
export const changeFixo = (id: number, sent: FixoGiven) =>
  read<Fixos>(ask("PATCH", `/api/fixos/${id}`, sent, soon()));
export const endFixo = (id: number, month: string) =>
  read<Fixos>(ask("POST", `/api/fixos/${id}/end`, { month } satisfies Ending, soon()));
/** The button that nheww put in the conversa, or the one that leaves things as they are. */
export const takeOffer = (sent: OfferTaken) => ask("POST", "/api/fixos/offer", sent, soon());
export const confirmPrevisto = (sent: Confirmed) =>
  ask("POST", "/api/previstos/confirm", sent, soon());
export const dismissPrevisto = (sent: Dismissed) =>
  ask("POST", "/api/previstos/dismiss", sent, soon());
/** It was dismissed by mistake. */
export const expectPrevisto = (sent: Dismissed) =>
  ask("POST", "/api/previstos/expect", sent, soon());

/** How the lançamento is, when somebody changed it meanwhile and so nothing was done to it. */
export const now = (problem: unknown) =>
  problem instanceof Refused ? problem.answer?.now : undefined;
/** The field of a form that cannot be as it is. */
export const unfit = (problem: unknown) =>
  problem instanceof Refused ? problem.answer?.field : undefined;

/** The lançamentos and the previstos that may be what the person is adding, which was not recorded. */
export const alikeOf = (problem: unknown) => {
  const { alike, previstos } = (problem instanceof Refused && problem.answer) || {};
  return alike && previstos ? { alike, previstos } : undefined;
};

/** The live feed: what happens after a number of the conversa's sequence, until the connection
 * ends, however it ends. Throws only when it could not begin. */
export async function* live(after: number, signal: AbortSignal): AsyncGenerator<News> {
  const answer = await ask("GET", `/api/conversa/live?after=${after}`, undefined, signal);
  const reader = answer.body!.getReader();
  const decoder = new TextDecoder();
  let rest = "";
  for (;;) {
    let piece;
    try {
      piece = await reader.read();
    } catch {
      return;
    }
    if (piece.done) return;
    const events = (rest + decoder.decode(piece.value, { stream: true })).split("\n\n");
    rest = events.pop()!;
    for (const event of events) yield JSON.parse(event.slice("data: ".length)) as News;
  }
}

export const pushKey = () => read<PushKey>(ask("GET", "/api/notifications", undefined, soon()));
export const takePushes = (sent: PushAddress) => ask("PUT", "/api/notifications", sent, soon());
export const turnPushesOff = () => ask("DELETE", "/api/notifications", undefined, soon());
export const onScreen = (sent: OnScreen) => ask("PUT", "/api/on-screen", sent, soon(), true);

/** What to tell the person about anything that was thrown. */
export function words(problem: unknown): string {
  if (problem instanceof Refused) return problem.message;
  throw problem;
}

/** The same, of a change that a form or a button asked for. */
export const why = (problem: unknown) =>
  problem instanceof Refused && problem.status === 0
    ? "Sem conexão com o nheww. Tente de novo quando a conexão voltar."
    : words(problem);
