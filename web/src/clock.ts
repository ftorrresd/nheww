// The casa's clock. Every day and hour that people see is on it, whatever the clock of the device:
// NHEWW_TIMEZONE, which the program tells the app (`LoggedIn` and `News` in wire.py).
//
// To show a new date:
// - A moment ("2026-12-01T15:00:00Z", or a time of this device): `hourOf`, `dayAndHour`, or `dayOf`,
//   which gives the day of the casa it falls on, as text.
// - A day, which is text ("2026-12-01"), as the program sends it and `dayOf` gives it: periods.ts. A day
//   is never made into a moment to be shown: noon of a far away device is another day in the casa.
// - Which day it is now: `chat.day`. The clock of the device may be wrong, and `today` allows for it.
// Nothing else in the app asks for the hour, the day or the month of a Date, nor formats one:
// tests/test_clock.py looks for whoever does.
import { useEffect, useState } from "preact/hooks";

type Moment = Date | number | string;

const formats = (timeZone?: string) => {
  const format = (options: Intl.DateTimeFormatOptions) =>
    new Intl.DateTimeFormat("pt-BR", { ...options, timeZone });
  return {
    hour: format({ hour: "2-digit", minute: "2-digit" }),
    dayAndHour: format({ dateStyle: "short", timeStyle: "short" }),
    day: format({ year: "numeric", month: "2-digit", day: "2-digit" }),
  };
};

let zone: string | null = null; // not told yet: until then the device's own is all there is
let casa = formats();
let ahead = 0; // how far the program's clock is ahead of this device's, in milliseconds
const LITTLE = 30_000; // what a slow connection may make of it
const watchers = new Set<() => void>();

/** The casa's clock is this one from now on, on every page that is open. */
export function setClock(timezone: string | null) {
  if (!timezone || timezone === zone) return;
  try {
    casa = formats(timezone);
  } catch {
    return; // newer than this browser, which does not know it: the one before stays
  }
  zone = timezone;
  for (const watcher of watchers) watcher();
}

/** The program's clock is so far ahead of this device's, or behind it (below zero). */
export function setAhead(milliseconds: number) {
  if (Math.abs(milliseconds - ahead) < LITTLE) return;
  ahead = milliseconds;
  for (const watcher of watchers) watcher();
}

/** How far that is when the program has just said that it is `now`. */
export const aheadBy = (now: string) => Date.parse(now) - Date.now();

/** When something was, by the program's clock, that was `at` by this device's. */
export const really = (at: number) => at + ahead;

/** Render again, with everything inside, when the casa's clock becomes another one. */
export function useClock() {
  const [, render] = useState(0);
  useEffect(() => {
    const watcher = () => render((n) => n + 1);
    watchers.add(watcher);
    return () => void watchers.delete(watcher);
  }, []);
}

/** "17:15" */
export const hourOf = (moment: Moment) => casa.hour.format(new Date(moment));

/** "01/12/2026, 17:15" */
export const dayAndHour = (moment: Moment) => casa.dayAndHour.format(new Date(moment));

/** The day of the casa a moment falls on: "2026-12-01". */
export function dayOf(moment: Moment): string {
  const parts = casa.day.formatToParts(new Date(moment));
  const part = (type: string) => parts.find((one) => one.type === type)!.value;
  return `${part("year")}-${part("month")}-${part("day")}`;
}

/** The day it is in the casa, as far as this device can tell: by what the program last said, and the time
 * that has passed here since. */
export const today = () => dayOf(really(Date.now()));

/** Render again when the casa's midnight has passed, on a page that stays open. */
export function useMidnight() {
  const [, turn] = useState(today);
  useEffect(() => {
    const timer = setInterval(() => turn(today()), 30_000);
    return () => clearInterval(timer);
  }, []);
}
