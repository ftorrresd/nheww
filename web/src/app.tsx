import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { Account } from "./account";
import { LOGGED_OUT, me, Refused, words } from "./api";
import type { LoggedIn, Person } from "./api-types";
import { CartaoDialog } from "./cartoes";
import { Chat } from "./chat";
import { setAhead, setClock, useClock } from "./clock";
import { Conversa } from "./conversa";
import { CotaDialog } from "./cotas";
import { AddEntry, EditEntry } from "./edit";
import type { Editable } from "./entry";
import { Finder } from "./finder";
import { BackToSearch, Finding, MarkFound } from "./finding";
import { isInstalled } from "./install";
import { forget, Kept, whenForgotten } from "./kept";
import { Login } from "./login";
import { MetaDialog, type Moving, SavingDialog } from "./metas";
import { forgetNotifications, resumeNotifications } from "./notifications";
import { Panel } from "./painel";
import { useFigures } from "./painel-line";
import { PainelPage } from "./painel-page";
import { foundAt, messageAt, parts, searchAt, SHARED, swap, usePlace } from "./place";
import { amountOf } from "./quote";
import { useWide } from "./screen";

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
      <main class="page">
        <p role="alert">{who.problem}</p>
        <button type="button" class="main" onClick={ask}>
          Tentar de novo
        </button>
      </main>
    );
  }
  return <Casa key={who.person.id} person={who.person} kept={who.kept} place={place} />;
}

/** What a person who is logged in has open. The conversa stays connected behind other pages. On a
 * computer the Painel is beside it; on a phone it opens over it, and leaves it where it was. */
function Casa({ person, kept, place }: { person: Person; kept: Kept; place: string }) {
  const chat = useMemo(() => new Chat(person, kept), []);
  const panel = useMemo(() => new Panel(chat, kept), []);
  const finder = useMemo(() => new Finder(chat), []);
  const wide = useWide();
  useClock();
  const [closed, setClosed] = useState(kept.painelClosed !== null); // of the Painel, on a wide screen
  const again = useRef({ place, opened: false }); // the line at the top opened it, at this address
  if (again.current.place !== place) again.current = { place, opened: false };
  const [editing, setEditing] = useState<Editable>(); // a lançamento
  const [cota, setCota] = useState<number | "new">(); // in its form
  const [cartao, setCartao] = useState<number | "new">(); // likewise
  const [meta, setMeta] = useState<number | "new">();
  const [saving, setSaving] = useState<Moving>(); // money of a meta
  const [adding, setAdding] = useState(false);
  const open = parts(place).painel;
  if (open) panel.go(place);
  // What is beside the conversa on a wide screen. Whatever else takes this place for a while leaves
  // `closed` as it is, and the Painel comes back as it was, or stays closed.
  const { searching, found } = searchAt(place);
  const beside = wide && !searching && (open || !closed);
  const searched = useRef(false); // until now: the Painel that comes back leaves the focus where it is
  const close = (shut: boolean) => {
    kept.painelClosed = shut ? panel.place : null;
    setClosed(shut);
  };
  useEffect(() => {
    if (wide && open && closed) close(false); // a link into it
  }, [wide, open, closed]);
  const toggle = () => {
    // Before the button that has the focus goes with it. Safari gives buttons none by itself.
    document.querySelector<HTMLElement>(".month-line")?.focus();
    if (beside && open) swap("#"); // a narrow window shows the conversa then
    if (searching) swap("#"); // the Painel takes the place of the search
    again.current = { place: searching ? "#" : place, opened: !beside };
    close(beside);
  };
  const [visits, setVisits] = useState(0); // to messages that were found; the same one can be gone to again
  const listFrom = useRef<string | null>(null); // where the list was opened from, on a phone
  const visit = (message: number) => {
    setVisits(visits + 1);
    if (!wide) listFrom.current = (history.state as { from: string | null }).from;
    // Beside the list there is nothing to go back to: "back" leaves the search.
    if (wide) swap(foundAt(message));
    else location.hash = foundAt(message);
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
    if (wide) document.querySelector<HTMLElement>(".conversa header a.icon")?.focus();
  };
  useEffect(() => {
    searched.current = searching;
    if (!searching) finder.empty();
  }, [searching]);
  useEffect(() => {
    if (!searching) return;
    const key = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented || document.querySelector("dialog[open]")) return;
      const at = event.target as Element;
      if (at.closest(".writing")) return; // it is about the message being written
      if (at.closest<HTMLInputElement>(".finding input")?.value) return; // the first one empties it
      const last = document.querySelector<HTMLElement>(`[data-result="${finder.opened}"]`);
      if (at.closest(".messages") && last) last.focus();
      else if (found !== null && !wide) history.back();
      else endSearch();
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  });
  useEffect(() => chat.start(), [chat]);
  useEffect(() => panel.start(), [panel]);
  useEffect(() => void resumeNotifications(kept), [kept]);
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
  if (place !== "#conta") {
    return (
      <div class={beside || (wide && searching) ? "casa beside" : "casa"}>
        <Conversa
          chat={chat}
          panel={panel}
          covered={!wide && (open || (searching && found === null))}
          beside={wide ? { shown: beside, toggle } : undefined}
          searching={wide && searching}
          instead={!wide && found !== null ? <BackToSearch onClose={endSearch} /> : undefined}
          onEdit={setEditing}
          onSaving={setSaving}
        />
        {searching && (wide || found === null) && (
          <Finding {...{ chat, finder, wide }} shown={found} onOpen={visit} onClose={endSearch} />
        )}
        {found !== null && <MarkFound key={visits} finder={finder} place={found} />}
        {(open || beside) && (
          <PainelPage
            key={panel.of}
            panel={panel}
            wide={wide}
            quiet={again.current.opened || searched.current}
            onClose={wide ? toggle : undefined}
            onEdit={setEditing}
            onCota={setCota}
            onCartao={setCartao}
            onMeta={setMeta}
            onSaving={setSaving}
            onAdd={() => setAdding(true)}
          />
        )}
        {adding && (
          <AddEntry
            me={person.id}
            onAdded={({ detail: { entry }, expected }) =>
              panel.tell(
                [`Registrado: ${entry.counterparty}, ${amountOf(entry)}.`, expected].filter(Boolean).join(" "),
              )
            }
            onAlready={setEditing}
            onClose={() => setAdding(false)}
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
        {cartao !== undefined && (
          <EditingCartao panel={panel} which={cartao} onClose={() => setCartao(undefined)} />
        )}
        {meta !== undefined && <EditingMeta panel={panel} which={meta} onClose={() => setMeta(undefined)} />}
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
  const unsent = async () =>
    Math.max(chat.waiting.length + chat.taps.length, await kept.countWaiting());
  return <Account name={person.name} unsent={unsent} kept={kept} />;
}

interface EditingProps extends Editable {
  chat: Chat;
  panel: Panel;
  onClose: () => void;
}

/** The form to correct a lançamento of either page. It is in neither, so that it stays, with what was
 * typed, when a tablet is turned and one of them goes. */
function Editing({ number, whole, typed, chat, panel, onClose }: EditingProps) {
  const [, render] = useState(0);
  useEffect(() => chat.watch(() => render((n) => n + 1)), [chat]);
  useFigures(panel);
  const heard = Math.max(chat.revisionOf(number) ?? 0, panel.revisionOf(number) ?? 0);
  const close = () => closed(onClose);
  return <EditEntry {...{ number, whole, typed }} revision={heard || undefined} onClose={close} />;
}

/** The form of a cota, in neither page for the same reason. */
function EditingCota({ panel, which, onClose }: { panel: Panel; which: number | "new"; onClose: () => void }) {
  useFigures(panel);
  return <CotaDialog panel={panel} which={which} onClose={(gone) => closed(onClose, gone)} />;
}

/** And the one of a cartão. */
function EditingCartao({ panel, which, onClose }: { panel: Panel; which: number | "new"; onClose: () => void }) {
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
    document.querySelector<HTMLElement>(".painel h1")?.focus({ preventScroll: true });
  }
}
