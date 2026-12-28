// Days, months and periods in words. The program says which days a period has; here a day is only
// text to be named, so the time zone of the device has no part in it.
import type { PeriodShown } from "./api-types";

const utc = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("pt-BR", { ...options, timeZone: "UTC" });
const month = utc({ month: "long" });
const monthAndYear = utc({ month: "long", year: "numeric" });
const short = utc({ month: "short" });
const day = utc({ day: "numeric", month: "long" });
const dayAndYear = utc({ day: "numeric", month: "long", year: "numeric" });

/** "2026-12" or "2026-12-01" */
const date = (text: string) => new Date(`${text.length === 7 ? `${text}-01` : text}T00:00Z`);

/** "dezembro" */
export const monthName = (text: string) => month.format(date(text));

/** "Dezembro de 2026" */
export const fullMonth = (text: string) => capital(monthAndYear.format(date(text)));

/** "novembro de 2026", "agosto a novembro de 2026", of months in order; "" of none. */
export function monthsBetween(months: string[]): string {
  const [first, last] = [months[0], months.at(-1)];
  if (!first || !last) return "";
  const end = monthAndYear.format(date(last));
  if (first === last) return end;
  return `${(sameYear(first, last) ? month : monthAndYear).format(date(first))} a ${end}`;
}

/** "dez" */
export const shortMonth = (text: string) => short.format(date(text)).replace(".", "");

/** "1 de dezembro", with the year when it is not today's. */
export function dayName(text: string, today: string): string {
  return (sameYear(text, today) ? day : dayAndYear).format(date(text));
}

/** What a period is called at the top of its page. */
export function periodName({ kind, first, last }: PeriodShown, today: string): string {
  if (kind === "year") return first.slice(0, 4);
  if (kind === "month") return sameYear(first, today) ? capital(monthName(first)) : fullMonth(first);
  if (first === last) return dayName(first, today);
  const from = first.slice(0, 7) === last.slice(0, 7) ? String(Number(first.slice(8))) : null;
  const start = from ?? (sameYear(first, last) ? day : dayAndYear).format(date(first));
  return `${start} a ${dayName(last, sameYear(first, last) ? today : "")}`;
}

const sameYear = (one: string, other: string) => one.slice(0, 4) === other.slice(0, 4);
const capital = (text: string) => text[0]!.toUpperCase() + text.slice(1);
