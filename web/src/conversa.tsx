import type { Person } from "./api-types";
import { Title } from "./title";

export function Conversa({ person }: { person: Person }) {
  return (
    <div class="conversa">
      <header>
        <Title>Conversa</Title>
        <a href="#conta" aria-label={`${person.name}, sua conta`}>
          {person.name}
        </a>
      </header>
      <main aria-label="Mensagens">
        <p class="empty">Nenhuma mensagem ainda.</p>
      </main>
    </div>
  );
}
