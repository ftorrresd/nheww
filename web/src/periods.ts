// Days, months and periods in words. The program says which days a period has; here a day is only
// text to be named, so the time zone of the device has no part in it. The day of a moment, and which
// one today is, come from clock.ts.
import type { PeriodShown } from "./api-types";

const utc = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("pt-BR", { ...options, timeZone: "UTC" });
const month = utc({ month: "long" });
const monthAndYear = utc({ month: "long", year: "numeric" });
const weekday = utc({ weekday: "long" });
const short = utc({ month: "short" });
/** The first of a month is "1º", which the browser does not know. */
const withFirst = (days: Intl.DateTimeFormat) => ({
  format: (date: Date) => days.format(date).replace(/^1 /, "1º "),
});
const day = withFirst(utc({ day: "numeric", month: "long" }));
const dayAndYear = withFirst(utc({ day: "numeric", month: "long", year: "numeric" }));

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
  const joined = new Set(months).size === 2 ? "e" : "a";
  return `${(sameYear(first, last) ? month : monthAndYear).format(date(first))} ${joined} ${end}`;
}

/** "dez" */
export const shortMonth = (text: string) => short.format(date(text)).replace(".", "");

/** "1º de dezembro", with the year when it is not today's. */
export function dayName(text: string, today: string): string {
  return (sameYear(text, today) ? day : dayAndYear).format(date(text));
}

/** A day as people say it: "hoje", "ontem", "amanhã", "sábado" of the last six days, and otherwise its
 * date, with the year when it is another one. It is true on the day it is shown, so it is made
 * again whenever `today` changes, and is never kept nor sent. */
export function daySaid(text: string, today: string): string {
  const days = Math.round((date(text).getTime() - date(today).getTime()) / 86_400_000);
  if (days === 0) return "hoje";
  if (days === -1) return "ontem";
  if (days === 1) return "amanhã";
  if (days < 0 && days >= -6) return weekday.format(date(text)).split("-")[0]!; // "segunda"
  return dayName(text, today);
}

/** "1º de dezembro de 2026" */
export const fullDay = (text: string) => dayAndYear.format(date(text));

/** "01/12/2026", where there is little room */
export const shortDay = (text: string) => text.split("-").reverse().join("/");

/** What a period is called at the top of its page. */
export function periodName({ kind, first, last }: Pick<PeriodShown, "kind" | "first" | "last">, today: string): string {
  if (kind === "year") return first.slice(0, 4);
  if (kind === "month") return sameYear(first, today) ? capital(monthName(first)) : fullMonth(first);
  if (first === last) return dayName(first, today);
  const from = first.slice(0, 7) === last.slice(0, 7) ? `${Number(first.slice(8))}`.replace(/^1$/, "1º") : null;
  const start = from ?? (sameYear(first, last) ? day : dayAndYear).format(date(first));
  return `${start} a ${dayName(last, sameYear(first, last) ? today : "")}`;
}

const sameYear = (one: string, other: string) => one.slice(0, 4) === other.slice(0, 4);
const capital = (text: string) => text[0]!.toUpperCase() + text.slice(1);
