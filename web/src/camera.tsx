// Taking a picture. A phone's own camera app takes the best ones, and the browser opens it for a
// file field that asks for it (`capture`). A computer has no such app: there the picture is taken
// in the page.
import { useEffect, useRef, useState } from "preact/hooks";
import { isApple } from "./install";
import { overlay } from "./overlay";
import { drawn } from "./picture";
import { inTheMiddle } from "./update";

const isAndroid = /Android/.test(navigator.userAgent);
export const hasCameraApp = "capture" in HTMLInputElement.prototype;

const OTHERWISE = "Enquanto isso, dá para enviar pelo clipe uma foto que você já tirou.";
const HOW_TO_ALLOW = isApple
  ? `O aparelho não deixou usar a câmera. Para permitir, abra Ajustes, Apps, Safari, Câmera, e escolha Permitir. ${OTHERWISE}`
  : isAndroid
    ? `O aparelho não deixou usar a câmera. Para permitir, abra as Configurações do Android, Apps, o seu navegador, Permissões, Câmera. ${OTHERWISE}`
    : `O navegador não deixou usar a câmera. Para permitir, clique no ícone ao lado do endereço da página, libere a câmera e tente de novo. ${OTHERWISE}`;

/** The field came back without a picture. Did the person give up, or was the camera refused? The
 * browser does not say. When it knows that it is refused, it is; and on Android the camera app
 * hides the page, so if the page never left the screen, there was no camera.
 * -> what to tell the person, or nothing. */
export async function whyNoPicture(leftTheScreen: boolean): Promise<string> {
  try {
    const { state } = await navigator.permissions.query({ name: "camera" as PermissionName });
    if (state === "denied") return HOW_TO_ALLOW;
  } catch {
    // This browser does not tell.
  }
  return isAndroid && !leftTheScreen ? HOW_TO_ALLOW : "";
}

/** Take a picture in the page. */
export function takePicture(onTaken: (picture: File) => void) {
  overlay("Câmera", (close) => (
    <Camera
      onTaken={(picture) => {
        close();
        onTaken(picture);
      }}
    />
  ));
}

function Camera({ onTaken }: { onTaken: (picture: File) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [state, setState] = useState<"asking" | "on" | string>("asking");
  useEffect(() => {
    let stream: MediaStream | undefined;
    let closed = false;
    inTheMiddle("camera", true);
    const stop = () => stream?.getTracks().forEach((track) => track.stop());
    void (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment", width: { ideal: 3840 }, height: { ideal: 2160 } },
        });
        if (closed) return stop();
        video.current!.srcObject = stream;
        await video.current!.play();
        if (!closed) setState("on");
      } catch (problem) {
        const { name } = problem as Error;
        if (closed) return;
        if (name === "NotAllowedError") setState(HOW_TO_ALLOW);
        else if (name === "NotFoundError") setState(`Não encontrei uma câmera. ${OTHERWISE}`);
        else setState(`Não consegui abrir a câmera. Outro programa pode estar com ela. ${OTHERWISE}`);
      }
    })();
    return () => {
      closed = true;
      inTheMiddle("camera", false);
      stop();
    };
  }, []);
  const take = async () => {
    const { videoWidth, videoHeight } = video.current!;
    const { blob } = await drawn(video.current!, videoWidth, videoHeight);
    onTaken(new File([blob], "", { type: blob.type }));
  };
  const said = state !== "asking" && state !== "on";
  return (
    <div class="camera">
      {said ? (
        <p role="alert">{state}</p>
      ) : (
        <>
          <video ref={video} muted playsInline aria-label="O que a câmera vê" />
          {state === "asking" && <p role="status">Abrindo a câmera…</p>}
          <button type="button" class="main" disabled={state !== "on"} onClick={take}>
            Tirar foto
          </button>
        </>
      )}
    </div>
  );
}
