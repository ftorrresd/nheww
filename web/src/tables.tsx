// The tables nheww writes. A model lines them up with spaces, and as badly as it counts them, which
// no typeface with letters of different widths can show. Here such lines become a real table,
// whatever number of spaces there is. All of it is shown as text: nothing in it is markup.
import type { ComponentChildren } from "preact";
import type { Item } from "./api-types";
import { inOnePiece, withLinks, withSums } from "./links";

interface Row {
  name: string;
  values: string[];
  after: boolean; // it comes after a rule: a total, mostly
}

interface Table {
  head: Row | null;
  rows: Row[];
  columns: number; // of values
}

type Part = { text: string } | { block: string } | { table: Table };

// What is surely a figure: "R$ 1.234,56", "-R$ 45,00", "1.234,56", "62%", "(62%)".
const FIGURE = String.raw`[+\-−]?(?:R\$|US\$|€)\s?[+\-−]?\d[\d.]*(?:,\d+)?|[+\-−]?\d[\d.]*,\d+|[+\-−]?\d[\d.,]*\s?%`;
// What is one only where a wide gap comes before it: "12", "3x", or a dash for nothing.
const LOOSE = String.raw`[+\-−]?\d[\d.]*x?|(?:R\$ )?[-−–—]`;
// "R$ 300,00 de R$ 500,00", as of a cota, is one: what was used means nothing apart from its limit.
const LAST = new RegExp(String.raw`^(?:(.*?)\s+)?((?:(?:${FIGURE})\s+de\s+)?(?:${FIGURE})|\((?:${FIGURE})\))$`);
const LAST_LOOSE = new RegExp(String.raw`^(.*?)(?:\s{2,}|\t)(${LOOSE})$`);
const RULE = /^[\s\-−–—=_.·+|]{3,}$/;
const GAP = /\s{2,}|\t/;

/** The line with each amount in one piece. A model also lines up the digits after the currency sign
 * ("R$   800,45"), and sets a minus apart: after the sign, or before it at the start of a column. The
 * same is done for notifications (text.py). */
const whole = (line: string) =>
  line
    .replace(/(R\$|US\$|€)\s+(?=[+\-−–—]?\s*\d|[-−–—](?:\s|$))/g, "$1 ")
    .replace(/(R\$|US\$|€) ?([+\-−])\s+(?=\d)/g, "$1 $2")
    .replace(/(\s{2,}|\t)([+\-−]) (?=R\$|US\$|€)/g, "$1$2");

/** A line as a name and the figures at its end. A sign that is set apart ("- R$ 45,00") could be one or
 * only a dash: it stays, with the name. */
function split(line: string, after: boolean): Row {
  let name = whole(line).trim();
  // The way Markdown writes a row
  if (/^\|.*\|$/.test(name)) name = name.slice(1, -1).replaceAll("|", "   ").trim();
  const values: string[] = [];
  for (;;) {
    const found = LAST.exec(name) ?? LAST_LOOSE.exec(name);
    if (!found) break;
    name = found[1] ?? "";
    values.unshift(found[2]!);
  }
  return { name: name.replace(/[\s.·_…]{4,}$/, "").replace(/\s+/g, " "), values, after };
}

const isShare = (value: string) => value.includes("%");

/** The lines as a table, or null when they are something else. */
function tableOf(lines: string[]): Table | null {
  const rows: Row[] = [];
  let head: Row | null = null;
  let after = false;
  const written = lines.filter((line) => line.trim());
  const columns = Math.max(0, ...written.map((line) => split(line, false).values.length));
  if (!columns) return null;
  for (const line of written) {
    if (RULE.test(line) && !/^\s*[-−–—]\s*$/.test(line)) {
      after = rows.length > 0;
      continue;
    }
    const row = split(line, after);
    if (!row.values.length) {
      if (rows.length || head) return null;
      head = headOf(line, columns);
      if (!head) return null;
      continue;
    }
    rows.push(row);
    after = false;
  }
  // A row without some of its figures: each goes where the others have one of its kind.
  const full = rows.find(({ values }) => values.length === columns)!.values.map(isShare);
  for (const row of rows) {
    const placed: string[] = [];
    let rest = row.values;
    for (let n = 0; n < columns; n++) {
      const spare = columns - n > rest.length;
      const fits = rest.length > 0 && (!spare || isShare(rest[0]!) === full[n]);
      placed.push(fits ? rest[0]! : "");
      if (fits) rest = rest.slice(1);
    }
    row.values = placed;
  }
  return { head, rows, columns };
}

/** "Categoria   Outubro   Novembro", over two columns of figures. */
function headOf(line: string, columns: number): Row | null {
  const inside = line.trim().replace(/^\||\|$/g, "").replaceAll("|", "   ").trim();
  for (const cells of [inside.split(GAP), inside.split(/\s+/)]) {
    if (cells.length === columns) cells.unshift("");
    if (cells.length === columns + 1) {
      return { name: cells[0]!, values: cells.slice(1), after: false };
    }
  }
  return null;
}

/** The text of an item, with what is a table in it told apart. */
function partsOf({ text, blocks = [], author }: Pick<Item, "text" | "blocks" | "author">): Part[] {
  if (author) return [{ text }]; // people's messages are as they typed them
  const lines = text.split("\n");
  const parts: Part[] = [];
  let plain: string[] = [];
  const flush = () => {
    if (plain.length) parts.push({ text: plain.join("\n") });
    plain = [];
  };
  for (let n = 0; n < lines.length; n++) {
    const block = blocks.find(({ first }) => first === n);
    let last = block?.last ?? n - 1;
    if (!block) {
      // Without a block, only lines that somebody meant to line up.
      while (last + 1 < lines.length && linedUp(lines[last + 1]!)) last++;
      if (last <= n) {
        plain.push(lines[n]!);
        continue;
      }
    }
    const within = lines.slice(n, last + 1);
    const table = tableOf(within);
    if (table || block) {
      flush();
      parts.push(table ? { table } : { block: within.join("\n") });
    } else plain.push(...within);
    n = last;
  }
  flush();
  return parts;
}

/** It ends in a figure, with a wide gap before it. */
function linedUp(line: string): boolean {
  return /\S(?:\s{2,}|\t)\S/.test(line) && split(line, false).values.length > 0;
}

/** The text of an item on one line, for a quote: the rows of a table are set apart. */
export function inLine(item: Item): string {
  const parts = partsOf(item);
  return parts
    .map((part, n) => {
      if ("text" in part) return part.text;
      if ("block" in part) return part.block;
      const rows = part.table.rows.map(({ name, values }) =>
        [name, ...values].filter(Boolean).join(" "),
      );
      return rows.join("; ") + (n < parts.length - 1 ? "." : "");
    })
    .join("\n");
}

/** The text of an item, as it is shown. */
export function Words({ item }: { item: Pick<Item, "text" | "blocks" | "author"> & Partial<Pick<Item, "titled">> }) {
  const shown: ComponentChildren[] = partsOf(item).map((part, n) => {
    if (item.titled && n === 0 && "text" in part) {
      const [title, ...rest] = part.text.split("\n");
      return [<b class="title">{title}</b>, withSums(withLinks(inOnePiece(rest.join("\n"))))];
    }
    if ("table" in part) return <Figures table={part.table} />;
    if ("block" in part) return <pre>{withLinks(inOnePiece(part.block))}</pre>;
    const said = withLinks(inOnePiece(part.text));
    return item.author ? said : withSums(said);
  });
  return <div class="text">{shown}</div>;
}

/** Pixels a figure takes, about: its digits are all of one width. */
const widthOf = (figure: string) =>
  [...figure].reduce((sum, one) => sum + (/[.,\s]/.test(one) ? 4.7 : one === "%" ? 15 : 10.6), 2);

/** "R$ 300,00 de R$ 500,00" may break after its "de", where a narrow phone has no room for it, and
 * nowhere else. */
function inTwo(value: string): ComponentChildren {
  const [, used, limit] = /^(\S.*\sde)\s+(.+)$/.exec(value) ?? [];
  if (!used) return value;
  return (
    <span class="of">
      <span>{used}</span> <span>{limit}</span>
    </span>
  );
}

const GAP_BETWEEN = 18; // pixels, as in the style sheet
const NAME = 110; // pixels a long name should have beside the figures

/** The widest a row can be on any computer, on a phone and on a narrow phone. One that is wider has its
 * figures under the name there (styles/conversa.css). */
const ROOM: [number, string][] = [
  [490, " always"],
  [350, " on-phones"],
  [285, " on-narrow"],
];

function Figures({ table: { head, rows, columns } }: { table: Table }) {
  const longest = Array.from({ length: columns }, (_, n) =>
    Math.max(...[...(head ? [head] : []), ...rows].map(({ values }) => widthOf(values[n]!))),
  );
  const name = Math.min(NAME, Math.max(...rows.map(({ name }) => widthOf(name))));
  const wide = longest.reduce((sum, one) => sum + GAP_BETWEEN + one, name);
  const look = ROOM.find(([room]) => wide > room)?.[1] ?? "";
  // The roles are said, because a row that is laid out in another way loses its own.
  const cells = ({ values }: Row, role: "cell" | "columnheader") =>
    values.map((value, n) => {
      const Cell = role === "cell" ? "td" : "th";
      return (
        <Cell key={n} role={role} style={{ "--width": `${longest[n]}px` }}>
          {inTwo(value)}
        </Cell>
      );
    });
  return (
    <table class={`figures${look}`} role="table">
      {head && (
        <thead role="rowgroup">
          <tr role="row">
            {head.name ? <th role="columnheader">{head.name}</th> : <td role="cell" />}
            {cells(head, "columnheader")}
          </tr>
        </thead>
      )}
      <tbody role="rowgroup">
        {rows.map((row, n) => (
          <tr key={n} role="row" class={row.after ? "after" : ""}>
            <th role="rowheader">{row.name}</th>
            {cells(row, "cell")}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
