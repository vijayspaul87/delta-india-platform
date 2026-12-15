import { TickMarkType, type Time } from "lightweight-charts";

/** Chart x-axis and crosshair labels in local time (IST on the owner's devices), like Delta's
 * chart: hours on intraday ticks, the date where a new day starts. lightweight-charts shows UTC
 * otherwise. `tz` is for tests. */
const secs = (t: Time): number =>
  typeof t === "number"
    ? t
    : typeof t === "string"
      ? Date.parse(t) / 1000
      : Date.UTC(t.year, t.month - 1, t.day) / 1000;

const fmt = (t: Time, o: Intl.DateTimeFormatOptions, tz?: string) =>
  new Intl.DateTimeFormat("en-GB", { ...o, timeZone: tz }).format(
    secs(t) * 1000,
  );

export function tickLabel(t: Time, type: TickMarkType, tz?: string): string {
  switch (type) {
    case TickMarkType.Year:
      return fmt(t, { year: "numeric" }, tz);
    case TickMarkType.Month:
      return fmt(t, { month: "short" }, tz);
    case TickMarkType.DayOfMonth:
      return fmt(t, { day: "numeric", month: "short" }, tz);
    default:
      return fmt(
        t,
        { hour: "2-digit", minute: "2-digit", hourCycle: "h23" },
        tz,
      );
  }
}

/** Crosshair: "Tue 15 Dec '26 14:35". */
export function crosshairLabel(t: Time, tz?: string): string {
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-GB", {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
      timeZone: tz,
    })
      .formatToParts(secs(t) * 1000)
      .map((x) => [x.type, x.value]),
  );
  return `${p.weekday} ${p.day} ${p.month} '${p.year} ${p.hour}:${p.minute}`;
}
