import { useEffect, useState } from "preact/hooks";
import { choose, chosen as choiceHere, type Theme, theme as inUse, watchTheme } from "./theme";

const NAMES = { light: "modo claro", dark: "modo escuro" };

function useTheme() {
  const [, render] = useState(0);
  useEffect(() => watchTheme(() => render((n) => n + 1)), []);
  return { theme: inUse(), chosen: choiceHere() };
}

/** In the top bar: a moon while it is light, a sun while it is dark. */
export function ThemeButton() {
  const { theme } = useTheme();
  const [said, setSaid] = useState("");
  const other = theme === "light" ? "dark" : "light";
  const name = `Mudar para o ${NAMES[other]}`;
  const press = () => {
    choose(other);
    setSaid(`M${NAMES[other].slice(1)} ativado.`);
  };
  return (
    <>
      <button type="button" class="in-bar" aria-label={name} title={name} onClick={press}>
        <svg aria-hidden="true" viewBox="0 0 24 24" width="22" height="22">
          {other === "dark" ? (
            <path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z" />
          ) : (
            <>
              <circle cx="12" cy="12" r="4.2" />
              <path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.5 1.5M17.2 17.2l1.5 1.5M18.7 5.3l-1.5 1.5M6.8 17.2l-1.5 1.5" />
            </>
          )}
        </svg>
      </button>
      <span class="hidden" aria-live="polite">
        {said}
      </span>
    </>
  );
}

const CHOICES: [Theme | null, string][] = [
  [null, "Igual ao aparelho"],
  ["light", "Claro"],
  ["dark", "Escuro"],
];

/** In the account: which one is in use and why, and the way back to following the device. */
export function ThemeSection() {
  const { theme, chosen } = useTheme();
  return (
    <section>
      <h2 id="look">Aparência</h2>
      <p class="note" id="looks" aria-live="polite">
        Em uso: {NAMES[theme]}, {chosen ? "só neste aparelho" : "como está no aparelho"}.
      </p>
      <div class="choice" role="group" aria-labelledby="look">
        {CHOICES.map(([one, name]) => (
          <button key={name} type="button" aria-pressed={chosen === one} onClick={() => choose(one)}>
            {name}
          </button>
        ))}
      </div>
    </section>
  );
}
