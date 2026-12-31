import { useEffect, useRef, useState } from "preact/hooks";
import { changePassword, devices, disconnect, forget, LOGGED_OUT, logOut, Refused, remembered, words } from "./api";
import type { DeviceInfo, Note } from "./api-types";
import { dayAndHour } from "./clock";
import { AtalhoSection } from "./atalho";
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
      <LogOut name={name} unsent={unsent} />
      <NotifySection kept={kept} />
      <AtalhoSection kept={kept} />
      <ThemeSection />
      <Remembered />
      <KeptSection />
      <DeviceList />
      <InstallSection />
      <Password />
    </main>
  );
}

/** The way out of this device. It asks first, because coming back needs the password. */
function LogOut({ name, unsent }: { name: string; unsent: () => Promise<number> }) {
  const [lost, setLost] = useState<number>(); // what would be, while it asks
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const start = useRef<HTMLButtonElement>(null);
  const stay = useRef<HTMLButtonElement>(null);
  const asking = lost !== undefined;
  const asked = useRef(false);
  useEffect(() => {
    if (asking) stay.current?.focus();
    else if (asked.current) start.current?.focus();
    asked.current = asking;
  }, [asking]);

  function cancel() {
    if (busy) return;
    setError("");
    setLost(undefined);
  }

  async function leave() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      // Another tab may have written one since it was asked.
      const now = await unsent();
      if (now > lost!) {
        setLost(now);
        setBusy(false);
        return;
      }
      await logOut();
      dispatchEvent(new Event(LOGGED_OUT));
    } catch (problem) {
      const offline = problem instanceof Refused && problem.status === 0;
      const why = offline ? "Veja se você está com internet." : words(problem);
      setError(`Não deu para sair da conta. ${why}`);
      setBusy(false);
    }
  }

  return (
    <div class="logged-in">
      <p class="note">Você entrou como {name}.</p>
      {!asking && (
        <button type="button" class="danger" ref={start} onClick={async () => setLost(await unsent())}>
          Sair da conta
        </button>
      )}
      {asking && (
        <div
          class="leaving"
          role="alertdialog"
          aria-labelledby="leaving"
          aria-describedby="lost"
          onKeyDown={(event) => event.key === "Escape" && cancel()}
        >
          <h2 id="leaving">Sair da conta?</h2>
          <p id="lost" aria-live="polite">
            {lost === 1 && "1 mensagem ainda não foi enviada e vai se perder. "}
            {lost > 1 && `${lost} mensagens ainda não foram enviadas e vão se perder. `}
            Para entrar de novo neste aparelho, você vai precisar da sua senha.
          </p>
          <div>
            <button type="button" class="main" ref={stay} aria-disabled={busy} onClick={cancel}>
              Cancelar
            </button>
            <button type="button" class="danger" aria-disabled={busy} onClick={leave}>
              {busy ? "Saindo…" : "Sair da conta"}
            </button>
          </div>
          {error && (
            <p class="error" role="alert">
              {error}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function DeviceList() {
  const [found, setFound] = useState<DeviceInfo[]>([]);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);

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
      await load();
      setDone(`Você desconectou ${device.name}.`);
      heading.current?.focus(); // the button that had it is gone
    } catch (problem) {
      setError(words(problem));
    }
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
            {!device.this && (
              <button
                type="button"
                class="danger"
                aria-label={`Desconectar ${device.name}`}
                onClick={() => remove(device)}
              >
                Desconectar
              </button>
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
      setDone("Memória apagada. O nheww não lembra mais disso.");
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
        Memórias
      </h2>
      {notes?.length === 0 ? (
        <p class="note">
          Nada por enquanto. Peça na conversa, como em “nheww, lembra que o mercado é sempre no crédito”.
        </p>
      ) : (
        <p class="note">O que vocês pediram na conversa para o nheww lembrar. Ele leva em conta em tudo o que faz.</p>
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
                <h3 id="forgetting">Apagar esta memória?</h3>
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
    "Ficam para sempre. Se alguém excluir um, dá para restaurar em até 30 dias, ou enquanto der para desfazer a conferência em que ele foi excluído. Depois disso, ele é apagado de vez.",
  ],
  ["Contas e cartões", "Continuam guardados mesmo depois de removidos, com os números que vocês escreveram."],
  [
    "Extratos conferidos",
    "As movimentações ficam para sempre, com o dia, o valor e o texto do banco. O arquivo que vocês enviaram é apagado depois de 6 meses, como os outros.",
  ],
  ["Mensagens", "Ficam para sempre, a não ser que quem escreveu apague."],
  [
    "Fotos e documentos",
    "Ficam por 6 meses a partir do dia do envio, mesmo os comprovantes. Se você precisar por mais tempo, salve uma cópia. Antes disso, só somem se a mensagem for apagada ou, no caso de um comprovante, se o lançamento for apagado de vez. O que o nheww leu neles continua aparecendo na busca.",
  ],
  [
    "Relatórios",
    "O nome e o texto ficam até alguém remover o relatório. O que já chegou continua na conversa, e os testes não ficam guardados.",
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
