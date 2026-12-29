// Audio in the conversa: the microphone button, the bar while it records, and a message that was
// spoken. What records is recorder.ts.
import { useEffect, useRef, useState } from "preact/hooks";
import type { Audio } from "./api-types";
import type { Chat } from "./chat";
import type { Recorder } from "./recorder";

const CANCELS = 90; // pixels to the side
const LOCKS = 70; // pixels up
const TAP = 300; // ms; a finger that rests longer is holding
const SAME_TOUCH = 400; // ms in which the click of a finger that was lifted comes, if it does

/** Seconds as "1:07". */
export const length = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

export function useRecorder({ recorder }: Chat): Recorder {
  const [, render] = useState(0);
  useEffect(() => {
    const off = recorder.watch(() => render((n) => n + 1));
    return () => {
      off();
      recorder.interrupt(); // another page: it waits here, and does not go on unseen
    };
  }, [recorder]);
  return recorder;
}

/** Holding it records, and letting go sends; to the side cancels, and up goes on without holding.
 * A tap, a key or a screen reader starts without holding too, and then the same button sends. It
 * stays the same element all the while: the finger that made it another button is still on it. */
export function Talk({ recorder, onSent }: { recorder: Recorder; onSent: () => void }) {
  const press = useRef<{ id: number; x: number; y: number; at: number } | null>(null);
  const began = useRef(false); // the last finger on the button began to record
  const liftedAt = useRef(-Infinity);
  const button = useRef<HTMLButtonElement>(null);
  const [slid, setSlid] = useState(0);
  const { phase, held } = recorder;
  const active = phase !== "idle";
  const sends = active && !held;

  useEffect(() => {
    if (!active) return;
    const escape = (event: KeyboardEvent) => event.key === "Escape" && recorder.cancel();
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("keydown", escape);
      press.current = null;
      setSlid(0);
      // Whatever had the focus may have gone with the recording.
      requestAnimationFrame(() => {
        if (document.activeElement === document.body) button.current?.focus({ preventScroll: true });
      });
    };
  }, [active, recorder]);

  function down(event: PointerEvent) {
    began.current = false;
    if (active || event.button || !event.isPrimary) return;
    began.current = true;
    button.current!.setPointerCapture(event.pointerId);
    press.current = { id: event.pointerId, x: event.clientX, y: event.clientY, at: event.timeStamp };
    void recorder.begin(true);
  }

  function move(event: PointerEvent) {
    const from = press.current;
    if (!from || event.pointerId !== from.id) return;
    const x = event.clientX - from.x;
    if (x < -CANCELS) {
      press.current = null;
      recorder.cancel();
    } else if (event.clientY - from.y < -LOCKS) {
      press.current = null;
      setSlid(0);
      recorder.lock();
    } else setSlid(Math.min(0, x));
  }

  function up(event: PointerEvent) {
    liftedAt.current = event.timeStamp;
    const from = press.current;
    press.current = null;
    if (!from || event.pointerId !== from.id) return;
    setSlid(0);
    if (event.timeStamp - from.at < TAP) recorder.lock();
    else if (recorder.letGo()) onSent();
  }

  /** The system took the finger: a call, or its own question. Nothing is sent, nor lost. */
  function taken() {
    if (!press.current) return;
    press.current = null;
    setSlid(0);
    if (recorder.phase === "asking") recorder.letGo();
    else recorder.lock();
  }

  function click(event: MouseEvent) {
    // Letting go is not pressing what the button has become.
    const lifted = began.current && event.timeStamp - liftedAt.current < SAME_TOUCH;
    began.current = false;
    if (lifted) return;
    if (!active) void recorder.begin(false);
    else if (recorder.send()) onSent();
  }

  return (
    <div class="talk">
      {active && held && (
        <span class="lock" aria-hidden="true">
          <svg viewBox="0 0 20 20" width="20" height="20">
            <rect x="4" y="9" width="12" height="8" rx="2" />
            <path d="M7 9V6a3 3 0 0 1 6 0v3" />
          </svg>
          <svg viewBox="0 0 20 20" width="14" height="14">
            <path d="M4 13l6-6 6 6" />
          </svg>
        </span>
      )}
      <button
        ref={button}
        type="button"
        class={`round${held ? " held" : sends ? " sends" : ""}`}
        style={{ "--slid": slid }}
        aria-label={sends ? "Enviar áudio" : "Gravar um áudio"}
        aria-disabled={sends && phase === "asking"}
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={taken}
        onMouseDown={(event) => event.preventDefault()}
        onContextMenu={(event) => event.preventDefault()}
        // A key that is held repeats, and would send at once what it has just begun.
        onKeyDown={(event) => event.repeat && event.preventDefault()}
        onClick={click}
      >
        {sends ? (
          <Up />
        ) : (
          <Microphone size={20} />
        )}
      </button>
    </div>
  );
}

/** Sends. */
export const Up = () => (
  <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
    <path d="M12 20V4M5 11l7-7 7 7" />
  </svg>
);

/** In the place of the text while it records. */
export function RecordingBar({ recorder }: { recorder: Recorder }) {
  const { phase, held, seconds, left } = recorder;
  return (
    <div class="recording" role="group" aria-label="Gravação">
      <span class="clock">
        <span class={phase === "recording" ? "dot on" : "dot"} aria-hidden="true" />
        {phase === "asking" ? (
          "Ligando o microfone…"
        ) : (
          <span role="timer" aria-label="Tempo gravado">
            {length(seconds)}
          </span>
        )}
      </span>
      {left !== null && <b>{`${left === 1 ? "Falta" : "Faltam"} ${left} s`}</b>}
      {held
        ? left === null && phase !== "asking" && <span class="slide">‹ Deslize para cancelar</span>
        : (
          <button type="button" class="danger" onClick={() => recorder.cancel()}>
            {phase === "stopped" ? "Descartar" : "Cancelar"}
          </button>
        )}
    </div>
  );
}

/** For a screen reader: what it does not hear of from the buttons. */
export function RecordingSaid({ recorder }: { recorder: Recorder }) {
  return (
    <p class="hidden recording-said" aria-live="polite">
      {recorder.left !== null ? "Faltam 15 segundos." : recorder.phase === "recording" ? "Gravando." : ""}
    </p>
  );
}

function Microphone({ size, label }: { size: number; label?: string }) {
  const name = label ? ({ role: "img", "aria-label": label } as const) : { "aria-hidden": true };
  return (
    <svg {...name} viewBox="0 0 24 24" width={size} height={size}>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
    </svg>
  );
}

/** Of a message that was not sent yet the program knows nothing. */
export type Spoken = Omit<Audio, "state"> & { state: Audio["state"] | "unsent" };

const STATES: Record<Spoken["state"], string> = {
  unsent: "",
  waiting: "Transcrevendo…",
  later: "Ainda não deu para transcrever. Vou tentar de novo.",
  heard: "",
  nothing: "Não deu para entender este áudio.",
  failed: "Não deu para transcrever este áudio.",
};

/** "Áudio, 0:12. Transcrevendo…", for as long as it has no words. */
export const saysAudio = ({ seconds, state }: Spoken) =>
  [`Áudio, ${length(seconds)}`, STATES[state]].filter(Boolean).join(". ");

/** What stands before the words of a message that was spoken, or in their place. */
export function SpokenMark({ audio }: { audio: Spoken }) {
  if (audio.state === "heard") {
    return (
      <span class="spoken">
        <Microphone size={16} label="Áudio transcrito" />
      </span>
    );
  }
  return (
    <span class="spoken">
      <Microphone size={16} />
      {`Áudio, ${length(audio.seconds)}`}
      {STATES[audio.state] && <span class="state">{STATES[audio.state]}</span>}
    </span>
  );
}
