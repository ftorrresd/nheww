import type { Pending } from "./api-types";
import { type Drawing, drawingOf, Icon } from "./icons";

interface Props {
  of: Pending["kind"] | "saving"; // null: nobody said yet
  category?: string | null;
  /** Why it is in no figure, or not yet: it waits for a detail, for its day, or for the month of the parcela, or it
   * was excluded. Only what is registered has a tint. */
  state?: "asks" | "expected" | "ahead" | "out" | false;
  is: string; // the same in words, for who does not see it
}

const STATES = { expected: "clock", ahead: "calendar" } as const;

function drawn(of: Props["of"], category: Props["category"]): Drawing {
  if (of === "saving") return ["metas", "leaf"];
  if (of === "transfer") return ["entries", "slate"];
  return !category && of === "income" ? ["wallet", "leaf"] : drawingOf(category);
}

/** The drawing at the beginning of every line about money. */
export function Kind({ of, category, state, is }: Props) {
  const [icon, tint] = drawn(of, category);
  return (
    <span class={`kind${state ? " hollow" : ""}`} data-tint={state ? undefined : tint} role="img" aria-label={is}>
      <Icon of={state && state in STATES ? STATES[state as keyof typeof STATES] : icon} />
    </span>
  );
}
