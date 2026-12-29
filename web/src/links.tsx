import type { ComponentChildren } from "preact";

/** An amount never breaks over two lines: nothing comes between "R$" and its figures. */
export const inOnePiece = (text: string) => text.replace(/(R\$) (?=[+\-−]?\d)/g, "$1\u00a0");

const ADDRESS = /\b(?:https?:\/\/|www\.)[^\s<>"]+/gi;

/** What is written after an address and not part of it: "(veja https://a.br/b)." */
function ending(address: string): number {
  let end = address.length;
  for (;;) {
    const last = address[end - 1]!;
    const opened = last === ")" && address.slice(0, end).split("(").length;
    const closed = last === ")" && address.slice(0, end).split(")").length;
    if (/[.,;:!?'*_~»”’…\]}]/.test(last) || (opened && closed && closed > opened)) end--;
    else return end;
  }
}

const SUM = /((?:[+\-−])?R\$\u00a0[+\-−]?\d[\d.]*(?:,\d+)?)/;

/** What nheww writes, with the amounts in bold. */
export const withSums = (parts: ComponentChildren[]): ComponentChildren[] =>
  parts.map((part) =>
    typeof part === "string" ? part.split(SUM).map((one, n) => (n % 2 ? <strong>{one}</strong> : one)) : part,
  );

/** Text as it was typed, with its addresses as links. They open outside the app. */
export function withLinks(text: string): ComponentChildren[] {
  const parts: ComponentChildren[] = [];
  let done = 0;
  for (const found of text.matchAll(ADDRESS)) {
    const address = found[0].slice(0, ending(found[0]));
    const href = /^www/i.test(address) ? `https://${address}` : address;
    if (!URL.canParse(href)) continue;
    parts.push(
      text.slice(done, found.index),
      <a href={href} target="_blank" rel="noopener noreferrer">
        {address}
      </a>,
    );
    done = found.index + address.length;
  }
  return [...parts, text.slice(done)];
}
