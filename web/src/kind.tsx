import type { Pending } from "./api-types";

// Down for what goes out, up for what comes in, to both sides for what only moves, and the quarter of a turn
// for what comes back. A square is money put aside, in a meta.
const DRAWN = {
  expense: "M1 3h14L8 14z",
  income: "M1 13h14L8 2z",
  transfer: "M7 2v12L1 8zM9 2v12l6-6z",
  refund: "M2 2h12v12A12 12 0 0 1 2 2z",
  saving: "M2.5 2.5h11v11h-11z",
  unknown: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2z",
};

interface Props {
  of: Pending["kind"] | "saving"; // null: nobody said yet
  hollow?: boolean; // it is not registered, or not yet
  is: string; // the same in words, for who does not see it
}

/** The shape at the beginning of every line about money. */
export const Kind = ({ of, hollow = false, is }: Props) => (
  <svg class={`kind${hollow ? " hollow" : ""}`} role="img" aria-label={is} viewBox="0 0 16 16">
    <path d={DRAWN[of ?? "unknown"]} />
  </svg>
);
