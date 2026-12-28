import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { Account } from "./account";
import { LOGGED_OUT, me, Refused, words } from "./api";
import type { Person } from "./api-types";
import { Chat } from "./chat";
import { Conversa } from "./conversa";
import { isInstalled } from "./install";
import { forget, Kept, whenForgotten } from "./kept";
import { Login } from "./login";

/** The page is in the address after "#", so "back" works and the program serves one page only. */
function usePlace(): string {
  const [place, setPlace] = useState(location.hash);
  useEffect(() => {
    const moved = () => setPlace(location.hash);
    addEventListener("hashchange", moved);
    return () => removeEventListener("hashchange", moved);
  }, []);
  return place;
}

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

/** What a person who is logged in has open. The conversa stays connected behind other pages. */
function Casa({ person, kept, place }: { person: Person; kept: Kept; place: string }) {
  const chat = useMemo(() => new Chat(person, kept), []);
  useEffect(() => chat.start(), [chat]);
  useEffect(() => {
    // So that the browser does not throw away what waits to be sent when the device is full. Only
    // from the installed app: there it is granted, and elsewhere some browsers ask the person.
    if (isInstalled) void navigator.storage?.persist?.().catch(() => {});
  }, []);
  if (place !== "#conta") return <Conversa chat={chat} />;
  const unsent = async () =>
    Math.max(chat.waiting.length + chat.taps.length, await kept.countWaiting());
  return <Account unsent={unsent} />;
}
