import { useNow } from "../hooks";

/** "Thu 17 Dec" and "16:41:46" (24 h) in the device's own time zone. */
export function clockParts(d: Date): { date: string; time: string } {
  const date = d.toLocaleDateString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
  const time = d.toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
  return { date: date.replace(",", ""), time };
}

/** Today's date and the time, ticking every second (top right of the app and full screen). */
export function Clock({ className = "" }: { className?: string }) {
  const now = useNow(1000);
  const { date, time } = clockParts(new Date(now));
  return (
    <span className={`clock ${className}`} data-testid="clock" aria-label="Date and time">
      <span className="clock-date">{date}</span> <span className="clock-time">{time}</span>
    </span>
  );
}
