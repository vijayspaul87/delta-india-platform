// Jarvis's heads-ups on every screen: when it has checked a position you opened by hand, or a
// position of yours has no stop / is near its stop or target, or it says "I'm ready" to go live,
// a card slides in and (with "Read answers aloud" on, the Jarvis screen's switch) it is read out.
// Polls GET /jarvis/heads-up; the browser's own speech, nothing leaves it.
import { useEffect, useRef, useState } from "react";
import { get } from "../api";
import { headsUpSince, type JHeadsUp } from "../jarvis";
import { Link } from "../router";
import { canSpeak, primeSpeech, speak, speakable } from "../voice";

const POLL_MS = 20_000;
const SINCE_KEY = "jv-heard";

export function JarvisHeadsUp() {
  const [shown, setShown] = useState<JHeadsUp | null>(null);
  const since = useRef<string | null>(null);

  useEffect(() => {
    // Chrome speaks only after the page had a tap: prime it on the first one.
    const prime = () => primeSpeech();
    window.addEventListener("pointerdown", prime, { once: true });
    return () => window.removeEventListener("pointerdown", prime);
  }, []);

  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try {
        if (since.current === null) {
          const r = await get<{ now: string }>("/jarvis/heads-up");
          since.current = headsUpSince(localStorage.getItem(SINCE_KEY), r.now);
        }
        const r = await get<{ now: string; items: JHeadsUp[] }>(`/jarvis/heads-up?since=${encodeURIComponent(since.current)}`);
        if (stop) return;
        const last = r.items[r.items.length - 1];
        if (last) {
          since.current = last.ts;
          localStorage.setItem(SINCE_KEY, last.ts);
          setShown(last);
          if (localStorage.getItem("jv-voice") !== "off" && canSpeak()) speak(speakable(`${last.title}. ${last.text}`, 500));
        }
      } catch {
        /* offline or Jarvis not deployed: try again next time */
      }
    };
    void tick();
    const id = window.setInterval(() => void tick(), POLL_MS);
    return () => {
      stop = true;
      window.clearInterval(id);
    };
  }, []);

  if (!shown) return null;
  return (
    <div className="jv-headsup" role="status" data-testid="jv-headsup">
      <div className="jv-headsup-head">
        <b>JARVIS</b>
        <span>{shown.title.replace(/^JARVIS · /, "")}</span>
        <button className="link" aria-label="Close" onClick={() => setShown(null)}>
          ✕
        </button>
      </div>
      <p className="small">{speakable(shown.text, 400)}</p>
      <Link to="/jarvis" className="small" onClick={() => setShown(null)}>
        {shown.proposal ? "Decide on the Jarvis screen" : "Open Jarvis"}
      </Link>
    </div>
  );
}
