import { useEffect, useRef, useState } from "preact/hooks";
import { logIn, words } from "./api";
import type { LoggedIn } from "./api-types";
import { DevLogins } from "./dev";
import { Field } from "./field";
import { Logo } from "./logo";
import { sharedWaits } from "./kept";
import { messageAt, SHARED, toDownload } from "./place";
import { ThemeSwitch } from "./theme-button";

export function Login({ onDone }: { onDone: (person: LoggedIn) => void }) {
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [shared, setShared] = useState(false);
  const loginField = useRef<HTMLInputElement>(null);
  const passwordField = useRef<HTMLInputElement>(null);

  useEffect(() => {
    document.title = "Entrar · nheww";
    loginField.current?.focus();
    if (location.hash === SHARED) void sharedWaits().then(setShared);
  }, []);

  async function send(event: Event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const person = await logIn({ login, password });
      // The conversa, wherever one was logged out; at the message, if a notification led here; at a file to download; or
      // with what was shared.
      const { hash } = location;
      if (hash && hash !== SHARED && messageAt(hash) === null && toDownload(hash) === null) location.hash = "";
      onDone(person);
    } catch (problem) {
      setError(words(problem));
      setBusy(false);
      passwordField.current?.focus();
    }
  }

  return (
    <main class="login">
      <div class="top">
        <Logo />
        <ThemeSwitch />
      </div>
      <h1>Entrar no nheww</h1>
      {shared && <p class="shared">Entre para enviar o que você compartilhou.</p>}
      {/* "post", so that a password can never end up in an address */}
      <form method="post" onSubmit={send}>
        <Field
          label="Login"
          input={loginField}
          value={login}
          onValue={setLogin}
          autocomplete="username"
          autocapitalize="none"
          spellcheck={false}
        />
        <Field
          label="Senha"
          input={passwordField}
          type="password"
          value={password}
          onValue={setPassword}
          autocomplete="current-password"
          error={error}
        />
        <button type="submit" class="main" aria-disabled={busy}>
          {busy ? "Entrando…" : "Entrar"}
        </button>
        <DevLogins />
      </form>
    </main>
  );
}
