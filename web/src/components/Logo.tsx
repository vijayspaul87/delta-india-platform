import { BASE } from "../router";
// TradeArena logo: an "A" drawn as a rising chart, candles for its crossbar, over arena tiers.
export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 512 512"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id="ta-g" x1="0" y1="1" x2="1" y2="0">
          <stop offset="0" stopColor="#2ec4a0" />
          <stop offset="1" stopColor="#5b8cff" />
        </linearGradient>
        <radialGradient id="ta-bg" cx="0.5" cy="0.35" r="0.75">
          <stop offset="0" stopColor="#1b2633" />
          <stop offset="1" stopColor="#0b1016" />
        </radialGradient>
      </defs>
      <rect width="512" height="512" rx="112" fill="url(#ta-bg)" />
      <path
        d="M84 398 Q256 452 428 398"
        fill="none"
        stroke="#3a5068"
        strokeWidth="18"
        strokeLinecap="round"
      />
      <path
        d="M120 432 Q256 474 392 432"
        fill="none"
        stroke="#2a3b4e"
        strokeWidth="14"
        strokeLinecap="round"
      />
      <path
        d="M132 372 L256 104 L380 372"
        fill="none"
        stroke="url(#ta-g)"
        strokeWidth="50"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <line
        x1="208"
        y1="262"
        x2="208"
        y2="330"
        stroke="#ff5f6d"
        strokeWidth="8"
        strokeLinecap="round"
      />
      <rect x="194" y="278" width="28" height="40" rx="5" fill="#ff5f6d" />
      <line
        x1="256"
        y1="236"
        x2="256"
        y2="318"
        stroke="#2ec4a0"
        strokeWidth="8"
        strokeLinecap="round"
      />
      <rect x="242" y="250" width="28" height="52" rx="5" fill="#2ec4a0" />
      <line
        x1="304"
        y1="214"
        x2="304"
        y2="300"
        stroke="#2ec4a0"
        strokeWidth="8"
        strokeLinecap="round"
      />
      <rect x="290" y="226" width="28" height="58" rx="5" fill="#2ec4a0" />
    </svg>
  );
}

export function Wordmark() {
  return (
    <span className="wordmark">
      Trade<span className="wordmark-accent">Arena</span>
    </span>
  );
}

/** The logo and name for pages in a window of their own (full-screen chart, multi-chart):
 * a link home to the dashboard, as on most websites. */
export function WindowBrand() {
  return (
    <a
      className="window-brand"
      href={`${BASE}/`}
      aria-label="TradeArena home"
      title="Home: the dashboard"
    >
      <LogoMark size={24} />
      <span className="window-brand-name">
        <Wordmark />
      </span>
    </a>
  );
}
