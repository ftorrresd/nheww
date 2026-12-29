// Notifications on this device: turning them on and off, and telling the program when the conversa is
// on the screen, so that it sends none then. Showing them is worker/sw.ts; what is sent, and to whom,
// is src/nheww/notifications.py.
//
// They are on when the browser has a subscription. The program is given it again at every opening,
// because a browser may change it by itself.
import { useEffect, useRef, useState } from "preact/hooks";
import { onScreen, pushKey, Refused, takePushes, turnPushesOff, words } from "./api";
import type { Chat } from "./chat";
import { dev } from "./dev";
import { isAndroid, isApple, isInstalled, isSafari } from "./install";
import type { Kept } from "./kept";

type State =
  | "asking" // the browser was not asked yet
  | "off"
  | "on"
  | "blocked" // the person, or the system, told the browser to refuse them
  | "not installed" // an iPhone has them only in the installed app
  | "never"; // this browser cannot

const STILL_HERE = 20_000; // LEASE in showing.py is twice as long
const PATIENCE = 10_000;
const NO_WORKER = "O app ainda está se preparando neste aparelho. Tente de novo daqui a pouco.";
const NO_SERVICE = "Este navegador não conseguiu ativar as notificações. Tente de novo mais tarde.";

const able = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

let state: State = isApple && !isInstalled ? "not installed" : able ? "asking" : "never";
const watchers = new Set<() => void>();

function become(next: State) {
  state = next;
  for (const watcher of watchers) watcher();
}

function useNotifications(): State {
  const [, render] = useState(0);
  useEffect(() => {
    const look = () => render((n) => n + 1);
    watchers.add(look);
    return () => void watchers.delete(look);
  }, []);
  return state;
}

/** The service worker, once it is there. In dev mode it is asked for only here, and takes nothing
 * but notifications: a reload still shows what was just built. */
async function worker(): Promise<ServiceWorkerRegistration> {
  if (dev) await navigator.serviceWorker.register("/sw.js?dev");
  const late = new Promise<never>((_, refuse) => {
    setTimeout(() => refuse(new Refused(NO_WORKER, 0)), PATIENCE);
  });
  return Promise.race([navigator.serviceWorker.ready, late]);
}

const bytes = (text: string) =>
  Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (one) => one.charCodeAt(0));

async function subscribe(): Promise<void> {
  const { pushManager } = await worker();
  const key = bytes((await pushKey()).key);
  let found = await pushManager.getSubscription();
  const its = found?.options.applicationServerKey;
  if (its && new Uint8Array(its).some((byte, n) => byte !== key[n])) {
    await found!.unsubscribe(); // it was made for a nheww with another database
    found = null;
  }
  try {
    found ??= await pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
  } catch {
    throw new Refused(NO_SERVICE, 0);
  }
  const { endpoint, keys } = found.toJSON();
  await takePushes({ address: endpoint!, p256dh: keys!.p256dh!, auth: keys!.auth! });
}

/** From every opening on: as they were left on this device, and as the person changes them in the
 * settings, with the app open behind. Nobody is asked anything. */
export function followNotifications(kept: Kept) {
  void resume(kept);
  if (!able) return;
  const look = () => {
    if (document.hidden) return;
    const now = Notification.permission;
    if (now === "denied") return state === "on" || state === "off" ? become("blocked") : undefined;
    if (state !== "blocked") return;
    if (now === "granted") kept.notify = true; // nobody goes there to allow what they do not want
    void resume(kept);
  };
  document.addEventListener("visibilitychange", look);
  return () => document.removeEventListener("visibilitychange", look);
}

async function resume(kept: Kept) {
  if (!able || state === "not installed") return;
  if (Notification.permission === "denied") return become("blocked");
  const granted = Notification.permission === "granted";
  if (!granted || !kept.notify) return become("off");
  become("on");
  await subscribe().catch(() => {}); // no connection: the next opening tries again
}

/** To be called straight from a tap: browsers let a page ask only then. */
async function turnOn(kept: Kept) {
  const answer = await Notification.requestPermission();
  if (answer !== "granted") return become(answer === "denied" ? "blocked" : "off");
  await subscribe();
  kept.notify = true;
  become("on");
}

async function turnOff(kept: Kept) {
  await turnPushesOff(); // first: without a connection they stay on, and the person is told so
  kept.notify = false;
  become("off");
  await dropSubscription();
}

const registered = () => navigator.serviceWorker?.getRegistration().catch(() => undefined);

async function dropSubscription() {
  const found = await (await registered())?.pushManager?.getSubscription();
  await found?.unsubscribe().catch(() => {});
}

/** The person logged out here: what was told to them goes, and nothing more comes. */
export async function forgetNotifications() {
  if (!able) return;
  if (state === "on") become("off");
  await clear();
  await dropSubscription();
}

/** Take the notifications off the device's screen. */
async function clear() {
  const shown = await (await registered())?.getNotifications?.();
  for (const one of shown ?? []) one.close();
}

/** Tell the program while the conversa is on the screen, which is also when what was notified has
 * been seen. `covered`: another page lies over it. */
export function useOnScreen(covered: boolean) {
  useEffect(() => {
    if (covered) return;
    // Each time it comes to the screen, so that a word of an earlier one that arrives late is of
    // another page.
    const page = crypto.getRandomValues(new Uint32Array(3)).join("-");
    let told = false;
    let again: ReturnType<typeof setInterval> | undefined;
    const tell = (showing: boolean) => {
      told = showing;
      void onScreen({ page, showing }).catch(() => {});
    };
    const look = () => {
      clearInterval(again);
      if (state === "on" && !document.hidden) {
        tell(true);
        again = setInterval(() => tell(true), STILL_HERE);
        void clear();
      } else if (told) tell(false);
    };
    const leave = () => {
      clearInterval(again);
      if (told) tell(false);
    };
    look();
    watchers.add(look);
    document.addEventListener("visibilitychange", look);
    addEventListener("pagehide", leave);
    return () => {
      watchers.delete(look);
      document.removeEventListener("visibilitychange", look);
      removeEventListener("pagehide", leave);
      leave();
    };
  }, [covered]);
}

/** A tap on a notification, while the app is open: the service worker says where to go. */
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.addEventListener("message", ({ data }) => {
    if (typeof data?.open === "string") location.hash = data.open;
  });
}

// --- what the person sees ---------------------------------------------------------------------------

/** What turning them on or off says when it does not work, and whether it is being done. */
function useSwitch(kept: Kept) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const press = (what: (kept: Kept) => Promise<void>) => async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await what(kept);
    } catch (problem) {
      setError(words(problem));
    } finally {
      setBusy(false);
    }
  };
  return { error, busy, on: press(turnOn), off: press(turnOff) };
}

/** Above the messages, on any device that can have them, until the person answers. */
export function NotifyHint({ chat }: { chat: Chat }) {
  const { kept } = chat;
  const now = useNotifications();
  const { error, busy, on } = useSwitch(kept);
  const [answered, setAnswered] = useState(kept.notify !== null);
  if (now !== "off" || answered) return null;
  return (
    <section class="install" aria-labelledby="notify">
      <h2 id="notify">Ative as notificações</h2>
      <p>Este aparelho avisa quando alguém escrever ou mexer em um lançamento.</p>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <div class="buttons">
        <button type="button" class="main" aria-disabled={busy} onClick={on}>
          {busy ? "Ativando…" : "Ativar"}
        </button>
        <button
          type="button"
          onClick={() => {
            kept.notify = false;
            setAnswered(true);
          }}
        >
          Agora não
        </button>
      </div>
    </section>
  );
}

/** Android's list of apps, two taps away from what nheww may notify: the nearest that a page may open.
 * Before Android 14 it may not open that either, and nothing happens. The screen of a single app is
 * open to no page, an iPhone opens none, and a browser keeps its own settings to itself. */
const SETTINGS = "intent:#Intent;action=android.settings.MANAGE_ALL_APPLICATIONS_SETTINGS;end";

/** How to allow what was blocked. Only the person can, in the settings. */
function Allow({ kept }: { kept: Kept }) {
  const back = <li>Volte para cá. Se elas não se ativarem, feche o nheww e abra de novo.</li>;
  if (isAndroid && isInstalled) {
    return (
      <>
        <ol class="steps">
          <li>
            Toque em <strong>Ativar nos ajustes</strong> e, na lista de apps, em <strong>nheww</strong>.
          </li>
          <li>
            Abra <strong>Notificações</strong> e permita.
          </li>
          {back}
        </ol>
        {/* The app may be closed meanwhile: at the next opening they are on. */}
        <a class="main" href={SETTINGS} onClick={() => (kept.notify = true)}>
          Ativar nos ajustes
        </a>
        <p class="note">
          Se a lista não abrir, segure o ícone do nheww na tela inicial e toque em <strong>ⓘ</strong> ou em{" "}
          <strong>Informações do app</strong>.
        </p>
      </>
    );
  }
  if (isApple) {
    return (
      <ol class="steps">
        <li>
          Abra os <strong>Ajustes</strong> do aparelho, <strong>Notificações</strong> e <strong>nheww</strong>.
        </li>
        <li>
          Ligue <strong>Permitir Notificações</strong>.
        </li>
        {back}
      </ol>
    );
  }
  return (
    <ol class="steps">
      <li>
        {isInstalled
          ? "No menu do nheww, no alto da janela, abra as informações do app."
          : "Abra o ícone à esquerda do endereço, no alto do navegador."}
      </li>
      <li>
        Em <strong>Permissões</strong> ou nas configurações do site, permita as <strong>Notificações</strong>.
      </li>
      {back}
    </ol>
  );
}

const ABOUT =
  "Mensagens dos outros, lançamentos que eles registram, editam ou excluem, e perguntas sem resposta." +
  (isApple ? " Do que você envia pelo atalho, também o que foi registrado." : "");

/** Before a person makes a code for their atalho, the first or another, which works without notifications too: whoever shares from
 * another app does not see the conversa, and only these tell them what came of the file. */
export function NotifyAtalho({ kept }: { kept: Kept }) {
  const now = useNotifications();
  const { error, busy, on } = useSwitch(kept);
  const [offered, setOffered] = useState(false); // here, and not on already
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (now === "off" || now === "blocked") setOffered(true);
    else if (now === "on" && offered) box.current?.focus(); // the button that had it is gone
  }, [now]);
  if (now === "not installed") {
    return (
      <p class="note">
        Para este aparelho avisar o que foi registrado de cada arquivo, é preciso instalar o nheww na Tela de Início.
      </p>
    );
  }
  if (now === "asking" || now === "never" || (now === "on" && !offered)) return null;
  return (
    <div class="notify" ref={box} tabIndex={-1}>
      {now === "on" && <p>Pronto. Este aparelho vai avisar o que foi registrado de cada arquivo.</p>}
      {now === "off" && (
        <>
          <p>Com as notificações, você fica sabendo na hora o que foi registrado e se falta responder alguma coisa.</p>
          <button type="button" class="quiet" aria-disabled={busy} onClick={on}>
            {busy ? "Ativando…" : "Ativar notificações"}
          </button>
        </>
      )}
      {now === "blocked" && (
        <>
          <p>
            As notificações estão bloqueadas neste aparelho. Sem elas, só abrindo o nheww você vê o que foi registrado.
            Para ativar:
          </p>
          <Allow kept={kept} />
        </>
      )}
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

/** In the account, always. */
export function NotifySection({ kept }: { kept: Kept }) {
  const now = useNotifications();
  const { error, busy, on, off } = useSwitch(kept);
  return (
    <section>
      <h2>Notificações</h2>
      <p class="note">{explain(now)}</p>
      {now === "blocked" && <Allow kept={kept} />}
      {(now === "on" || now === "off") && (
        <button type="button" class={now === "on" ? "quiet" : "main"} aria-disabled={busy} onClick={now === "on" ? off : on}>
          {now === "on" ? "Desativar neste aparelho" : busy ? "Ativando…" : "Ativar neste aparelho"}
        </button>
      )}
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

function explain(now: State): string {
  if (now === "on") return `Ativas neste aparelho. ${ABOUT}`;
  if (now === "not installed") {
    const how = isSafari ? "Veja abaixo como instalar." : "Abra este endereço no Safari para instalar.";
    return `No iPhone e no iPad, as notificações só chegam com o nheww na Tela de Início. ${how}`;
  }
  if (now === "blocked") return "Estão bloqueadas neste aparelho. Para ativar:";
  if (now === "never") return "Este navegador não recebe notificações.";
  return ABOUT;
}
