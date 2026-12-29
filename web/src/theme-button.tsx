import { useEffect, useState } from "preact/hooks";
import { Icon } from "./icons";
import { choose, chosen as choiceHere, type Theme, THEMES, theme as inUse, watchTheme } from "./theme";

const NAMES: Record<Theme, string> = { light: "Claro", dark: "Escuro" };
const DRAWN = { light: "sun", dark: "moon" } as const;

function useTheme() {
  const [, render] = useState(0);
  useEffect(() => watchTheme(() => render((n) => n + 1)), []);
  return { theme: inUse(), chosen: choiceHere() };
}

/** In the rail and in the menu. Until the person chooses, the one that is marked is the device's. */
export function ThemeSwitch() {
  const { theme } = useTheme();
  return (
    <div class="choice modes" role="group" aria-label="Aparência">
      {THEMES.map((one) => (
        <button key={one} type="button" aria-pressed={theme === one} onClick={() => choose(one)}>
          <Icon of={DRAWN[one]} size={16} />
          {NAMES[one]}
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
