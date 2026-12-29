// Pictures and documents as they are shown: in a message, before and after it is sent, and as the
// receipt of a lançamento.
import { useEffect, useState } from "preact/hooks";
import type { File as Sent } from "./api-types";
import { Icon } from "./icons";
import { isApple, isInstalled } from "./install";
import type { Chosen } from "./kept";
import { overlay } from "./overlay";
import { fullDay, shortDay } from "./periods";

/** One that was sent has an `id`; one of this device has the file itself, for as long as the page
 * is open. */
export interface Shown extends Omit<Sent, "id"> {
  id?: number;
  blob?: Blob;
}

export const waiting = (file: Chosen): Shown => ({
  kind: file.kind === "image" ? "image" : "document", // an audio is shown by audio.tsx
  what: null, // the program says it, once it has it
  name: file.name,
  size: file.blob.size,
  width: file.width,
  height: file.height,
  kept: true,
  erased: false,
  expired: false,
  until: null,
  blob: file.blob,
});

/** The files of a message. `whose`: "de Ana", for who does not see them. */
export function Files({ files, whose }: { files: Shown[]; whose: string }) {
  const pictures = files.filter((file) => file.kind === "image");
  const documents = files.filter((file) => file.kind === "document");
  return (
    <>
      {pictures.length > 0 && (
        <div class={`pictures${pictures.length > 1 ? " several" : ""}`}>
          {pictures.map((file, n) => {
            const which = pictures.length > 1 ? ` ${n + 1} de ${pictures.length}` : "";
            return <Picture key={n} file={file} label={`Foto${which} ${whose}`} />;
          })}
        </div>
      )}
      {documents.map((file, n) => (
        <Document key={n} file={file} />
      ))}
    </>
  );
}

/** What a lançamento was read from, among its details. */
export function Receipt({ file }: { file: Sent }) {
  return (
    <div class="receipt">
      {file.kind === "image" ? (
        <Picture file={file} label="Comprovante" />
      ) : (
        <Document file={file} />
      )}
    </div>
  );
}

function useAddress(blob: Blob | undefined): string | undefined {
  const [address, setAddress] = useState<string>();
  useEffect(() => {
    if (!blob) return setAddress(undefined);
    const made = URL.createObjectURL(blob);
    setAddress(made);
    return () => URL.revokeObjectURL(made);
  }, [blob]);
  return address;
}

/** In the place of a file that cannot be opened any more, on any device: which of three ways it went. */
function Gone({ file }: { file: Shown }) {
  const picture = file.kind === "image";
  const what = picture ? "Esta foto" : "Este documento";
  const over = picture ? "ficou guardada por 6 meses e foi apagada" : "ficou guardado por 6 meses e foi apagado";
  return (
    <span class="gone">
      {file.erased
        ? "Comprovante apagado com o lançamento"
        : `${what} ${file.expired ? over : "não está mais no nheww"}`}
    </span>
  );
}

export function Thumbnail({ file }: { file: Chosen }) {
  const address = useAddress(file.kind === "image" ? file.blob : undefined);
  const [failed, setFailed] = useState(false);
  if (file.kind !== "image") {
    return (
      <span class="paper">
        <Icon of="paper" size={24} />
      </span>
    );
  }
  if (failed) return <span class="paper">Foto</span>; // HEIC, outside an iPhone
  return address ? <img src={address} alt="" onError={() => setFailed(true)} /> : null;
}

function Picture({ file, label }: { file: Shown; label: string }) {
  const { id, width, height, kept, until } = file;
  // One this browser could not open was not measured either: the program's is shown instead.
  const blob = width || id === undefined ? file.blob : undefined;
  const own = useAddress(blob);
  const [failed, setFailed] = useState(false);
  const small = blob ? own : `/api/files/${id}/small`;
  useEffect(() => {
    const again = () => setFailed(false);
    again();
    addEventListener("online", again);
    return () => removeEventListener("online", again);
  }, [small]);
  if (!kept) return <Gone file={file} />;
  const measures = width && height ? { width, height } : {};
  if (failed && id === undefined) return <span class="picture failed">Foto</span>;
  if (failed) {
    return (
      <button type="button" class="picture failed" onClick={() => setFailed(false)}>
        {label}: não carregou. Tentar de novo
      </button>
    );
  }
  const open = () =>
    overlay(label, () => <Large blob={blob} address={`/api/files/${id}`} label={label} until={until} />);
  return (
    <button type="button" class="picture" aria-label={`${label}, abrir`} onClick={open}>
      {small && (
        <img
          src={small}
          alt=""
          loading="lazy"
          fetchPriority="low" // a browser has 6 connections, and writing goes first
          {...measures}
          onError={() => setFailed(true)}
        />
      )}
    </button>
  );
}

/** As wide as the screen: a long receipt scrolls, and two fingers make it larger. */
function Large(props: { blob?: Blob; address: string; label: string; until: string | null }) {
  const { blob, address, label, until } = props;
  const own = useAddress(blob);
  const [state, setState] = useState<"loading" | "there" | "failed">("loading");
  const from = blob ? own : address;
  return (
    <div class="large" tabIndex={0} role="group" aria-label={label}>
      {state === "loading" && <p role="status">Abrindo…</p>}
      {state === "failed" ? (
        <p role="alert">Não deu para abrir a foto. Veja se você está com internet.</p>
      ) : (
        from && (
          <img
            src={from}
            alt={label}
            onLoad={() => setState("there")}
            onError={() => setState("failed")}
          />
        )
      )}
      {state === "there" && until && (
        <p>Guardada até {fullDay(until)}. Para ficar com ela por mais tempo, salve uma cópia.</p>
      )}
    </div>
  );
}

export function size(bytes: number): string {
  const [value, unit] = bytes < 1e6 ? [bytes / 1e3, "KB"] : [bytes / 1e6, "MB"];
  const digits = unit === "MB" && value < 10 ? 1 : 0;
  return `${Math.max(value, 1).toLocaleString("pt-BR", { maximumFractionDigits: digits })} ${unit}`;
}

function Document({ file }: { file: Shown }) {
  const { id, kept, until } = file;
  const [error, setError] = useState("");
  const name = file.name ?? "Documento";
  const inside = (
    <>
      <Icon of="paper" size={24} />
      <span>
        <span class="hidden">Documento </span>
        <b>{name}</b>
        <span class="meta">{[file.what, file.size && size(file.size)].filter(Boolean).join(", ")}</span>
        {until && <span class="meta">Guardado até {shortDay(until)}</span>}
      </span>
    </>
  );
  if (!kept) return <Gone file={file} />;
  if (id === undefined) return <div class="document">{inside}</div>;
  if (!(isApple && isInstalled)) {
    return (
      <a class="document" href={`/api/files/${id}`} download={name}>
        {inside}
      </a>
    );
  }
  // The installed app on an iPhone shows a downloaded file in its own place, with no way back
  // (https://bugs.webkit.org/show_bug.cgi?id=290847). The system's sheet opens and saves it.
  const share = async () => {
    setError("");
    try {
      const answer = await fetch(`/api/files/${id}`);
      if (!answer.ok) throw new Error(String(answer.status));
      const blob = await answer.blob();
      const files = [new File([blob], name, { type: blob.type })];
      await navigator.share({ files });
    } catch (problem) {
      const { name: kind } = problem as Error;
      if (kind === "AbortError") return; // the person closed it
      setError(
        kind === "NotAllowedError" // it took so long that the touch no longer counts
          ? "O documento demorou a chegar. Toque de novo."
          : "Não deu para abrir o documento. Veja se você está com internet.",
      );
    }
  };
  return (
    <>
      <button type="button" class="document" onClick={share}>
        {inside}
      </button>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
    </>
  );
}
