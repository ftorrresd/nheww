// The atalho: the way in for the files that a person shares from the other apps of an iPhone. What sends them is a
// shortcut that each person builds once in Apple's app Atalhos, with the code that nheww makes here. An iPhone offers
// no web app in its share list. The program is src/nheww/web/atalho.py.
import { useEffect, useRef, useState } from "preact/hooks";
import { atalho, cancelAtalho, makeAtalho, words } from "./api";
import type { AtalhoInfo } from "./api-types";
import { dayAndHour } from "./clock";
import { isApple } from "./install";
import type { Kept } from "./kept";
import { NotifyAtalho } from "./notifications";
import { inTheMiddle } from "./update";

const ADDRESS = `${location.origin}/atalho`; // ADDRESS in web/atalho.py

/** In "Sua conta": on an iPhone or iPad always, and elsewhere while the person has one, to see and turn off. */
export function AtalhoSection({ kept }: { kept: Kept }) {
  const [now, setNow] = useState<AtalhoInfo | null>(); // undefined: not known yet
  const [code, setCode] = useState(""); // the one just made, shown this one time
  const [steps, setSteps] = useState(false); // seen again, without the code
  const [replaced, setReplaced] = useState(false); // there was one before it
  const [asking, setAsking] = useState<"another" | "off">();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const stay = useRef<HTMLButtonElement>(null);
  const another = useRef<HTMLButtonElement>(null);
  const turnOff = useRef<HTMLButtonElement>(null);
  const back = useRef<{ current: HTMLButtonElement | null } | null>(null); // to the button that brought the question, once it is there again

  const load = async () => setNow((await atalho()).atalho);
  useEffect(() => {
    load().catch((problem: unknown) => isApple && setError(words(problem)));
  }, []);
  useEffect(() => {
    if (asking) stay.current?.focus();
    else back.current?.current?.focus();
    back.current = null;
  }, [asking]);
  // The person goes to Atalhos and comes back for the code: the page stays as it is meanwhile.
  useEffect(() => {
    inTheMiddle("atalho", code !== "");
    return () => inTheMiddle("atalho", false);
  }, [code]);

  async function act(what: () => Promise<unknown>, said: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    setDone("");
    try {
      await what();
      setAsking(undefined);
      await load();
      setDone(said);
      heading.current?.focus(); // the button that had it is gone
    } catch (problem) {
      setError(words(problem));
    } finally {
      setBusy(false);
    }
  }
  const make = () =>
    act(async () => {
      const made = await makeAtalho();
      setReplaced(Boolean(now));
      setCode(made.code);
      setSteps(false);
    }, "");
  const off = () =>
    act(async () => {
      await cancelAtalho();
      setCode("");
    }, "Atalho desativado. O código dele não vale mais.");
  const ask = (what: "another" | "off") => () => {
    setError("");
    setDone("");
    setAsking(what);
  };
  function leave() {
    if (busy) return;
    setError("");
    back.current = asking === "off" ? turnOff : another;
    setAsking(undefined);
  }

  if (!isApple && !now && !done) return null;
  return (
    <section class="atalho">
      <h2 ref={heading} tabIndex={-1}>
        Atalho do iPhone
      </h2>
      {isApple && now === null && (
        <p class="note">
          Para enviar um comprovante direto do app do banco, sem abrir o nheww. Você monta o atalho uma vez, no app Atalhos
          do iPhone, e ele passa a aparecer quando você toca em Compartilhar.
        </p>
      )}
      {now && !code && (
        <p>{now.last_used_at ? `Último uso em ${dayAndHour(now.last_used_at)}` : `Criado em ${dayAndHour(now.made_at)}, e ainda não usado`}</p>
      )}
      {code && (
        <>
          <p>
            Monte o atalho agora, seguindo os passos: o código só aparece desta vez. Se precisar parar, é só criar outro
            depois.
          </p>
          {replaced && (
            <p class="note">
              Já tem o atalho montado? Abra-o no app Atalhos e troque só o código, em <strong>Cabeçalhos</strong>.
            </p>
          )}
          <Steps code={code} />
          <p class="note">Não passe este atalho para ninguém: ele tem o seu código, e o que enviarem por ele chega em seu nome.</p>
        </>
      )}
      {now !== undefined && isApple && !code && asking !== "off" && <NotifyAtalho kept={kept} />}
      {now === null && isApple && (
        <button type="button" class="main" aria-disabled={busy} onClick={make}>
          {busy ? "Criando…" : "Criar código"}
        </button>
      )}
      {code && !asking && (
        <button
          type="button"
          class="main"
          onClick={() => {
            setCode("");
            setDone("");
            heading.current?.focus();
          }}
        >
          Já montei o atalho
        </button>
      )}
      {now && !code && !asking && (
        <div class="buttons">
          <button type="button" aria-expanded={steps} onClick={() => setSteps(!steps)}>
            {steps ? "Esconder os passos" : "Ver os passos"}
          </button>
          {isApple && (
            <button type="button" ref={another} onClick={ask("another")}>
              Criar outro código
            </button>
          )}
          <button type="button" class="danger" ref={turnOff} onClick={ask("off")}>
            Desativar atalho
          </button>
        </div>
      )}
      {now && !code && !asking && steps && <Steps />}
      {asking && (
        <div
          class="leaving"
          role="alertdialog"
          aria-labelledby="atalho-asking"
          aria-describedby="atalho-then"
          onKeyDown={(event) => event.key === "Escape" && leave()}
        >
          <h3 id="atalho-asking">{asking === "off" ? "Desativar o atalho?" : "Criar outro código?"}</h3>
          <p id="atalho-then">
            {asking === "off"
              ? "O iPhone não envia mais nada por ele. O que já foi enviado continua na conversa."
              : "O código de agora deixa de valer. Você vai precisar colocar o novo no atalho."}
          </p>
          <div>
            <button type="button" class="main" ref={stay} aria-disabled={busy} onClick={leave}>
              Cancelar
            </button>
            <button type="button" class="danger" aria-disabled={busy} onClick={asking === "off" ? off : make}>
              {asking === "off" ? "Desativar" : "Criar outro"}
            </button>
          </div>
        </div>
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

/** Something to be put in the shortcut, and the button that copies it. */
function Copied({ what, text }: { what: string; text: string }) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  const shown = useRef<HTMLElement>(null);

  async function copy() {
    setFailed(false);
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      getSelection()?.selectAllChildren(shown.current!);
      setFailed(true);
    }
  }

  return (
    <div class="copied">
      <span>
        <strong>{what}</strong>
        <code ref={shown}>{text}</code>
      </span>
      <button type="button" class="quiet" aria-label={`Copiar ${what.toLowerCase()}`} onClick={copy}>
        {copied ? "Copiado" : "Copiar"}
      </button>
      <span role="status" class={failed ? "failed error" : "hidden"}>
        {failed ? "Não deu para copiar. Segure o texto e toque em Copiar." : copied && `${what} copiado.`}
      </span>
    </div>
  );
}

// The names are those of Apple's app in Portuguese, as docs/INSTALAR.md has them: a test compares the two. What
// was not found in Apple's own words is described instead of named. Without `code` they are for whoever has the
// shortcut already: nheww does not know the code any more.
function Steps({ code }: { code?: string }) {
  return (
    <ol class="steps">
      <li>
        Abra o app <strong>Atalhos</strong> e toque em <strong>+</strong>, no alto, à direita. Se aparecer{" "}
        <strong>Descrever um atalho</strong>, não escreva nada ali e siga para as ações.
      </li>
      <li>
        Toque em <strong>Novo Atalho</strong>, no alto, e em <strong>Renomear</strong>. Escreva “Enviar ao nheww” e toque em{" "}
        <strong>OK</strong>.
      </li>
      <li>
        Abra os <strong>Detalhes</strong> do atalho, ligue <strong>Mostrar ao Compartilhar</strong> e toque em{" "}
        <strong>OK</strong>.
      </li>
      <li>
        Uma linha nova aparece no começo. Nela, toque em <strong>Qualquer</strong> e em <strong>Limpar</strong>. Ligue{" "}
        <strong>Imagens</strong>, <strong>PDFs</strong> e <strong>Arquivos</strong> e toque em <strong>OK</strong>.
      </li>
      <li>
        Adicione a ação <strong>Pedir Entrada</strong>, do tipo <strong>Texto</strong>. Na pergunta, escreva “Quer escrever
        algo junto?”.
      </li>
      <li>
        Adicione a ação <strong>Repetir com Cada</strong>. O que se repete tem que ser{" "}
        <strong>Entrada do Atalho</strong>: se for outra coisa, toque nela e troque.
      </li>
      <li>
        Dentro da repetição, adicione a ação <strong>Obter Conteúdo do URL</strong>. No lugar do URL, cole o endereço:
        <Copied what="Endereço" text={ADDRESS} />
      </li>
      <li>
        Nessa mesma ação, toque em <strong>Mostrar Mais</strong>, que pode ser só uma setinha. Em <strong>Método</strong>,
        escolha <strong>POST</strong>.
      </li>
      <li>
        Em <strong>Cabeçalhos</strong>, adicione um. Cole a chave de um lado e o código do outro:
        <Copied what="Chave" text="Authorization" />
        {code ? (
          <Copied what="Código" text={code} />
        ) : (
          <div class="copied">
            <span>
              <strong>Código</strong>Se já está no atalho, deixe como está. Se você ainda não colou, toque em Criar outro código.
            </span>
          </div>
        )}
      </li>
      <li>
        Em <strong>Pedir Corpo</strong>, escolha <strong>Formulário</strong> e adicione dois campos:
        <ul>
          <li>
            um de <strong>Arquivo</strong>, com a chave “arquivo” e o valor <strong>Item de Repetição</strong>;
          </li>
          <li>
            um de <strong>Texto</strong>, com a chave “texto” e, como valor, a resposta de <strong>Pedir Entrada</strong>, que
            pode se chamar <strong>Entrada Fornecida</strong>.
          </li>
        </ul>
      </li>
      <li>
        Depois do fim da repetição, adicione a ação <strong>Mostrar Conteúdo</strong>, com{" "}
        <strong>Resultados de Repetição</strong>. Toque em <strong>OK</strong>.
      </li>
      <li>
        Para testar, compartilhe uma foto e escolha <strong>Enviar ao nheww</strong>. Se o iPhone pedir permissão, toque em{" "}
        <strong>Permitir Sempre</strong>.
      </li>
    </ol>
  );
}
