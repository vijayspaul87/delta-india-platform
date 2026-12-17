import { useNow } from "../hooks";

/** "Thu 17 Dec", "4:41:46" and "PM" (12 h) in the device's own time zone. */
export function clockParts(d: Date): { date: string; time: string; ampm: string } {
  const date = d.toLocaleDateString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
  const h = d.getHours();
  const pad = (n: number) => String(n).padStart(2, "0");
  const time = `${h % 12 || 12}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  return { date: date.replace(",", ""), time, ampm: h < 12 ? "AM" : "PM" };
}

/** Today's date and the time, ticking every second (top right of the app and full screen). */
export function Clock({ className = "" }: { className?: string }) {
  const now = useNow(1000);
  const { date, time, ampm } = clockParts(new Date(now));
  return (
    <span className={`clock ${className}`} data-testid="clock" aria-label="Date and time">
      <span className="clock-date">{date}</span>
      <span className="clock-time">
        {time}
        <span className="clock-ampm">{ampm}</span>
      </span>
    </span>
  );
}
