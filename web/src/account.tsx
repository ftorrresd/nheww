import { useEffect, useRef, useState } from "preact/hooks";
import { changePassword, devices, disconnect, LOGGED_OUT, Refused, words } from "./api";
import type { DeviceInfo } from "./api-types";
import { dayAndHour } from "./clock";
import { Field } from "./field";
import { InstallSection } from "./install";
import type { Kept } from "./kept";
import { NotifySection } from "./notifications";
import { ThemeSection } from "./theme-button";
import { Title } from "./title";

/** `unsent`: how many messages were written on this device and not sent yet. */
export function Account({ name, unsent, kept }: { name: string; unsent: () => Promise<number>; kept: Kept }) {
  return (
    <main class="page">
      <a class="back" href="#">
        <svg aria-hidden="true" viewBox="0 0 18 18" width="18" height="18">
          <path d="M11.5 3.5L6 9l5.5 5.5" />
        </svg>
        Conversa
      </a>
      <Title>Sua conta</Title>
      <p class="note">Você entrou como {name}.</p>
      <NotifySection kept={kept} />
      <ThemeSection />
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
      setDone(`${device.name} foi desconectado.`);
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
      <p class="note">Perdeu um aparelho? Desconecte-o aqui: ele deixa de abrir a conversa.</p>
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
          ? "1 mensagem ainda não foi enviada e será perdida."
          : `${lost} mensagens ainda não foram enviadas e serão perdidas.`}
      </p>
      <div>
        <button type="button" class="main" ref={stay} onClick={props.onStay}>
          Ficar
        </button>
        <button type="button" class="danger" onClick={props.onLeave}>
          Sair e perder
        </button>
      </div>
    </div>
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
      setDone("Senha trocada. Os aparelhos conectados continuam conectados.");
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
