// Everything the web app asks of the program. The shapes come from it (api-types.ts).
import type { Devices, LogIn, NewPassword, Person, Problem } from "./api-types";

/** Something that did not work, in words for the person. */
export class Refused extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

export const LOGGED_OUT = "nheww:logged-out";

async function ask(method: string, address: string, body?: unknown): Promise<Response> {
  let answer: Response;
  try {
    answer = await fetch(address, {
      method,
      ...(body === undefined
        ? {}
        : { body: JSON.stringify(body), headers: { "content-type": "application/json" } }),
    });
  } catch {
    throw new Refused("Não consegui falar com o nheww. Verifique a conexão.", 0);
  }
  if (answer.ok) return answer;
  if (answer.status === 401) dispatchEvent(new Event(LOGGED_OUT));
  let error = "O nheww teve um problema. Tente de novo em alguns instantes.";
  try {
    error = ((await answer.json()) as Problem).error;
  } catch {
    // Not from the program itself: the proxy in front, or a failure without words.
  }
  throw new Refused(error, answer.status);
}

const read = async <T>(answer: Promise<Response>) => (await (await answer).json()) as T;

export const me = () => read<Person>(ask("GET", "/api/me"));
export const logIn = (sent: LogIn) => read<Person>(ask("POST", "/api/login", sent));
export const changePassword = (sent: NewPassword) => ask("PUT", "/api/password", sent);
export const devices = () => read<Devices>(ask("GET", "/api/devices"));
export const disconnect = (id: number) => ask("DELETE", `/api/devices/${id}`);

/** What to tell the person about anything that was thrown. */
export function words(problem: unknown): string {
  if (problem instanceof Refused) return problem.message;
  throw problem;
}
