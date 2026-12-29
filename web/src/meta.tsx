import { inOnePiece } from "./links";

interface WhatProps {
  name: string;
  day?: string | null; // if that has to be said (otherDay)
  rest: (string | false | null)[];
}

/** What a row about money says between its drawing and its amount: the name, and under it the rest. */
export function What({ name, day, rest }: WhatProps) {
  const said = inOnePiece(rest.filter(Boolean).join("\u00a0· "));
  const under = [day, said].filter(Boolean).join(" · ");
  return (
    <span class="what" style={{ "--room": roomFor(name, under) }}>
      <b>{name}</b>{" "}
      <span class="meta">
        {day && <span class="when">{day}</span>}
        {day && said && "\u00a0· "}
        {said}
      </span>
    </span>
  );
}

// What a letter takes, in rem, on average and in one long word.
const NAME = [0.48, 0.55] as const;
const REST = [0.4, 0.45] as const;

const UNEVEN = 1.3; // two lines are never of one length

const longest = (text: string) => Math.max(...text.split(/\s/).map(({ length }) => length));
const inLines = (text: string, letter: number, lines: number) => ((text.length * letter) / lines) * (lines > 1 ? UNEVEN : 1);

/** How wide the words of a row want to be. With less than that beside it the amount goes to a line of its own, instead of
 * the words to many narrow ones: they may take three, two of them for the name or two for the rest. CSS cannot tell how
 * many lines there will be, so it is reckoned from the letters. */
export function roomFor(name: string, rest = ""): string {
  const wide = (lines: number) => Math.max(inLines(name, NAME[0], lines), inLines(rest, REST[0], 3 - lines));
  const enough = rest ? Math.min(wide(1), wide(2)) : inLines(name, NAME[0], 2);
  return `${Math.max(enough, longest(name) * NAME[1], longest(rest) * REST[1]).toFixed(1)}rem`;
}
