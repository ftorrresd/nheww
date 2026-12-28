import { useCallback, useEffect, useMemo, useState } from "preact/hooks";
import { Account } from "./account";
import { LOGGED_OUT, me, Refused, words } from "./api";
import type { Person } from "./api-types";
import { Chat } from "./chat";
import { Conversa } from "./conversa";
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

type Who = Person | "asking" | "nobody" | { problem: string };

export function App() {
  const [who, setWho] = useState<Who>("asking");
  const place = usePlace();

  const ask = useCallback(async () => {
    setWho("asking");
    try {
      setWho(await me());
    } catch (problem) {
      setWho(
        problem instanceof Refused && problem.status === 401
          ? "nobody"
          : { problem: words(problem) },
      );
    }
  }, []);

  useEffect(() => {
    void ask();
    // This device was disconnected, here or from another one.
    const loggedOut = () => setWho("nobody");
    addEventListener(LOGGED_OUT, loggedOut);
    return () => removeEventListener(LOGGED_OUT, loggedOut);
  }, [ask]);

  if (who === "asking") return <main aria-busy="true" />;
  if (who === "nobody") return <Login onDone={setWho} />;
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
  return <Casa key={who.id} person={who} place={place} />;
}

/** What a person who is logged in has open. The conversa stays connected behind other pages. */
function Casa({ person, place }: { person: Person; place: string }) {
  const chat = useMemo(() => new Chat(person), []);
  useEffect(() => chat.start(), [chat]);
  return place === "#conta" ? <Account /> : <Conversa chat={chat} />;
}
