// What the microphone hears, on its way to the page (recorder.ts). It runs in the browser's audio
// thread (an AudioWorklet), from a file of its own: the page knows its address from index.html.
export {};

declare class AudioWorkletProcessor {
  readonly port: MessagePort;
}
declare function registerProcessor(name: string, processor: typeof AudioWorkletProcessor): void;

const TOGETHER = 1024; // some 20 ms; the browser gives 128 at a time

class Samples extends AudioWorkletProcessor {
  private part = new Float32Array(TOGETHER);
  private filled = 0;

  process([input]: Float32Array[][]): boolean {
    const heard = input?.[0];
    if (!heard) return true;
    for (const sample of heard) {
      this.part[this.filled++] = sample;
      if (this.filled < TOGETHER) continue;
      this.port.postMessage(this.part, [this.part.buffer]);
      this.part = new Float32Array(TOGETHER);
      this.filled = 0;
    }
    return true;
  }
}

registerProcessor("samples", Samples);
