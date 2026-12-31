// "Baixar", in the full list: what it finds, as a file. The program makes it when it is asked for (download_file.py).
//
// It comes as the answer to a request with the filters in its body, as the list itself does (search.tsx), so no address
// that a server writes down has the words. Then the device takes it as it does the documents of the conversa (attachments.tsx).
import { useRef, useState } from "preact/hooks";
import { download, Refused } from "./api";
import type { Download, Search } from "./api-types";
import { Frame } from "./form";
import { isApple, isInstalled } from "./install";

export type Format = NonNullable<Download["format"]>;

const FORMATS: [Format, string, string][] = [
  ["xlsx", "Planilha (XLSX)", "Abre no Excel, no Google Planilhas e no Numbers"],
  ["csv", "CSV", "Para importar em outros programas"],
  ["json", "JSON", "Para quem programa"],
];
export const isFormat = (text: string | null): text is Format => FORMATS.some(([format]) => format === text);

interface DownloadingProps {
  wanted: Partial<Search>; // as the list has it at this moment
  format: Format; // the one that is chosen as it opens
  what: string; // "12 lançamentos, dezembro"
  coming: boolean; // are there some of the coming months among them, which the period does not say?
  narrowed: boolean; // is there a filter, or are there words?
  onClose: () => void;
}

type State = "choosing" | "waiting" | "ready" | "done";

export function Downloading({ wanted, format: first, what, coming, narrowed, onClose }: DownloadingProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [format, setFormat] = useState(first);
  const [state, setState] = useState<State>("choosing");
  const [error, setError] = useState("");
  const file = useRef<File>(undefined); // on an iPhone, until its sheet took it

  // The installed app on an iPhone shows a downloaded file in its own place, with no way back (attachments.tsx). The
  // system's sheet opens and saves it, but only soon after a touch: when the file took longer, another one is asked for.
  const share = async () => {
    try {
      await navigator.share({ files: [file.current!] });
      setState("done");
    } catch (problem) {
      const { name } = problem as Error;
      setState("ready");
      if (name !== "AbortError" && name !== "NotAllowedError") {
        setError("Não deu para abrir o arquivo neste aparelho. Tente em outro formato.");
      }
    }
  };
  const ask = async () => {
    setError("");
    setState("waiting");
    try {
      const got = await download({ ...wanted, format });
      if (!dialog.current?.open) return; // the person gave up
      if (isApple && isInstalled) {
        file.current = got;
        return await share();
      }
      save(got);
      setState("done");
    } catch (problem) {
      if (!(problem instanceof Refused)) throw problem;
      setError(problem.message);
      setState("choosing");
    }
  };
  const over = state === "done";
  return (
    <Frame dialog={dialog} title="Baixar lançamentos" onClose={onClose}>
      <p>
        {what}
        {narrowed && ", com os filtros da lista"}.
        {coming && " Inclui os dos próximos meses."}
      </p>
      <fieldset class="scope" disabled={state === "waiting"}>
        <legend>Formato</legend>
        {FORMATS.map(([one, name, note]) => (
          <label key={one}>
            <input
              type="radio"
              name="format"
              checked={format === one}
              onChange={() => {
                setFormat(one);
                setState("choosing");
                setError("");
              }}
            />
            <span>
              {name}
              <span class="note">{note}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <p class="state" role="status">
        {state === "waiting" && "Preparando o arquivo…"}
        {state === "ready" && !error && "O arquivo está pronto."}
        {over && (isApple && isInstalled ? "Pronto." : "Pronto. O arquivo está nos downloads deste aparelho.")}
      </p>
      <div class="buttons">
        {over ? (
          <button type="button" class="main" onClick={() => dialog.current!.close()}>
            Fechar
          </button>
        ) : (
          <>
            <button
              type="button"
              class="main"
              disabled={state === "waiting"}
              onClick={() => {
                setError("");
                void (state === "ready" ? share() : ask());
              }}
            >
              {state === "ready" ? "Abrir ou salvar" : "Baixar"}
            </button>
            <button type="button" onClick={() => dialog.current!.close()}>
              Cancelar
            </button>
          </>
        )}
      </div>
    </Frame>
  );
}

/** As a link to it would. */
function save(file: File) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = file.name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000); // some browsers read it only after a while
}
