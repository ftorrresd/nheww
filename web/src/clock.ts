// The casa's clock. Every day and hour that people see is on it, whatever the clock of the device:
// NHEWW_TIMEZONE, which the program tells the app (`LoggedIn` and `News` in wire.py).
//
// To show a new date:
// - A moment ("2026-12-01T15:00:00Z", or a time of this device): `hourOf`, `dayAndHour`, or `dayOf`,
//   which gives the day of the casa it falls on, as text.
// - A day, which is text ("2026-12-01"), as the program sends it and `dayOf` gives it: periods.ts. A day
//   is never made into a moment to be shown: noon of a far away device is another day in the casa.
// - Which day it is now: `today`.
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

/** The day it is in the casa. */
export const today = () => dayOf(Date.now());

/** The same, for a page that stays open: it renders again when the casa's midnight has passed. */
export function useToday(): string {
  const [, turn] = useState(today);
  useEffect(() => {
    const timer = setInterval(() => turn(today()), 30_000);
    return () => clearInterval(timer);
  }, []);
  return today();
}
