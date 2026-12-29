import { useEffect, useState } from "preact/hooks";
import { choose, chosen as choiceHere, type Theme, THEMES, theme as inUse, watchTheme } from "./theme";

const NAMES: Record<Theme, string> = { light: "Claro", dim: "Meia-luz", dark: "Escuro" };

function useTheme() {
  const [, render] = useState(0);
  useEffect(() => watchTheme(() => render((n) => n + 1)), []);
  return { theme: inUse(), chosen: choiceHere() };
}

const DRAWN = {
  light: (
    <path d="M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1" />
  ),
  dim: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path fill="currentColor" d="M12 3a9 9 0 0 0 0 18Z" />
    </>
  ),
  dark: <path d="M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z" />,
};

/** In the header or, on a narrow screen, in the menu. Until the person chooses, the one that is marked is the
 * device's. */
export function ThemeSwitch() {
  const { theme } = useTheme();
  return (
    <div class="choice modes" role="group" aria-label="Aparência">
      {THEMES.map((one) => (
        <button
          key={one}
          type="button"
          aria-label={NAMES[one]}
          title={NAMES[one]}
          aria-pressed={theme === one}
          onClick={() => choose(one)}
        >
          <svg aria-hidden="true" viewBox="0 0 24 24">
            {DRAWN[one]}
          </svg>
        </button>
      ))}
    </div>
  );
}

const CHOICES: [Theme | null, string][] = [
  [null, "Igual ao aparelho"],
  ...THEMES.map((one): [Theme, string] => [one, NAMES[one]]),
];

/** In the account: which one is in use and why, and the way back to following the device. */
export function ThemeSection() {
  const { theme, chosen } = useTheme();
  return (
    <section>
      <h2 id="look">Aparência</h2>
      <p class="note" id="looks" aria-live="polite">
        Em uso: {NAMES[theme].toLowerCase()}, {chosen ? "só neste aparelho" : "como está no aparelho"}.
      </p>
      <div class="chips" role="group" aria-labelledby="look">
        {CHOICES.map(([one, name]) => (
          <button key={name} type="button" aria-pressed={chosen === one} onClick={() => choose(one)}>
            {name}
          </button>
        ))}
      </div>
    </section>
  );
}
