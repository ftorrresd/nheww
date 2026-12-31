// What a line of the conversa is about, opened from there: what nheww created or changed because somebody asked for it,
// and what somebody asked it to remove. Each opens the form that it has in its own place, so what can be done to it, what
// goes with it and what is asked first are the same here as there. When it is gone, that form says so.
//
// Another kind of thing gets a row in FORMS, and its form.
import type { JSX } from "preact";
import type { Opens } from "./api-types";
import { CartaoDialog } from "./cartoes";
import { CategoryOpened } from "./categories";
import { ContaDialog } from "./contas";
import { CotaDialog } from "./cotas";
import { FixoOpened } from "./fixos";
import type { OpenedProps } from "./form";
import { MetaDialog } from "./metas";
import type { Panel } from "./painel";
import { useFigures } from "./painel-line";
import { RelatorioOpened } from "./relatorios";

const FORMS: Partial<Record<Opens["of"], { the: string; Form: (props: OpenedProps) => JSX.Element }>> = {
  category: { the: "a categoria", Form: CategoryOpened },
  cota: { the: "a cota", Form: ({ id, ...rest }) => <CotaDialog which={id} {...rest} /> },
  meta: { the: "a meta", Form: ({ id, ...rest }) => <MetaDialog which={id} {...rest} /> },
  fixo: { the: "o fixo", Form: FixoOpened },
  conta: { the: "a conta", Form: ({ id, ...rest }) => <ContaDialog which={id} complete {...rest} /> },
  cartao: { the: "o cartão", Form: ({ id, ...rest }) => <CartaoDialog which={id} complete {...rest} /> },
  relatorio: { the: "o relatório", Form: RelatorioOpened },
};

/** The button under a line. */
export function Opener({ what, onOpen }: { what: Opens; onOpen: (what: Opens) => void }) {
  const form = FORMS[what.of];
  if (!form) return null; // the page is older than the program
  const verb = what.removing ? "Remover" : "Editar";
  return (
    <div class="answers">
      <button type="button" class={what.removing ? "main" : undefined} aria-label={`${verb} ${form.the}`} onClick={() => onOpen(what)}>
        {verb}
      </button>
    </div>
  );
}

/** The form that it opens. */
export function Opened({ panel, what, onClose }: { panel: Panel; what: Opens; onClose: () => void }) {
  useFigures(panel);
  const { Form } = FORMS[what.of]!;
  return <Form panel={panel} id={what.id} remove={what.removing} onClose={onClose} />;
}
