import { inOnePiece } from "./links";

/** What a line says after the name: its `day`, if that has to be said (otherDay), and the rest. */
export function Meta({ day, rest }: { day?: string | null; rest: (string | false | null)[] }) {
  const said = inOnePiece(rest.filter(Boolean).join(", "));
  return (
    <span class="meta">
      {day && <span class="when">{day}</span>}
      {day && said && ", "}
      {said}
    </span>
  );
}
