import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { Account } from "./account";
import { LOGGED_OUT, me, Refused, words } from "./api";
import type { Person } from "./api-types";
import { Chat } from "./chat";
import { Conversa } from "./conversa";
import { isInstalled } from "./install";
import { forget, Kept, whenForgotten } from "./kept";
import { Login } from "./login";
import { Panel } from "./painel";
import { PainelPage } from "./painel-page";
import { usePlace } from "./place";
import { useWide } from "./screen";

type Who = { person: Person; kept: Kept } | "asking" | "nobody" | { problem: string };

// How long the program has to say who is logged in, before the app opens with what it kept.
const PATIENCE = 4_000;

export function App() {
  const [who, setWho] = useState<Who>("asking");
  const now = useRef(who);
  now.current = who;
  const place = usePlace();

  const enter = useCallback(async (person: Person) => {
    setWho({ person, kept: await Kept.open(person) });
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
      setWho(last ?? { problem: said });
    }
  }, [enter]);

  useEffect(() => {
    // This device was disconnected, here or from another one: nothing stays on it.
    const loggedOut = async () => {
      if (now.current === "nobody") return; // a wrong password
      setWho("asking");
      await forget();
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
  const wide = useWide();
  const open = place.startsWith("#painel");
  if (open) panel.go(place);
  useEffect(() => chat.start(), [chat]);
  useEffect(() => panel.start(), [panel]);
  useEffect(() => {
    // So that the browser does not throw away what waits to be sent when the device is full. Only
    // from the installed app: there it is granted, and elsewhere some browsers ask the person.
    if (isInstalled) void navigator.storage?.persist?.().catch(() => {});
  }, []);
  if (place !== "#conta") {
    return (
      <div class="casa">
        <Conversa chat={chat} panel={panel} covered={open && !wide} />
        {(open || wide) && <PainelPage key={panel.of} panel={panel} wide={wide} />}
      </div>
    );
  }
  const unsent = async () => Math.max(chat.waiting.length, await kept.countWaiting());
  return <Account unsent={unsent} />;
}
