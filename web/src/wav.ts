// The one format audio is sent in, on every device: WAV, 16-bit samples, one channel, 16,000 a
// second (nheww/audio.py takes no other). Browsers record in formats of their own, which the
// transcription service does not take, and at the rate of the microphone.

const RATE = 16_000;
/** Seconds. The service takes 120, and this leaves it no reason to count one more. */
export const LONGEST = 119.5;
const HEADER = 44;
const REACH = 16; // how many zeros of its curve the filter goes to on each side

/** Takes what a microphone hears and keeps it at 16,000 samples a second. Each one is made of the
 * ones around its moment, without the tones that are too high for that rate: left in, they would
 * come back as noise. */
export class Wav {
  /** The loudest there was, from 0 to 1. */
  peak = 0;
  private readonly kept = new Int16Array(LONGEST * RATE);
  private count = 0;
  private readonly step: number; // samples of the microphone for each one kept
  private readonly pass: number; // the part of the microphone's tones that is kept
  private readonly half: number; // samples on each side that make one
  private readonly filters = new Map<number, Float32Array>();
  private waiting: Float32Array; // what the next ones are made of
  private first: number; // the number of the first of those

  constructor(rate: number) {
    this.step = rate / RATE;
    this.pass = Math.min(1, RATE / rate) * 0.94;
    this.half = Math.ceil(REACH / this.pass);
    this.waiting = new Float32Array(this.half);
    this.first = -this.half;
  }

  get seconds(): number {
    return this.count / RATE;
  }

  get full(): boolean {
    return this.count === this.kept.length;
  }

  add(heard: Float32Array) {
    const all = new Float32Array(this.waiting.length + heard.length);
    all.set(this.waiting);
    all.set(heard, this.waiting.length);
    let from = 0;
    for (; !this.full; this.count++) {
      const at = this.count * this.step;
      const near = Math.floor(at);
      from = near - this.half + 1 - this.first;
      if (from + 2 * this.half > all.length) break;
      const filter = this.filter(at - near);
      let sum = 0;
      for (let n = 0; n < filter.length; n++) sum += filter[n]! * all[from + n]!;
      this.peak = Math.max(this.peak, Math.abs(sum));
      this.kept[this.count] = Math.max(-1, Math.min(1, sum)) * 0x7fff;
    }
    this.waiting = all.slice(from);
    this.first += from;
  }

  private filter(fraction: number): Float32Array {
    const which = Math.round(fraction * 512);
    let filter = this.filters.get(which);
    if (filter) return filter;
    filter = new Float32Array(2 * this.half).map((_, n) => {
      const far = n - this.half + 1 - which / 512;
      const x = Math.PI * far * this.pass;
      const edge = (Math.PI * far) / this.half;
      const fade = 0.42 + 0.5 * Math.cos(edge) + 0.08 * Math.cos(2 * edge);
      return Math.abs(far) > this.half ? 0 : fade * (x ? Math.sin(x) / x : 1);
    });
    const sum = filter.reduce((a, b) => a + b, 0);
    filter = filter.map((part) => part / sum);
    this.filters.set(which, filter);
    return filter;
  }

  file(): Blob {
    this.add(new Float32Array(this.half)); // the last ones need something after them
    const bytes = this.count * 2;
    const data = new DataView(new ArrayBuffer(HEADER + bytes));
    const text = (at: number, words: string) =>
      [...words].forEach((letter, n) => data.setUint8(at + n, letter.charCodeAt(0)));
    text(0, "RIFF");
    data.setUint32(4, HEADER - 8 + bytes, true);
    text(8, "WAVEfmt ");
    data.setUint32(16, 16, true);
    data.setUint16(20, 1, true); // samples as they are
    data.setUint16(22, 1, true); // channels
    data.setUint32(24, RATE, true);
    data.setUint32(28, RATE * 2, true);
    data.setUint16(32, 2, true);
    data.setUint16(34, 16, true);
    text(36, "data");
    data.setUint32(40, bytes, true);
    for (let n = 0; n < this.count; n++) data.setInt16(HEADER + n * 2, this.kept[n]!, true);
    return new Blob([data.buffer], { type: "audio/wav" });
  }
}
