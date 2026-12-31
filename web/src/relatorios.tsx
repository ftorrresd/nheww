// The relatórios of the casa, a place of the menu: what nheww tells in the conversa by itself, every day, week or month.
// Anybody creates, changes, pauses and removes any of them.
//
// When one comes is one thing in the form ("week 0 08:00"), also when two people change it at once.
import type { ComponentChildren } from "preact";
import { useId, useRef, useState } from "preact/hooks";
import { addRelatorio, changeRelatorio, relatorioNow, removeRelatorio, tryRelatorio, unfit, why } from "./api";
import type { RelatorioSaid, Relatorios, RelatorioShown, RelatorioSuggested } from "./api-types";
import { dayOf } from "./clock";
import { changedMeanwhile, Field } from "./field";
import { Frame, Gone, Listed, type OpenedProps, useTyped } from "./form";
import { Icon } from "./icons";
import type { Panel } from "./painel";
import { daySaid } from "./periods";
import { Words } from "./tables";

const LONGEST_NAME = 40; // as in relatorios.py
const LONGEST_TEXT = 1000;

type Every = RelatorioShown["every"];
type When = Pick<RelatorioShown, "every" | "day" | "time">;

const WEEKDAYS = ["domingo", "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado"];
const EVERY: [Every, string][] = [
  ["day", "Todo dia"],
  ["week", "Toda semana"],
  ["month", "Todo mês"],
];
const ABOUT: Record<Every, string> = {
  day: "Conta o que houve no dia anterior",
  week: "Conta o que houve na semana que terminou no último sábado",
  month: "Conta o que houve no mês anterior",
};

/** "às 8:00", "à 1:00" */
function atHour(time: string): string {
  const [hour, minute] = time.split(":");
  return `${Number(hour) === 1 ? "à" : "às"}\u00a0${Number(hour)}:${minute}`;
}

/** "Todo domingo às 8:00" */
export function whenSaid({ every, day, time }: When): string {
  let said = "Todo dia";
  if (every === "week") said = `${day === 0 || day === 6 ? "Todo" : "Toda"} ${WEEKDAYS[day!]}`;
  if (every === "month") said = `Todo dia\u00a0${day === 1 ? "1º" : day}`;
  return `${said} ${atHour(time)}`;
}

const inOne = ({ every, day, time }: When) => `${every} ${day ?? "-"} ${time}`;
function apart(text: string): When {
  const [every, day, time = ""] = text.split(" ");
  return { every: every as Every, day: day === "-" ? null : Number(day), time };
}

const comes = (next: string, today: string) => daySaid(dayOf(next), today); // "hoje", "amanhã", "6 de dezembro"

export function RelatorioList({ panel }: { panel: Panel }) {
  const { seen } = panel.relatorios;
  const [open, setOpen] = useState<number | "new">();
  const [done, setDone] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);

  const show = (which: number | "new") => {
    setDone("");
    setOpen(which);
  };
  const close = () => {
    setOpen(undefined);
    if (document.activeElement === document.body) heading.current?.focus({ preventScroll: true });
  };
  return (
    <>
      <h1 tabIndex={-1} ref={heading}>
        Relatórios
      </h1>
      <p class="note">O que o nheww conta sozinho na conversa, todo dia, toda semana ou todo mês, do jeito que vocês pedirem.</p>
      <p class="done" role="status">
        {done}
      </p>
      {seen ? (
        <>
          <button type="button" class="main" onClick={() => show("new")}>
            Novo relatório
          </button>
          {seen.relatorios.length > 0 ? (
            <ul class="kept-list" aria-label="Relatórios">
              {seen.relatorios.map((one) => (
                <li key={one.id}>
                  <button type="button" onClick={() => show(one.id)}>
                    <span class={`kind${one.paused ? " hollow" : ""}`} data-tint="blue">
                      <Icon of="relatorios" />
                    </span>
                    <b>{one.name}</b>{" "}
                    <span class="note under">
                      {whenSaid(one)}. {one.next ? `Próximo: ${comes(one.next, seen.today)}` : "Pausado"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p class="note none">
              Vocês ainda não têm nenhum. Um exemplo: “Quanto gastamos ontem, por categoria”, todo dia às 8:00.
            </p>
          )}
        </>
      ) : (
        !panel.relatorios.problem && <p class="note">Carregando…</p>
      )}
      {open !== undefined && seen && (
        <RelatorioDialog
          one={open === "new" ? null : seen.relatorios.find(({ id }) => id === open)}
          suggested={seen.suggested}
          onLearn={(latest) => learn(panel, seen, latest)}
          onDone={(list, said) => {
            panel.relatorios.take(list);
            setDone(said);
          }}
          onClose={close}
        />
      )}
    </>
  );
}

/** The form of one that a line of the conversa is about (opening.tsx). */
export function RelatorioOpened({ panel, id, remove, onClose }: OpenedProps) {
  return (
    <Listed all={panel.relatorios} onClose={onClose}>
      {({ seen, close }) => (
        <RelatorioDialog
          one={seen.relatorios.find((one) => one.id === id)}
          suggested={seen.suggested}
          remove={remove}
          onLearn={(latest) => learn(panel, seen, latest)}
          onDone={(list) => panel.relatorios.take(list)}
          onClose={close}
        />
      )}
    </Listed>
  );
}

const learn = (panel: Panel, seen: Relatorios, latest: RelatorioShown) =>
  panel.relatorios.take({
    ...seen,
    relatorios: seen.relatorios.map((one) => (one.id === latest.id ? latest : one)),
  });

interface DialogProps {
  one: RelatorioShown | null | undefined; // as it is now; null: a new one; undefined: it was removed
  suggested: RelatorioSuggested[];
  remove?: boolean; // it opens at the question whether to remove it
  onLearn: (one: RelatorioShown) => void; // somebody changed it meanwhile
  onDone: (list: Relatorios, said: string) => void;
  onClose: () => void;
}

function RelatorioDialog({ one, suggested, remove = false, onLearn, onDone, onClose }: DialogProps) {
  const [removing, setRemoving] = useState(remove);
  const dialog = useRef<HTMLDialogElement>(null);

  const close = () => dialog.current!.close(); // the focus goes back to where it was
  const finish = (list: Relatorios, said: string) => {
    onDone(list, said);
    close();
  };
  let title = one === null ? "Novo relatório" : "Editar relatório";
  if (removing && one) title = `Remover o relatório ${one.name}?`;
  return (
    <Frame {...{ dialog, title, onClose }} step={removing}>
      {one === undefined ? (
        <Gone said="Este relatório não está mais na lista." onClose={close} />
      ) : (
        <>
          {/* It stays, with what was typed, while the person is asked about removing. */}
          <div hidden={removing}>
            <RelatorioForm {...{ one, suggested, onLearn }} onDone={finish} onCancel={close}>
              {one && (
                <div class="actions">
                  <button type="button" class="danger" onClick={() => setRemoving(true)}>
                    Remover
                  </button>
                </div>
              )}
            </RelatorioForm>
          </div>
          {removing && one && (
            <Removing one={one} onLearn={onLearn} onDone={finish} onBack={() => setRemoving(false)} />
          )}
        </>
      )}
    </Frame>
  );
}

interface FormProps extends Omit<DialogProps, "one" | "remove" | "onClose"> {
  one: RelatorioShown | null;
  onCancel: () => void;
  children: ComponentChildren;
}

function RelatorioForm({ one, suggested, onLearn, onDone, onCancel, children }: FormProps) {
  const usual = (every: Every): When => suggested.find((other) => other.every === every)!;
  const values = (of: RelatorioShown | null) => ({
    name: of?.name ?? "",
    text: of?.text ?? "",
    when: inOne(of ?? usual("day")),
    paused: of?.paused ? "yes" : "",
  });
  const [begun] = useState(one); // as it was when the form opened
  const { value, changed, wrong, setWrong, busy, setBusy, form, type, errorOf, settled, theirs } = useTyped("relatorio", values(one), values(begun));
  const name = useRef<HTMLInputElement>(null);
  const id = useId();
  const when = apart(value.when);
  const setWhen = (given: Partial<When>) => type("when")(inOne({ ...when, ...given }));

  async function save(event: Event) {
    event.preventDefault();
    if (busy || !settled()) return;
    if (one && !changed.length) return onCancel();
    if (!value.name.trim()) return setWrong({ field: "name", error: "Dê um nome para o relatório." });
    if (!value.text.trim()) return setWrong({ field: "text", error: "Escreva o que o nheww deve contar." });
    if (!when.time) return setWrong({ field: "time", error: "Escolha a hora." });
    setBusy(true);
    setWrong(undefined);
    const has = (field: (typeof changed)[number]) => changed.includes(field);
    try {
      if (one) {
        const list = await changeRelatorio(one.id, {
          revision: one.revision,
          ...(has("name") && { name: value.name }),
          ...(has("text") && { text: value.text }),
          ...(has("when") && when),
          ...(has("paused") && { paused: value.paused === "yes" }),
        });
        onDone(list, has("paused") ? (value.paused ? "Relatório pausado." : "Relatório ativo de novo.") : "Relatório salvo.");
      } else {
        const list = await addRelatorio({ name: value.name, text: value.text, ...when });
        const made = list.relatorios.reduce((last, other) => (other.id > last.id ? other : last));
        const day = comes(made.next!, list.today);
        onDone(list, `Relatório criado. O primeiro chega ${/^\d/.test(day) ? "no dia " : ""}${day} ${atHour(made.time)}.`);
      }
    } catch (problem) {
      const latest = relatorioNow(problem);
      setBusy(false);
      if (latest) return onLearn(latest);
      setWrong({ field: unfit(problem), error: why(problem) });
    }
  }

  // While it is being saved, what the live feed tells of is most likely that.
  const meanwhile = !busy && one && begun && one.revision !== begun.revision;
  const said = (now: string) => {
    const text = whenSaid(apart(now));
    return text[0]!.toLowerCase() + text.slice(1);
  };
  const is = values(one);
  return (
    <form ref={form} method="post" noValidate onSubmit={save}>
      {meanwhile && (
        <p class="meanwhile" role="alert">
          {changedMeanwhile(one.changed_by, "este relatório")}
        </p>
      )}
      <div class="field">
        <Field
          label="Nome"
          hint="Aparece no começo da mensagem."
          value={value.name}
          onValue={type("name")}
          input={name}
          maxLength={LONGEST_NAME}
          error={errorOf("name")}
          autocomplete="off"
        />
        {theirs("name", "Nome", is.name)}
      </div>
      <fieldset class="scope">
        <legend>Quando chega</legend>
        <div class="ones">
          {EVERY.map(([every, label]) => (
            <label key={every}>
              <input
                type="radio"
                name={`${id}-every`}
                checked={when.every === every}
                onChange={() => setWhen({ every, day: usual(every).day })}
              />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      <div class="when-it-was">
        {when.every !== "day" && (
          <div class="field">
            <label for={`${id}-day`}>{when.every === "week" ? "Dia da semana" : "Dia do mês"}</label>
            <select
              id={`${id}-day`}
              value={when.day ?? undefined}
              aria-invalid={errorOf("day" as "when") ? true : undefined}
              aria-describedby={when.every === "month" && when.day! > 28 ? `${id}-short` : undefined}
              onChange={(event) => setWhen({ day: Number(event.currentTarget.value) })}
            >
              {when.every === "week"
                ? WEEKDAYS.map((day, n) => (
                    <option key={n} value={n}>
                      {day[0]!.toUpperCase() + day.slice(1)}
                    </option>
                  ))
                : Array.from({ length: 31 }, (_, n) => (
                    <option key={n} value={n + 1}>
                      {n + 1}
                    </option>
                  ))}
            </select>
            {when.every === "month" && when.day! > 28 && (
              <p id={`${id}-short`} class="note">
                Nos meses mais curtos, chega no último dia.
              </p>
            )}
          </div>
        )}
        <div class="field">
          <label for={`${id}-time`}>Hora</label>
          <input
            id={`${id}-time`}
            type="time"
            value={when.time}
            aria-invalid={wrong?.field === "time" || undefined}
            aria-describedby={wrong?.field === "time" ? `${id}-no-time` : undefined}
            onInput={(event) => {
              setWrong(undefined);
              setWhen({ time: event.currentTarget.value });
            }}
          />
          {wrong?.field === "time" && (
            <p id={`${id}-no-time`} class="error" role="alert">
              {wrong.error}
            </p>
          )}
        </div>
      </div>
      {theirs("when", "Quando chega", said(is.when))}
      <div class="field">
        <label for={`${id}-text`}>O que contar</label>
        <textarea
          id={`${id}-text`}
          rows={4}
          value={value.text}
          maxLength={LONGEST_TEXT}
          placeholder="Quanto gastamos, por categoria, e qual foi o maior gasto"
          aria-invalid={errorOf("text") ? true : undefined}
          aria-describedby={errorOf("text") ? `${id}-no-text` : `${id}-about`}
          onInput={(event) => type("text")(event.currentTarget.value)}
        />
        {errorOf("text") && (
          <p id={`${id}-no-text`} class="error" role="alert">
            {errorOf("text")}
          </p>
        )}
        <p id={`${id}-about`} class="note">
          {ABOUT[when.every]}, a não ser que você peça outro período.
        </p>
        {theirs("text", "O que contar", `“${is.text}”`)}
      </div>
      <Trying
        text={value.text}
        every={when.every}
        onNothing={() => setWrong({ field: "text", error: "Escreva o que o nheww deve contar." })}
      />
      {one && (
        <div class="scope">
          <label>
            <input
              type="checkbox"
              checked={value.paused === "yes"}
              onChange={(event) => type("paused")(event.currentTarget.checked ? "yes" : "")}
            />
            <span>
              Pausado
              <span class="note">Fica na lista e não chega na conversa.</span>
            </span>
          </label>
          {theirs("paused", "Pausado", is.paused ? "pausado" : "ativo")}
        </div>
      )}
      {wrong && (!wrong.field || wrong.field === "day") && (
        <p class="error" role="alert">
          {wrong.error}
        </p>
      )}
      <div class="buttons">
        <button type="submit" class="main" aria-disabled={busy}>
          {busy ? "Salvando…" : "Salvar"}
        </button>
        <button type="button" onClick={onCancel}>
          Cancelar
        </button>
      </div>
      {children}
    </form>
  );
}

/** What it would say if it came now. Only whoever asks sees it, and it is kept nowhere. */
function Trying({ text, every, onNothing }: { text: string; every: Every; onNothing: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [came, setCame] = useState<RelatorioSaid>();
  async function run() {
    if (busy) return;
    if (!text.trim()) return onNothing();
    setBusy(true);
    setError("");
    setCame(undefined);
    try {
      setCame(await tryRelatorio({ text, every }));
    } catch (problem) {
      setError(why(problem));
    }
    setBusy(false);
  }
  return (
    <div class="trying">
      <button type="button" class="quiet" aria-disabled={busy} onClick={run}>
        {busy ? "Testando…" : came ? "Testar de novo" : "Testar agora"}
      </button>
      <p class="note">O teste aparece só aqui, para você.</p>
      <div role="status">
        {came && (
          <div class="came">
            <Words item={{ ...came, author: null }} />
          </div>
        )}
      </div>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

interface RemovingProps {
  one: RelatorioShown;
  onLearn: (one: RelatorioShown) => void;
  onDone: (list: Relatorios, said: string) => void;
  onBack: () => void;
}

function Removing({ one, onLearn, onDone, onBack }: RemovingProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function remove() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      onDone(await removeRelatorio(one.id, { revision: one.revision }), `Você removeu o relatório ${one.name}.`);
    } catch (problem) {
      const latest = relatorioNow(problem);
      if (latest) onLearn(latest);
      setError(why(problem));
      setBusy(false);
    }
  }
  return (
    <div class="leave">
      <p>Ele não chega mais. O que já chegou continua na conversa. Não dá para desfazer.</p>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <div class="buttons">
        <button type="button" onClick={onBack}>
          Voltar
        </button>
        <button type="button" class="danger" aria-disabled={busy} onClick={remove}>
          Remover
        </button>
      </div>
    </div>
  );
}
