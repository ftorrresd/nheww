import type { RefObject } from "preact";
import { useId } from "preact/hooks";

interface Props {
  label: string;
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
}

/** A labelled text field, with what is wrong with it said under it. */
export function Field({ label, value, onValue, input, hint, error, type, maxLength = 200, ...more }: Props) {
  const id = useId();
  return (
    <div class="field">
      <label for={id}>{label}</label>
      <input
        {...more}
        type={type as "text"} // Preact's types want one input per type
        id={id}
        ref={input}
        value={value}
        required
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
