// Choosing the categorias of a lançamento or of a fixo: as many as people want, each a button that is pressed or
// not. The most used and the ones it has are in sight, and the others behind one more button. The first that was
// chosen gives its line the drawing.
import { useLayoutEffect, useRef, useState } from "preact/hooks";

const FEW = 3; // of the most used are in sight

/** Under the choice. */
export const MORE_THAN_ONE = "Pode escolher mais de uma. O valor inteiro conta em cada uma.";

interface Props {
  name: string; // for the form to find the field
  value: string[]; // in the order they were chosen
  usual: string[]; // the ones on the list, the most used first
  had?: string[]; // when the form opened
  canMake?: boolean; // a new one, here
  onChoose: (value: string[]) => void;
  more?: { "aria-invalid"?: boolean; "aria-describedby"?: string };
}

export function Filing({ name, value, usual, had = [], canMake = false, onChoose, more }: Props) {
  const [open, setOpen] = useState(false);
  const [making, setMaking] = useState<string>(); // the name of a new one, while it is written: the last of `value`
  // When what somebody else chose took the place of it all, it is not being written any more.
  const writing = making !== undefined && (!making.trim() || value.at(-1) === making);
  const field = useRef<HTMLInputElement>(null);
  useLayoutEffect(() => {
    if (making === "") field.current?.focus();
  }, [making === "" && writing]);
  const chosen = writing && making.trim() ? value.slice(0, -1) : value;
  const first = [...new Set([...had, ...usual.slice(0, FEW)])];
  const others = usual.filter((one) => !first.includes(one));
  const made = chosen.filter((one) => !first.includes(one) && !others.includes(one));
  // While the others are open each stays where it is, also when it is pressed.
  const inSight = [...first, ...made, ...(open ? [] : others.filter((one) => chosen.includes(one)))];

  const choose = (ones: string[], written = writing ? making : "") => onChoose([...ones, ...(written.trim() ? [written] : [])]);
  const chip = (one: string) => {
    const has = chosen.includes(one);
    return (
      <button
        key={one}
        type="button"
        name={name}
        aria-pressed={has}
        onClick={() => choose(has ? chosen.filter((it) => it !== one) : [...chosen, one])}
      >
        {one}
      </button>
    );
  };
  return (
    <>
      <div class="chips">
        {inSight.map(chip)}
        {(others.length > 0 || canMake) && (
          <button type="button" class="others" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Menos categorias" : "Outras categorias"}
          </button>
        )}
        {open && others.map(chip)}
        {open && canMake && (
          <button type="button" class="others" aria-expanded={writing} onClick={() => setMaking("")}>
            Nova categoria…
          </button>
        )}
      </div>
      {writing && (
        <input
          {...more}
          ref={field}
          value={making}
          aria-label="Nome da nova categoria"
          placeholder="Nome da nova categoria"
          maxLength={60}
          autocomplete="off"
          onInput={(event) => {
            const written = event.currentTarget.value;
            setMaking(written);
            choose(chosen, written);
          }}
        />
      )}
    </>
  );
}
