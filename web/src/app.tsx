import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { Account } from "./account";
import { LOGGED_OUT, me, Refused, words } from "./api";
import type { ExtratoRead, LoggedIn, Opens, Person } from "./api-types";
import { CartaoDialog, type WhichCartao } from "./cartoes";
import { Chat } from "./chat";
import { setAhead, setClock, useClock } from "./clock";
import { inConferencia } from "./conferencias";
import { ContaDialog, type WhichConta } from "./contas";
import { Conversa } from "./conversa";
import { CotaDialog, type WhichCota } from "./cotas";
import { AddEntry, type Completing, EditEntry } from "./edit";
import type { Editable } from "./entry";
import { Finder } from "./finder";
import { BackToSearch, Finding, MarkFound } from "./finding";
import { isInstalled } from "./install";
import { forget, Kept, whenForgotten } from "./kept";
import { Login } from "./login";
import { MetaDialog, type Moving, SavingDialog } from "./metas";
import { followNotifications, forgetNotifications } from "./notifications";
import { Opened } from "./opening";
import { Panel } from "./painel";
import { useFigures } from "./painel-line";
import { PainelPage } from "./painel-page";
import { foundAt, messageAt, parts, searchAt, SHARED, swap, usePlace } from "./place";
import { amountOf } from "./quote";
import { useRail, useVisibleScreen } from "./screen";
import { Header, Rail, Tabs, whereIs } from "./shell";

type Who = { person: Person; kept: Kept } | "asking" | "nobody" | { problem: string };

// How long the program has to say who is logged in, before the app opens with what it kept.
const PATIENCE = 4_000;

export function App() {
  const [who, setWho] = useState<Who>("asking");
  const now = useRef(who);
  now.current = who;
  const place = usePlace();

  /** Nothing is shown before the casa's clock is known: the program tells it with who is logged in,
   * and without the program it is the one that was kept. */
  const show = useCallback((person: Person, kept: Kept) => {
    setClock(kept.timezone);
    setAhead(kept.ahead);
    setWho({ person, kept });
  }, []);

  const enter = useCallback(async ({ timezone, ...person }: LoggedIn) => {
    const kept = await Kept.open(person);
    kept.timezone = timezone;
    show(person, kept);
  }, []);

  /** The program says who is logged in. When it cannot be reached, it is whoever was, with what
   * this device kept; the live feed finds out later if that is no longer so. */
  const ask = useCallback(async () => {
    setWho("asking");
    const last = await Kept.lastOpen();
    try {
      await enter(await me(last ? PATIENCE : 5 * PATIENCE));
    } catch (problem) {
      const said = words(problem);
      if (problem instanceof Refused && problem.status === 401) return; // loggedOut, below
      if (last) show(last.person, last.kept);
      else setWho({ problem: said });
    }
  }, [enter]);

  useEffect(() => {
    // This device was disconnected, here or from another one: nothing stays on it.
    const loggedOut = async () => {
      if (now.current === "nobody") return; // a wrong password
      setWho("asking");
      await Promise.all([forget(location.hash === SHARED), forgetNotifications().catch(() => {})]);
      setWho("nobody");
    };
    whenForgotten(ask);
    void ask();
    addEventListener(LOGGED_OUT, loggedOut);
    return () => removeEventListener(LOGGED_OUT, loggedOut);
  }, [ask]);

  if (who === "asking") return <main aria-busy="true" />;
  if (who === "nobody") return <Login onDone={enter} />;
  if ("problem" in who) {
    return (
      <main class="alone">
        <p role="alert">{who.problem}</p>
        <button type="button" class="main" onClick={ask}>
          Tentar de novo
        </button>
      </main>
    );
  }
  return <Casa key={who.person.id} person={who.person} kept={who.kept} place={place} />;
}

/** What a person who is logged in has open: one place at a time. The conversa stays under the others, connected and
 * where it was. */
function Casa({ person, kept, place }: { person: Person; kept: Kept; place: string }) {
  const chat = useMemo(() => new Chat(person, kept), []);
  const panel = useMemo(() => new Panel(chat, kept), []);
  const finder = useMemo(() => new Finder(chat), []);
  const rail = useRail();
  const app = useRef<HTMLDivElement>(null);
  useVisibleScreen(app);
  useClock();
  const [editing, setEditing] = useState<Editable>(); // a lançamento
  const [cota, setCota] = useState<WhichCota>(); // in its form
  const [conta, setConta] = useState<WhichConta>(); // likewise
  const [cartao, setCartao] = useState<WhichCartao>();
  const [meta, setMeta] = useState<number | "new">();
  const [saving, setSaving] = useState<Moving>(); // money of a meta
  const [opened, setOpened] = useState<Opens>(); // the form of what a line of the conversa is about
  const [adding, setAdding] = useState<"new" | Completing>();
  const open = parts(place).painel;
  if (open) panel.go(place);
  const { searching, found } = searchAt(place);
  const [visits, setVisits] = useState(0); // to messages that were found; the same one can be gone to again
  const listFrom = useRef<string | null>(null); // where the list was opened from
  const visit = (message: number) => {
    setVisits(visits + 1);
    listFrom.current = (history.state as { from: string | null }).from;
    location.hash = foundAt(message);
  };
  useEffect(() => {
    if (found === null) return;
    if (finder.words.length) void chat.show(found);
    else {
      swap("#"); // a reload: what was looked for is not kept
      chat.goTo(found);
    }
  }, [chat, found, visits]);
  const endSearch = () => {
    const { from } = history.state as { from: string | null };
    // As if it had never been opened, unless the app began here.
    if (from !== null && !searchAt(from).searching) history.back();
    else if (from !== null && listFrom.current !== null) history.go(-2);
    else swap("#");
  };
  useEffect(() => {
    if (!searching) finder.empty();
  }, [searching]);
  useEffect(() => {
    if (!searching) return;
    const key = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented || document.querySelector("dialog[open]")) return;
      const at = event.target as Element;
      if (at.closest(".writing")) return; // it is about the message being written
      if (at.closest<HTMLInputElement>(".finding input")?.value) return; // the first one empties it
      if (found !== null) history.back();
      else endSearch();
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  });
  useEffect(() => chat.start(), [chat]);
  useEffect(() => panel.start(), [panel]);
  useEffect(() => followNotifications(kept), [kept]);
  useEffect(() => {
    const message = messageAt(place);
    if (message === null) return;
    swap("#"); // once: a reload does not go there again
    chat.goTo(message);
  }, [chat, place]);
  const looked = useRef(false);
  useEffect(() => {
    const sharing = place === SHARED;
    if (looked.current && !sharing) return;
    looked.current = true;
    if (sharing) swap("#");
    void chat.takeShared(sharing);
  }, [chat, place]);
  useEffect(() => {
    // So that the browser does not throw away what waits to be sent when the device is full. Only
    // from the installed app: there it is granted, and elsewhere some browsers ask the person.
    if (isInstalled) void navigator.storage?.persist?.().catch(() => {});
  }, []);
  useEffect(() => panel.tell(""), [panel, place]); // of the place one was at
  const where = whereIs(place);
  const at = inConferencia(place) ? "conversa" : where; // where it was opened from, and "back" leads
  const covered = where !== "conversa" || (searching && found === null);
  const add = () => {
    panel.tell("");
    setAdding("new");
  };
  const register = ({ id, asks }: ExtratoRead) => (asks === "new_cartao" ? setCartao : setConta)({ extrato: id });
  const unsent = async () => Math.max(chat.waiting.length + chat.taps.length, await kept.countWaiting());
  return (
    <div class="casa" ref={app}>
      {rail && <Rail me={person} where={at} />}
      <Header {...{ chat, rail, where, place }} onAdd={add} />
      {/* In the conversa its line says it */}
      <Told {...{ panel }} quiet={!covered} />
      <div class="room">
        <Conversa
          {...{ chat, panel, covered }}
          instead={found !== null ? <BackToSearch onClose={endSearch} /> : undefined}
          onEdit={setEditing}
          onSaving={setSaving}
          onRegister={register}
          onOpen={setOpened}
        />
        {searching && found === null && <Finding {...{ chat, finder }} onOpen={visit} />}
        {found !== null && <MarkFound key={visits} finder={finder} place={found} />}
        {open && (
          <PainelPage
            key={panel.of}
            panel={panel}
            onEdit={setEditing}
            onComplete={setAdding}
            onCota={setCota}
            onConta={setConta}
            onCartao={setCartao}
            onMeta={setMeta}
            onSaving={setSaving}
            onRegister={register}
          />
        )}
        {where === "account" && <Account name={person.name} unsent={unsent} kept={kept} />}
      </div>
      {!rail && <Tabs me={person} where={at} />}
      {adding && (
        <AddEntry
          me={person.id}
          completing={adding === "new" ? undefined : adding}
          onAdded={({ detail: { entry }, expected }) =>
            panel.tell(
              [`Registrado: ${entry.counterparty}, ${amountOf(entry)}.`, expected].filter(Boolean).join(" "),
            )
          }
          onAlready={setEditing}
          onClose={() => setAdding(undefined)}
        />
      )}
      {editing !== undefined && (
        <Editing
          number={editing.number}
          whole={editing.whole}
          typed={editing.typed}
          chat={chat}
          panel={panel}
          onClose={() => setEditing(undefined)}
        />
      )}
      {cota !== undefined && <EditingCota panel={panel} which={cota} onClose={() => setCota(undefined)} />}
      {conta !== undefined && (
        <EditingConta me={person.id} panel={panel} which={conta} onClose={() => setConta(undefined)} />
      )}
      {cartao !== undefined && (
        <EditingCartao panel={panel} which={cartao} onClose={() => setCartao(undefined)} />
      )}
      {meta !== undefined && <EditingMeta panel={panel} which={meta} onClose={() => setMeta(undefined)} />}
      {opened && <Opened panel={panel} what={opened} onClose={() => closed(() => setOpened(undefined))} />}
      {saving && (
        <EditingSaving
          key={"number" in saving ? saving.number : "new"}
          {...{ chat, panel }}
          what={saving}
          onAlready={setSaving}
          onClose={() => setSaving((now) => (now === saving ? undefined : now))}
        />
      )}
    </div>
  );
}

/** What was just done, on every place but the one where it is seen. */
function Told({ panel, quiet }: { panel: Panel; quiet: boolean }) {
  useFigures(panel);
  return (
    <p class={quiet ? "hidden" : "told done"} role={quiet ? undefined : "status"}>
      {!quiet && panel.told}
    </p>
  );
}

interface EditingProps extends Editable {
  chat: Chat;
  panel: Panel;
  onClose: () => void;
}

/** The form to correct a lançamento, from the conversa or the Painel. It is part of neither, so it follows what both
 * hear of it. */
function Editing({ number, whole, typed, chat, panel, onClose }: EditingProps) {
  const [, render] = useState(0);
  useEffect(() => chat.watch(() => render((n) => n + 1)), [chat]);
  useFigures(panel);
  const heard = Math.max(chat.revisionOf(number) ?? 0, panel.revisionOf(number) ?? 0);
  const close = () => closed(onClose);
  return <EditEntry {...{ number, whole, typed }} revision={heard || undefined} onClose={close} />;
}

/** The form of a cota. It too is no part of the Painel, which may go somewhere else under it. */
function EditingCota({ panel, which, onClose }: { panel: Panel; which: WhichCota; onClose: () => void }) {
  useFigures(panel);
  return <CotaDialog panel={panel} which={which} onClose={(gone) => closed(onClose, gone)} />;
}

interface EditingContaProps {
  me: number;
  panel: Panel;
  which: WhichConta;
  onClose: () => void;
}

/** And the one of a conta. */
function EditingConta({ me, panel, which, onClose }: EditingContaProps) {
  useFigures(panel);
  return <ContaDialog {...{ me, panel, which }} onClose={(gone) => closed(onClose, gone)} />;
}

/** And the one of a cartão. */
function EditingCartao({ panel, which, onClose }: { panel: Panel; which: WhichCartao; onClose: () => void }) {
  useFigures(panel);
  return <CartaoDialog panel={panel} which={which} onClose={(gone) => closed(onClose, gone)} />;
}

/** The one of a meta. */
function EditingMeta({ panel, which, onClose }: { panel: Panel; which: number | "new"; onClose: () => void }) {
  useFigures(panel);
  return <MetaDialog panel={panel} which={which} onClose={(gone) => closed(onClose, gone)} />;
}

interface EditingSavingProps {
  chat: Chat;
  panel: Panel;
  what: Moving;
  onAlready: (what: Moving) => void;
  onClose: () => void;
}

/** And the one of the money put into it or taken out. */
function EditingSaving({ chat, panel, what, onAlready, onClose }: EditingSavingProps) {
  const [, render] = useState(0);
  useEffect(() => chat.watch(() => render((n) => n + 1)), [chat]);
  useFigures(panel);
  const heard =
    "number" in what
      ? Math.max(chat.savingRevision(what.number) ?? 0, panel.savingRevision(what.number) ?? 0)
      : 0;
  return <SavingDialog {...{ panel, what, onAlready }} revision={heard} onClose={() => closed(onClose)} />;
}

function closed(onClose: () => void, gone = false) {
  onClose();
  // What it was opened from is not on the page any more, or is about to go.
  if (gone || document.activeElement === document.body) {
    document.querySelector<HTMLElement>("h1")?.focus({ preventScroll: true });
  }
}
