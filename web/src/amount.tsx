/** Before a figure of money, on the same line. */
export const REAIS = "R$\u00a0";

interface AmountProps {
  of: string;
  way?: "in" | "out" | null; // null: it went neither in nor out of the casa
  says?: string | false; // the sign in words, for who does not see it
  about?: boolean; // nobody knows it for sure yet
}

/** The amount at the end of a line. What comes in has a "+" and a colour, what goes out a "−", and neither is what
 * a screen reader says. */
export const Amount = ({ of, way, says, about }: AmountProps) => (
  <span class={`amount${way === "in" ? " comes" : ""}`}>
    {about && <span class="roughly">cerca de </span>}
    {says && <span class="hidden">{says}, </span>}
    {way === "in" && <span aria-hidden="true">+</span>}
    {way === "out" && <span class="minus" aria-hidden="true" />}
    {REAIS}
    {of}
  </span>
);

export const wayOf = (kind: string | null) =>
  kind === "income" || kind === "refund" ? "in" : kind === "transfer" ? null : "out";
