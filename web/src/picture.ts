// What a person chose, made ready to be sent, here on the device: a picture is reduced, turned
// upright and stripped of everything but its points (so also of where it was taken); anything else
// goes as it is. What it is, and whether nheww reads it, only the program says (nheww/formats.py).
import type { Chosen } from "./kept";

const LARGEST = 25 * 1024 * 1024; // LARGEST_FILE in formats.py
const LARGEST_ORIGINAL = 200 * 1024 * 1024; // of a picture that is going to be reduced
const POINTS = 5_000_000; // KEPT_POINTS in apart.py: a long receipt stays readable
const LONGEST_SIDE = 8000;
const QUALITY = 0.82;

/** Why something cannot be sent, in words for the person. */
export class Unusable extends Error {}

export async function prepare(file: File): Promise<Chosen> {
  const named = file.name ? `“${file.name}”` : "este arquivo";
  // A picture may be larger, because it is reduced. A video is not even read into memory.
  if (file.size > LARGEST_ORIGINAL || (file.size > LARGEST && !(await isPicture(file)))) throw tooLarge(named);
  let bytes: Uint8Array<ArrayBuffer>;
  try {
    // In memory from here on: a phone may take back the permission to read the file.
    bytes = new Uint8Array(await file.arrayBuffer());
  } catch {
    throw new Unusable(`Não consegui abrir ${named} neste aparelho.`);
  }
  const original = await hash(bytes);
  // One in TIFF can have several pages, and a browser that opens it would show the first.
  const isTiff = begins(bytes, "II*\0") || begins(bytes, "MM\0*");
  const picture = isTiff ? null : await reduce(new Blob([bytes], { type: file.type }));
  if (picture) return { kind: "image", name: null, original, ...picture };
  // Only an iPhone's browser opens HEIC, and Android phones make it too: the program opens it.
  if (begins(bytes, "ftyp", 4) && /^(he|mif1|msf1)/.test(text(bytes, 8, 12))) {
    limit(bytes, named);
    const blob = new Blob([withoutPlace(bytes)], { type: "image/heic" });
    return { kind: "image", name: null, blob, original, width: null, height: null };
  }
  limit(bytes, named);
  return { kind: "document", name: file.name, blob: new Blob([bytes]), original, width: null, height: null };
}

function limit(bytes: Uint8Array, named: string) {
  if (bytes.length > LARGEST) throw tooLarge(named);
}

const tooLarge = (named: string) =>
  new Unusable(
    `Não posso enviar ${named}: passa de ${LARGEST / 1024 ** 2} MB. Envie só a parte que importa, em PDF ou foto.`,
  );

async function isPicture(file: File): Promise<boolean> {
  const address = URL.createObjectURL(file);
  const image = new Image();
  image.src = address;
  try {
    await image.decode();
    return true;
  } catch {
    return false;
  } finally {
    URL.revokeObjectURL(address);
  }
}

const text = (bytes: Uint8Array, from: number, to: number) =>
  String.fromCharCode(...bytes.subarray(from, to));

const begins = (bytes: Uint8Array, what: string, at = 0) =>
  text(bytes, at, at + what.length) === what;

async function hash(bytes: Uint8Array<ArrayBuffer>): Promise<string> {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

interface Reduced {
  blob: Blob;
  width: number;
  height: number;
}

/** null: this browser does not open it. What is drawn on the canvas is upright: a browser turns a
 * picture as its file says before it draws it. */
async function reduce(picture: Blob): Promise<Reduced | null> {
  const address = URL.createObjectURL(picture);
  const image = new Image();
  image.src = address;
  try {
    await image.decode();
    const { naturalWidth: w, naturalHeight: h } = image;
    if (!w || !h) return null;
    const scale = Math.min(1, Math.sqrt(POINTS / (w * h)), LONGEST_SIDE / Math.max(w, h));
    return await drawn(image, Math.round(w * scale), Math.round(h * scale));
  } catch {
    return null;
  } finally {
    URL.revokeObjectURL(address);
  }
}

/** A picture, or what a camera shows now, as a JPEG of this size. */
export async function drawn(source: CanvasImageSource, w: number, h: number): Promise<Reduced> {
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, w);
  canvas.height = Math.max(1, h);
  const pen = canvas.getContext("2d", { alpha: false })!;
  pen.fillStyle = "white"; // behind what is transparent
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.imageSmoothingQuality = "high";
  pen.drawImage(source, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", QUALITY));
  if (!blob) throw new Error("The canvas gave no picture");
  const { width, height } = canvas;
  canvas.width = canvas.height = 0; // an iPhone keeps the memory until then
  return { blob, width, height };
}

/** A picture this browser cannot draw again: where it was taken is erased from the file, with the
 * rest of what the phone noted in it (Exif and XMP). Which way is up is kept elsewhere in HEIC. */
function withoutPlace(bytes: Uint8Array<ArrayBuffer>): Uint8Array<ArrayBuffer> {
  const clean = bytes.slice();
  const find = (what: string, from = 0) => {
    const codes = Array.from(what, (c) => c.charCodeAt(0));
    for (let at = clean.indexOf(codes[0]!, from); at >= 0; at = clean.indexOf(codes[0]!, at + 1)) {
      if (codes.every((code, n) => clean[at + n] === code)) return at;
    }
    return -1;
  };
  for (const order of ["II*\0", "MM\0*"]) {
    for (let at = find(`Exif\0\0${order}`); at >= 0; at = find(`Exif\0\0${order}`, at + 1)) {
      blank(clean, at + 6);
    }
  }
  for (let at = find("<x:xmpmeta"); at >= 0; at = find("<x:xmpmeta", at + 1)) {
    const end = find("</x:xmpmeta>", at);
    clean.fill(32, at, end < 0 ? clean.length : end + 12);
  }
  return clean;
}

/** Empty a block of Exif: all the lists of notes in it, and what they point at. */
function blank(bytes: Uint8Array<ArrayBuffer>, start: number) {
  const view = new DataView(bytes.buffer, bytes.byteOffset + start);
  const little = view.getUint16(0) === 0x4949;
  const sizes = [0, 1, 1, 2, 4, 8, 1, 1, 2, 4, 8, 4, 8];
  let end = 8;
  const seen = new Set<number>();
  const lists = [view.getUint32(4, little)];
  try {
    while (lists.length) {
      const list = lists.pop()!;
      if (!list || seen.has(list)) continue;
      seen.add(list);
      const count = view.getUint16(list, little);
      for (let n = 0; n < count; n++) {
        const note = list + 2 + n * 12;
        const length = (sizes[view.getUint16(note + 2, little)] ?? 1) * view.getUint32(note + 4, little);
        const value = view.getUint32(note + 8, little);
        if (length > 4) end = Math.max(end, value + length);
        // The lists inside: the camera's, the place's, the other programs'.
        if ([0x8769, 0x8825, 0xa005].includes(view.getUint16(note, little))) lists.push(value);
      }
      end = Math.max(end, list + 6 + count * 12);
      lists.push(view.getUint32(list + 2 + count * 12, little));
    }
  } catch {
    // It points outside the file: what was found so far is emptied.
  }
  // What stays is its beginning, and a list with nothing in it right after.
  bytes.fill(0, start + 8, Math.min(bytes.length, start + end));
  view.setUint32(4, 8, little);
}
