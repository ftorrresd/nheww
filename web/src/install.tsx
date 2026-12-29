// Installing the app. Android's browsers say when they can, and ask the person when told to. An
// iPhone has no such thing: there the app explains how, only where it works (Safari).
import type { ComponentChildren } from "preact";
import { useEffect, useState } from "preact/hooks";
import type { Kept } from "./kept";

/** What Chromium tells the page when the app can be installed. */
interface Offer extends Event {
  prompt(): Promise<unknown>;
}

let offer: Offer | null = null;
const watchers = new Set<() => void>();

function setOffer(next: Offer | null) {
  offer = next;
  for (const watcher of watchers) watcher();
}

// It may come before anything is on the screen.
addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault(); // the browser's own bar: ours says it
  setOffer(event as Offer);
});
addEventListener("appinstalled", () => setOffer(null));

export const isInstalled =
  matchMedia("(display-mode: standalone)").matches ||
  (navigator as { standalone?: boolean }).standalone === true;

const agent = navigator.userAgent;
// An iPad says that it is a Mac. The other browsers, and the apps that open pages inside
// themselves, either have no "Version/" or add a name of their own.
export const isApple =
  /iPhone|iPad|iPod/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1);
export const isSafari =
  /Version\/.* Safari\//.test(agent) &&
  !/CriOS|FxiOS|EdgiOS|OPiOS|OPT\/|GSA\/|DuckDuckGo|YaBrowser|Instagram|FBAN|FBAV/.test(agent);
export const isAndroid = /Android/.test(agent);
const isPhone = matchMedia("(pointer: coarse)").matches;

type Way = "ask" | "explain" | null;

/** How this browser installs the app; null when it cannot, or has. */
function useWay(): Way {
  const way = (): Way =>
    isInstalled ? null : offer ? "ask" : isApple && isSafari ? "explain" : null;
  const [found, setFound] = useState(way);
  useEffect(() => {
    const look = () => setFound(way());
    look();
    watchers.add(look);
    return () => void watchers.delete(look);
  }, []);
  return found;
}

function ask() {
  const asked = offer;
  setOffer(null); // it can be used once; the browser gives another later if it was refused
  void asked?.prompt().catch(() => {});
}

// The names are those of docs/INSTALAR.md, and of Apple's guide to the iPhone.
function Steps() {
  return (
    <ol class="steps">
      <li>
        Toque em
        <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18">
          <path d="M10 12.5V2.5M6.5 5.5L10 2l3.5 3.5M7 8.5H4.5v9h11v-9H13" />
        </svg>
        <strong>Compartilhar</strong>. Se o botão não estiver à vista, toque antes em{" "}
        <strong>•••</strong> ou, no iOS 27, em
        <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18">
          <path d="M2.5 5h15M2.5 10h15M2.5 15h10" />
        </svg>
        <strong>Menu da Página</strong>.
      </li>
      <li>
        Role a lista para baixo e escolha <strong>Adicionar à Tela de Início</strong>.
      </li>
      <li>
        Se aparecer <strong>Abrir como App da Web</strong>, deixe ligado. Toque em{" "}
        <strong>Adicionar</strong>.
      </li>
      <li>Abra o nheww pelo ícone novo e entre com seu login e senha.</li>
    </ol>
  );
}

/** On a phone, above the messages, until the person installs it or says "not now". `children` have
 * the place when it is not needed: one thing is asked at a time. */
export function InstallHint({ kept, children }: { kept: Kept; children?: ComponentChildren }) {
  const way = useWay();
  const [open, setOpen] = useState(false);
  const [refused, setRefused] = useState(kept.installRefused);
  if (!way || !isPhone || refused) return <>{children}</>;
  return (
    <section class="install" aria-labelledby="install">
      <h2 id="install">Instale o nheww</h2>
      <p>
        Ele abre como os outros apps, também sem internet.
        {way === "explain" && " No iPhone, as notificações só chegam com ele instalado."}
      </p>
      {open && <Steps />}
      <div class="buttons">
        {way === "ask" ? (
          <button type="button" class="main" onClick={ask}>
            Instalar
          </button>
        ) : (
          !open && (
            <button type="button" class="main" onClick={() => setOpen(true)}>
              Como instalar
            </button>
          )
        )}
        <button
          type="button"
          onClick={() => {
            kept.installRefused = true;
            setRefused(true);
          }}
        >
          Agora não
        </button>
      </div>
    </section>
  );
}

/** In the account, for as long as it is not installed. */
export function InstallSection() {
  const way = useWay();
  if (!way) return null;
  return (
    <section>
      <h2>Instalar o app</h2>
      <p class="note">Ele abre como os outros apps, também sem internet.</p>
      {way === "explain" ? (
        <Steps />
      ) : (
        <button type="button" class="main" onClick={ask}>
          Instalar
        </button>
      )}
    </section>
  );
}
