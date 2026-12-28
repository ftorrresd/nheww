// Recording an audio: the microphone, and what can happen to it on the way. The buttons are in
// audio.tsx. It belongs to the Chat, so that what was recorded outlives the page of the conversa.
//
// What browsers allow, as of December 2026:
// - An iPhone asks for the microphone again and again, in an installed app too, often while a finger
//   is on the button. So a finger that was lifted meanwhile records nothing.
// - It silences the microphone of an app that is not on the screen, or whose screen locks, and of any
//   app when a call arrives. Android and computers would go on. Here it always stops, and what was
//   recorded waits for the person to send it or not.
// - Sound starts only after the person touched the page, and a finger that is still down does not
//   count for Chrome. In an installed app it does not matter.
// - Firefox does not take a microphone at another rate than its own. So wav.ts changes the rate.
import { isApple } from "./install";
import type { Chosen } from "./kept";
import { inTheMiddle } from "./update";
import { LONGEST, Wav } from "./wav";

const SHORTEST = 0.5; // seconds; less is a finger that slipped
const SILENT = 0.001; // the loudest there was, of 1: a microphone that is off, or covered by the system
const WARNING = 15; // seconds left when it is said
const DEAD = 3000; // ms without anything from the microphone, not even silence
const OPENING = 1500; // ms for the browser to let sound start

const isAndroid = /Android/.test(navigator.userAgent);
const HOW_TO_ALLOW = isApple
  ? "O aparelho não deixou usar o microfone. Para permitir, feche o nheww, abra de novo, toque no microfone e escolha Permitir. Se ele não perguntar, abra Ajustes, Apps, Safari, Microfone."
  : isAndroid
    ? "O aparelho não deixou usar o microfone. Para permitir, abra as Configurações do Android, Apps, o seu navegador, Permissões, Microfone."
    : "O navegador não deixou usar o microfone. Para permitir, clique no ícone ao lado do endereço da página, libere o microfone e tente de novo.";
const TOUCH_AGAIN = "Pronto, o microfone está liberado. Segure o botão enquanto fala ou toque uma vez para gravar sem segurar.";
const TOO_SHORT = "Segure o botão enquanto fala ou toque uma vez para gravar sem segurar.";
const NOTHING_HEARD = "O microfone não captou nenhum som, então não enviei o áudio. Veja se ele está ligado e tente de novo.";
const STOPPED = "A gravação parou. Você pode enviar o que já gravou ou descartar.";
const FULL = "O áudio chegou a 2 minutos, que é o máximo. ";
const LET_GO = "Solte para enviar.";
const DECIDE = "Envie ou descarte.";

interface Owner {
  readonly connected: boolean;
  readonly mineDoing: { tells(what: "recording"): void; over(): void };
  sendAudio(audio: Chosen): void;
  keepAudio(audio: Chosen | null): void;
}

export class Recorder {
  /** "asking" for the microphone; "stopped": what was recorded waits to be sent or not. */
  phase: "idle" | "asking" | "recording" | "stopped" = "idle";
  /** A finger is on the button, and letting go sends. */
  held = false;
  /** Why it is not possible. */
  problem = "";
  /** Something else to know. */
  hint = "";

  private wav: Wav | null = null;
  private ready: Chosen | null = null; // recorded and stopped, perhaps on a page that is gone
  private release = () => {}; // the microphone
  private attempt = 0;
  private second = -1;
  private handsFree = false;
  private readonly watchers = new Set<() => void>();

  constructor(private readonly owner: Owner) {}

  watch(watcher: () => void): () => void {
    this.watchers.add(watcher);
    return () => this.watchers.delete(watcher);
  }

  private set(next: Partial<Pick<Recorder, "phase" | "held" | "problem" | "hint">>) {
    Object.assign(this, next);
    inTheMiddle("recording", this.phase !== "idle");
    for (const watcher of this.watchers) watcher();
  }

  /** Whole seconds, as they are shown: the ones that passed, and in the end what its message says. */
  get seconds(): number {
    const { seconds = 0 } = this.wav ?? this.ready ?? {};
    return this.phase === "stopped" ? Math.ceil(seconds) : Math.floor(seconds);
  }

  /** The seconds that are left, when they are few. */
  get left(): number | null {
    const left = Math.ceil(LONGEST - (this.wav?.seconds ?? 0));
    return this.phase === "recording" && left <= WARNING ? left : null;
  }

  async begin(held: boolean) {
    if (this.phase !== "idle") return;
    const attempt = ++this.attempt;
    const gone = () => attempt !== this.attempt;
    this.wav = null;
    this.second = -1;
    this.handsFree = !held;
    this.set({ phase: "asking", held, problem: "", hint: "" });
    const off = new AbortController();
    this.release = () => off.abort();
    try {
      const wav = await this.open(off.signal);
      if (gone()) return;
      // The finger was lifted while the browser asked: nothing was said yet.
      if (!this.held && !this.handsFree) return this.drop({ hint: TOUCH_AGAIN });
      this.wav = wav;
      this.set({ phase: "recording" });
    } catch (problem) {
      if (gone()) return;
      const { name } = problem as Error;
      this.drop(
        name === "Blocked"
          ? { hint: TOUCH_AGAIN }
          : {
              problem:
                name === "NotAllowedError"
                  ? HOW_TO_ALLOW
                  : name === "NotFoundError"
                    ? "Não encontrei um microfone neste aparelho."
                    : "Não consegui usar o microfone. Veja se outro aplicativo está usando e tente de novo.",
            },
      );
    }
  }

  /** Open the microphone. What it hears goes to the Wav once that is `this.wav`. */
  private async open(off: AbortSignal): Promise<Wav | null> {
    const context = new AudioContext();
    off.addEventListener("abort", () => void context.close());
    const file = document.querySelector<HTMLMetaElement>('meta[name="nheww-samples"]')!.content;
    const loaded = context.audioWorklet.addModule(file);
    loaded.catch(() => {}); // told below, when there is a microphone
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const close = () => stream.getTracks().forEach((track) => track.stop());
    if (off.aborted) close();
    else off.addEventListener("abort", close);
    await loaded;
    if (off.aborted) return null;
    const late = new Promise((resolve) => setTimeout(resolve, OPENING));
    if (context.state !== "running") await Promise.race([context.resume(), late]);
    if (off.aborted) return null;
    if (context.state !== "running") throw Object.assign(new Error(), { name: "Blocked" });

    const wav = new Wav(context.sampleRate);
    const samples = new AudioWorkletNode(context, "samples", { channelCount: 1, channelCountMode: "explicit" });
    context.createMediaStreamSource(stream).connect(samples);
    samples.connect(context.destination); // it plays nothing, and Safari runs only what leads there

    const stop = () => this.interrupt();
    let timer = setTimeout(stop, DEAD);
    off.addEventListener("abort", () => clearTimeout(timer));
    samples.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
      if (off.aborted) return;
      clearTimeout(timer);
      timer = setTimeout(stop, DEAD);
      if (this.wav === wav) this.hears(wav, data);
    };
    const [track] = stream.getAudioTracks();
    track?.addEventListener("ended", stop, { signal: off });
    track?.addEventListener("mute", stop, { signal: off }); // a call, or another app that took it
    context.addEventListener("statechange", () => context.state !== "running" && stop(), { signal: off });
    document.addEventListener("visibilitychange", () => document.hidden && stop(), { signal: off });
    // The screen of a phone locks by itself in less than a recording may take.
    navigator.wakeLock
      ?.request("screen")
      .then((lock) => {
        const free = () => void lock.release();
        if (off.aborted) free();
        else off.addEventListener("abort", free);
      })
      .catch(() => {}); // not in this browser, or not with this little battery
    return wav;
  }

  private hears(wav: Wav, heard: Float32Array) {
    wav.add(heard);
    if (wav.full) return this.pause(FULL + (this.held ? LET_GO : DECIDE));
    const second = Math.floor(wav.seconds * 2); // twice, so that none is skipped on the screen
    if (second === this.second) return;
    this.second = second;
    if (this.owner.connected) this.owner.mineDoing.tells("recording");
    this.set({});
  }

  /** Go on without the finger. */
  lock() {
    this.handsFree = true;
    this.set({ held: false, hint: this.hint.replace(LET_GO, DECIDE) });
  }

  /** The finger was lifted. -> whether something was sent. */
  letGo(): boolean {
    if (!this.held) return false;
    if (this.phase !== "asking") return this.send();
    this.set({ held: false });
    return false;
  }

  /** The microphone stopped, or nobody is looking at the page any more. */
  interrupt() {
    if (this.phase === "asking") this.cancel();
    if (this.phase !== "recording") return;
    this.held = false;
    if (this.wav!.seconds < SHORTEST) this.drop({ hint: "A gravação parou logo no começo. Grave de novo." });
    else this.pause(STOPPED);
  }

  /** One that was stopped and neither sent nor thrown away when its page went: another app sharing
   * something opens a new one. */
  resume(audio: Chosen) {
    this.ready = audio;
    this.set({ phase: "stopped", hint: STOPPED });
  }

  private made(wav: Wav): Chosen {
    const seconds = Math.ceil(wav.seconds);
    const recorded = Date.now();
    return { kind: "voice", name: null, blob: wav.file(), original: "", width: null, height: null, seconds, recorded };
  }

  private pause(hint: string) {
    this.release();
    if (this.wav!.peak >= SILENT) this.owner.keepAudio((this.ready = this.made(this.wav!)));
    this.set({ phase: "stopped", hint });
  }

  cancel() {
    this.drop({});
  }

  private drop(said: { problem?: string; hint?: string }) {
    this.attempt++;
    this.release();
    this.wav = this.ready = null;
    this.owner.keepAudio(null);
    this.owner.mineDoing.over();
    this.set({ phase: "idle", held: false, problem: "", hint: "", ...said });
  }

  send(): boolean {
    const { wav, ready } = this;
    if (ready) {
      this.owner.sendAudio(ready); // kept as one that waits before it is thrown away here
      this.drop({});
      return true;
    }
    if (!wav || (this.phase !== "recording" && this.phase !== "stopped")) return false;
    this.release();
    if (wav.seconds < SHORTEST) this.drop({ hint: TOO_SHORT });
    else if (wav.peak < SILENT) this.drop({ problem: NOTHING_HEARD });
    else {
      this.owner.sendAudio(this.made(wav));
      this.drop({});
      return true;
    }
    return false;
  }

  /** The person went on to something else. */
  forgetWhatWasSaid() {
    if (this.phase === "idle" && (this.problem || this.hint)) this.set({ problem: "", hint: "" });
  }
}
