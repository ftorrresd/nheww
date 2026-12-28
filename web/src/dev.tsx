import type { ComponentChildren } from "preact";
import type { DevMode } from "./api-types";

// The program writes this into the page in dev mode, and never outside it.
const told = document.querySelector<HTMLMetaElement>('meta[name="nheww-dev"]');
export const dev = told ? (JSON.parse(told.content) as DevMode) : undefined;

/** In dev mode, a line above every page that says so. Otherwise the page and nothing else. */
export function Dev({ children }: { children: ComponentChildren }) {
  if (!dev) return <>{children}</>;
  return (
    <div class="dev-mode">
      <aside aria-label="Modo de desenvolvimento">
        Modo de desenvolvimento
        {!dev.assistant && ". O nheww está indisponível: falta a chave do modelo."}
      </aside>
      <div>{children}</div>
    </div>
  );
}

/** Who can log in, for the login page: only in dev mode does everybody know. */
export function DevLogins() {
  if (!dev) return null;
  return (
    <p class="note">
      Entre como {dev.logins.join(" ou ")}, com a senha <strong>{dev.password}</strong>.
    </p>
  );
}
