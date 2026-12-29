import { useEffect, useRef, useState } from "preact/hooks";
import { changePassword, devices, disconnect, forget, LOGGED_OUT, Refused, remembered, words } from "./api";
import type { DeviceInfo, Note } from "./api-types";
import { dayAndHour } from "./clock";
import { Field } from "./field";
import { InstallSection } from "./install";
import type { Kept } from "./kept";
import { NotifySection } from "./notifications";
import { ThemeSection } from "./theme-button";

/** `unsent`: how many messages were written on this device and not sent yet. */
export function Account({ name, unsent, kept }: { name: string; unsent: () => Promise<number>; kept: Kept }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <main class="page account">
      <h1 ref={heading} tabIndex={-1}>
        Sua conta
      </h1>
      <p class="note">Você entrou como {name}.</p>
      <NotifySection kept={kept} />
      <ThemeSection />
      <Remembered />
      <KeptSection />
      <DeviceList unsent={unsent} />
      <InstallSection />
      <Password />
    </main>
  );
}

function DeviceList({ unsent }: { unsent: () => Promise<number> }) {
  const [found, setFound] = useState<DeviceInfo[]>([]);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const [leaving, setLeaving] = useState<{ device: DeviceInfo; lost: number }>();
  const leave = useRef<HTMLButtonElement>(null);

  async function load() {
    setFound((await devices()).devices);
  }

  useEffect(() => {
    load().catch((problem: unknown) => setError(words(problem)));
  }, []);

  async function remove(device: DeviceInfo) {
    setError("");
    setDone("");
    try {
      await disconnect(device.id);
      if (device.this) {
        dispatchEvent(new Event(LOGGED_OUT));
        return;
      }
      await load();
      setDone(`Você desconectou ${device.name}.`);
      heading.current?.focus(); // the button that had it is gone
    } catch (problem) {
      setError(words(problem));
    }
  }

  async function press(device: DeviceInfo) {
    const lost = device.this ? await unsent() : 0;
    if (lost) setLeaving({ device, lost });
    else await remove(device);
  }

  return (
    <section>
      <h2 id="devices" ref={heading} tabIndex={-1}>
        Aparelhos conectados
      </h2>
      <p class="note">Perdeu um aparelho? Desconecte aqui, e ele não abre mais a conversa.</p>
      <ul aria-labelledby="devices">
        {found.map((device) => (
          <li key={device.id}>
            <span>
              <strong>{device.name}</strong>
              <span class="note">
                {device.this
                  ? "Este aparelho"
                  : `Último uso em ${dayAndHour(device.last_used_at)}`}
              </span>
            </span>
            <button
              type="button"
              class="danger"
              ref={device.this ? leave : undefined}
              aria-label={device.this ? "Sair neste aparelho" : `Desconectar ${device.name}`}
              onClick={() => press(device)}
            >
              {device.this ? "Sair" : "Desconectar"}
            </button>
          </li>
        ))}
      </ul>
      {leaving && (
        <Leaving
          lost={leaving.lost}
          onLeave={() => {
            setLeaving(undefined);
            void remove(leaving.device);
          }}
          onStay={() => {
            setLeaving(undefined);
            leave.current?.focus();
          }}
        />
      )}
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <p class="done" role="status">
        {done}
      </p>
    </section>
  );
}

/** Logging out removes what this device keeps, and with it what was not sent. */
function Leaving(props: { lost: number; onLeave: () => void; onStay: () => void }) {
  const stay = useRef<HTMLButtonElement>(null);
  useEffect(() => stay.current?.focus(), []);
  const { lost } = props;
  return (
    <div class="leaving" role="alertdialog" aria-labelledby="leaving" aria-describedby="lost">
      <h3 id="leaving">Sair agora?</h3>
      <p id="lost">
        {lost === 1
          ? "1 mensagem ainda não foi enviada e vai se perder."
          : `${lost} mensagens ainda não foram enviadas e vão se perder.`}
      </p>
      <div>
        <button type="button" class="main" ref={stay} onClick={props.onStay}>
          Ficar
        </button>
        <button type="button" class="danger" onClick={props.onLeave}>
          Sair mesmo assim
        </button>
      </div>
    </div>
  );
}

/** What nheww was asked to remember, of the whole casa. */
function Remembered() {
  const [notes, setNotes] = useState<Note[]>();
  const [asking, setAsking] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const stay = useRef<HTMLButtonElement>(null);
  const asked = useRef<HTMLButtonElement>(null); // the button that brought the question

  const load = async () => setNotes((await remembered()).notes);

  useEffect(() => {
    load().catch((problem: unknown) => setError(words(problem)));
  }, []);
  useEffect(() => stay.current?.focus(), [asking]);

  async function remove(note: Note) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await forget(note.id).catch((problem: unknown) => {
        if (!(problem instanceof Refused && problem.status === 404)) throw problem; // somebody else did
      });
      setAsking(undefined);
      setNotes((all) => all?.filter(({ id }) => id !== note.id));
      setDone("Apagado. O nheww não lembra mais disso.");
      heading.current?.focus(); // the button that had it is gone
    } catch (problem) {
      setError(words(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h2 id="remembered" ref={heading} tabIndex={-1}>
        O que o nheww lembra
      </h2>
      {notes?.length === 0 ? (
        <p class="note">
          Nada por enquanto. Peça na conversa, como em “nheww, lembra que o mercado é sempre no crédito”.
        </p>
      ) : (
        <p class="note">Vocês pediram na conversa, e ele leva em conta em tudo o que faz.</p>
      )}
      <ul aria-labelledby="remembered">
        {notes?.map((note) => (
          <li key={note.id} class="remembered">
            <span>
              <strong>{note.text}</strong>
              <span class="note">
                {note.by ?? "Alguém"} pediu em {dayAndHour(note.at)}
              </span>
            </span>
            <button
              type="button"
              class="danger"
              ref={asking === note.id ? asked : undefined}
              aria-label={`Apagar: ${note.text}`}
              onClick={() => {
                setDone("");
                setError("");
                setAsking(note.id);
              }}
            >
              Apagar
            </button>
            {asking === note.id && (
              <div class="leaving" role="alertdialog" aria-labelledby="forgetting" aria-describedby="for-all">
                <h3 id="forgetting">Apagar isto?</h3>
                <p id="for-all">O nheww esquece para a casa toda. O que já está registrado não muda.</p>
                <div>
                  <button
                    type="button"
                    class="main"
                    ref={stay}
                    onClick={() => {
                      setAsking(undefined);
                      asked.current?.focus();
                    }}
                  >
                    Cancelar
                  </button>
                  <button type="button" class="danger" aria-disabled={busy} onClick={() => remove(note)}>
                    Apagar
                  </button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <p class="done" role="status">
        {done}
      </p>
    </section>
  );
}

/** The same rules as in the README ("What is kept, and for how long"). */
const KEPT: [string, string][] = [
  [
    "Lançamentos",
    "Ficam para sempre. Se alguém excluir um, dá para restaurar em até 30 dias. Depois disso, ele é apagado de vez.",
  ],
  ["Mensagens", "Ficam para sempre, a não ser que quem escreveu apague."],
  [
    "Fotos e documentos",
    "Ficam por 6 meses a partir do dia do envio, mesmo os comprovantes. Se você precisar por mais tempo, salve uma cópia. Antes disso, só somem se a mensagem for apagada ou, no caso de um comprovante, se o lançamento for apagado de vez. O que o nheww leu neles continua aparecendo na busca.",
  ],
  ["Áudios", "São apagados assim que viram texto."],
  [
    "Backups",
    "Cada um fica por 30 dias. Eles têm os lançamentos e as mensagens, mas não as fotos nem os documentos. O que vocês apagam ainda fica nos backups já feitos, até eles serem apagados também.",
  ],
];

function KeptSection() {
  return (
    <section>
      <h2 id="kept">O que fica guardado</h2>
      <ul aria-labelledby="kept">
        {KEPT.map(([what, how]) => (
          <li key={what} class="kept">
            <span>
              <strong>{what}</strong>
              <span class="note">{how}</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Password() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [shown, setShown] = useState(false);
  const [wrong, setWrong] = useState<{ field: "current" | "next"; error: string }>();
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const fields = { current: useRef<HTMLInputElement>(null), next: useRef<HTMLInputElement>(null) };

  async function send(event: Event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setWrong(undefined);
    setDone("");
    try {
      await changePassword({ current, new: next });
      setCurrent("");
      setNext("");
      setShown(false);
      setDone("Senha trocada. Seus aparelhos continuam conectados.");
    } catch (problem) {
      const field = problem instanceof Refused && problem.status === 422 ? "next" : "current";
      setWrong({ field, error: words(problem) });
      fields[field].current?.focus();
    } finally {
      setBusy(false);
    }
  }

  const type = shown ? "text" : "password";
  const error = (field: "current" | "next") => (wrong?.field === field ? wrong.error : "");
  return (
    <section>
      <h2>Trocar a senha</h2>
      <form method="post" onSubmit={send}>
        <Field
          label="Senha atual"
          input={fields.current}
          type={type}
          value={current}
          onValue={setCurrent}
          autocomplete="current-password"
          error={error("current")}
        />
        <Field
          label="Senha nova"
          input={fields.next}
          type={type}
          value={next}
          onValue={setNext}
          autocomplete="new-password"
          hint="Pelo menos 10 caracteres."
          error={error("next")}
        />
        <label class="check">
          <input
            type="checkbox"
            checked={shown}
            onChange={(event) => setShown(event.currentTarget.checked)}
          />
          Mostrar as senhas
        </label>
        <button type="submit" class="main" aria-disabled={busy}>
          {busy ? "Trocando…" : "Trocar a senha"}
        </button>
        <p class="done" role="status">
          {done}
        </p>
      </form>
    </section>
  );
}
