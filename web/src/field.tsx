import type { RefObject } from "preact";
import { useEffect, useId, useRef, useState } from "preact/hooks";

interface Props {
  label: string;
  name?: string; // for the form to find the field
  value: string;
  onValue: (value: string) => void;
  input: RefObject<HTMLInputElement | null>;
  hint?: string;
  error?: string;
  type?: "text" | "password";
  autocomplete: string;
  autocapitalize?: "none";
  spellcheck?: boolean;
  maxLength?: number;
  inputMode?: "decimal";
  placeholder?: string;
  look?: string; // more classes of the whole of it
  optional?: boolean;
  list?: string; // the id of what it offers
}

/** Over a form that somebody else was faster to save. `what`: "este cartão". */
export const changedMeanwhile = (who: string | null | undefined, what: string) =>
  `${who ?? "Alguém"} mudou ${what} enquanto você editava. O que você escreveu continua aqui, e o resto já está atualizado.`;

/** Asked to save it before choosing between both. */
export const CHOOSE_FIRST = "Escolha primeiro entre o seu e o que a outra pessoa mudou.";

/** How long an amount is, for its field to have it whole (styles/base.css): with room for a few more. */
export const lettersOf = (amount: string) => Math.max(amount.length + 1, 7);

/** A labelled text field, with what is wrong with it said under it. */
export function Field({ label, value, onValue, input, hint, error, type, look = "", maxLength = 200, optional, ...more }: Props) {
  const id = useId();
  return (
    <div class={`field ${look}`} style={look && { "--letters": lettersOf(value) }}>
      <label for={id}>{label}</label>
      <input
        {...more}
        type={type as "text"} // Preact's types want one input per type
        id={id}
        ref={input}
        value={value}
        required={!optional}
        maxLength={maxLength}
        aria-invalid={error ? true : undefined}
        aria-describedby={error || hint ? `${id}-note` : undefined}
        onInput={(event) => onValue(event.currentTarget.value)}
      />
      {error ? (
        <p id={`${id}-note`} class="error" role="alert">
          {error}
        </p>
      ) : (
        hint && (
          <p id={`${id}-note`} class="note">
            {hint}
          </p>
        )
      )}
    </div>
  );
}

type Option = readonly [value: string, name: string];

interface ChipsProps {
  name?: string; // for the form to find the field
  value: string;
  options: readonly Option[];
  few?: string[]; // the ones with a button of their own, when there are too many for that
  others?: string; // what the list of the rest is called
  other?: string; // the button that opens it
  none?: string; // what is left when the chosen one is pressed again
  onChoose: (value: string) => void;
}

/** A choice among a few, each a button. The rest, if there are more, is in a list behind the last one. */
export function Chips({ name, value, options, few, others, other, none, onChoose }: ChipsProps) {
  const shown = few ? options.filter(([one]) => few.includes(one)) : options;
  const rest = options.filter((one) => !shown.includes(one));
  const inRest = rest.some(([one]) => one === value) && value !== none;
  const [open, setOpen] = useState(false);
  const list = useRef<HTMLSelectElement>(null);
  useEffect(() => {
    if (open) list.current?.focus();
  }, [open]);
  return (
    <>
      <div class="chips">
        {shown.map(([one, said]) => (
          <button
            key={one}
            type="button"
            name={name}
            aria-pressed={value === one}
            onClick={() => {
              setOpen(false);
              onChoose(value === one && none !== undefined ? none : one);
            }}
          >
            {said}
          </button>
        ))}
        {rest.length > 0 && (
          <button type="button" aria-pressed={inRest} aria-expanded={open || inRest} onClick={() => setOpen(!open)}>
            {other}
          </button>
        )}
      </div>
      {rest.length > 0 && (open || inRest) && (
        <select
          ref={list}
          aria-label={others}
          value={rest.some(([one]) => one === value) ? value : ""}
          onChange={(event) => onChoose(event.currentTarget.value)}
        >
          {!rest.some(([one]) => one === "") && <option value="" hidden />}
          {rest.map(([one, said]) => (
            <option key={one} value={one}>
              {said}
            </option>
          ))}
        </select>
      )}
    </>
  );
}
