import { TEXT_SIZES, setTextSize, useTextSize } from "../textSize";
import { Card } from "./ui";

/** The text size picker, also in the phone's More menu and beside the theme. */
export function TextSizePick({ className, label = "Text size" }: { className?: string; label?: string }) {
  const size = useTextSize();
  return (
    <select className={className} aria-label={label} title="Text size" value={size} onChange={(e) => setTextSize(Number(e.target.value))}>
      {TEXT_SIZES.map(([s, name]) => (
        <option key={s} value={s}>
          Text: {name}
        </option>
      ))}
    </select>
  );
}

/** Settings -> Account: how big the text is on this device. */
export function TextSizeCard() {
  const size = useTextSize();
  return (
    <Card title="Text size">
      <p className="small muted">
        Makes all text bigger, on every screen and on the charts. Kept on this device: the phone and the
        desktop can differ. Or tell Jarvis &quot;bigger text&quot;, &quot;smaller text&quot; or &quot;normal text&quot;.
      </p>
      <div className="row wrap" role="group" aria-label="Text size">
        {TEXT_SIZES.map(([s, name]) => (
          <button key={s} type="button" className={size === s ? "primary" : ""} aria-pressed={size === s} onClick={() => setTextSize(s)}>
            {name}
          </button>
        ))}
      </div>
    </Card>
  );
}
