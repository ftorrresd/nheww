/** What became of a message of one's own. Each state has a drawing of its own as well as its colour
 * and its words: a clock, one tick, two, two in bold. */
export type Tick = "waiting" | "sent" | "delivered" | "read";

const WORDS: Record<Tick, string> = {
  waiting: "Esperando para enviar",
  sent: "Enviada",
  delivered: "Entregue",
  read: "Lida",
};

export function Ticks({ tick }: { tick: Tick }) {
  if (tick === "waiting") {
    return (
      <svg role="img" aria-label={WORDS.waiting} viewBox="0 0 14 14">
        <path d="M7 1.2a5.8 5.8 0 1 0 0 11.6A5.8 5.8 0 0 0 7 1.2zM7 4v3.2l2 1.2" />
      </svg>
    );
  }
  return (
    <svg role="img" aria-label={WORDS[tick]} class={`ticks ${tick}`} viewBox="0 0 18 12">
      <path d="M1.5 6.5L5 10l6.5-8" />
      {tick !== "sent" && <path d="M8.5 9l1 1L16 2" />}
    </svg>
  );
}
