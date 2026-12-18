// Jarvis's neural view: its senses feed two layers of neurons into the core, the core fires to
// its tools, its memory and its outputs. Every real step from the feed travels the network as
// a glowing pulse (a trigger comes in through a sense, a tool call goes out and back, an answer
// leaves to "Answer", a lesson to "Memory"); the tool in use now stays lit; busy tools grow.
// On mount it replays the last few steps, so the screen is never dead. Reduced motion: no
// pulses, the lit nodes and the trace still show what is happening.
import { useEffect, useMemo, useRef, useState } from "react";
import {
  KIND_LABEL,
  OUTPUTS,
  SENSES,
  routeOf,
  toolHeat,
  type Hop,
  type JState,
  type JStep,
  type Mood,
  type Route,
} from "../jarvis";

type P = { x: number; y: number };
const ZERO: P = { x: 0, y: 0 };
/** Lookups the layout guarantees (strict index checks would call them maybe-missing). */
const at = <T,>(a: readonly T[], i: number): T => a[i] as T;
const pt = (r: Record<string, P>, k: string): P => r[k] ?? ZERO;
interface Layout {
  w: number;
  h: number;
  senses: Record<string, P>;
  h1: P[];
  h2: P[];
  core: P;
  tools: Record<string, P>;
  outs: Record<string, P>;
  label: "side" | "below";
}

function layout(tools: string[], portrait: boolean): Layout {
  if (portrait) {
    const w = 600;
    const cols = 4;
    const rows = Math.max(1, Math.ceil(tools.length / cols));
    const top = 560;
    const h = top + rows * 70 + 20;
    const spread = (n: number, y: number, x0 = 60, x1 = 540) =>
      Array.from({ length: n }, (_, i) => ({ x: x0 + ((x1 - x0) * i) / Math.max(1, n - 1), y }));
    const sx = spread(SENSES.length, 70);
    return {
      w,
      h,
      senses: Object.fromEntries(SENSES.map((s, i) => [s.id, at(sx, i)])) as Record<string, P>,
      h1: spread(7, 190, 50, 550),
      h2: spread(5, 290, 110, 490),
      core: { x: 300, y: 420 },
      tools: Object.fromEntries(tools.map((t, i) => [t, { x: 75 + (i % cols) * 150, y: top + Math.floor(i / cols) * 70 }])),
      outs: { answer: { x: 80, y: 400 }, memory: { x: 80, y: 480 }, changes: { x: 520, y: 400 }, needs: { x: 520, y: 480 } },
      label: "below",
    };
  }
  const w = 1000;
  const cols = 3;
  const rows = Math.max(1, Math.ceil(tools.length / cols));
  const h = Math.max(520, 60 + rows * 64);
  const col = (n: number, x: number, y0: number, y1: number) =>
    Array.from({ length: n }, (_, i) => ({ x, y: y0 + ((y1 - y0) * i) / Math.max(1, n - 1) }));
  const sy = col(SENSES.length, 130, 80, h - 80);
  const step = (h - 90) / rows;
  return {
    w,
    h,
    senses: Object.fromEntries(SENSES.map((s, i) => [s.id, at(sy, i)])) as Record<string, P>,
    h1: col(7, 260, 60, h - 60),
    h2: col(5, 380, 110, h - 110),
    core: { x: 530, y: h / 2 },
    tools: Object.fromEntries(tools.map((t, i) => [t, { x: 690 + (i % cols) * 115, y: 50 + Math.floor(i / cols) * step }])),
    outs: {
      needs: { x: 470, y: 60 },
      changes: { x: 590, y: 60 },
      answer: { x: 470, y: h - 55 },
      memory: { x: 590, y: h - 55 },
    },
    label: "below",
  };
}

const TONE: Record<Route["tone"], string> = {
  sense: "#4fd1ff",
  read: "#4fd1ff",
  safe: "#f5b93d",
  paper: "#3ddc97",
  trade: "#ff9f43",
  propose: "#a78bfa",
  answer: "#ffffff",
  learn: "#c084fc",
  error: "#ff5d6c",
  skip: "#6b7785",
  think: "#4fd1ff",
};

const SLOTS = 14; // pulses on screen at once
const TAIL = 4; // dots per pulse
const HOP_MS = 430;
const REPLAY = 8;

/** A point on the gentle curve between two nodes (t 0..1). */
function curve(a: P, b: P, t: number): P {
  const mx = (a.x + b.x) / 2;
  const my = (a.y + b.y) / 2 - Math.abs(b.x - a.x) * 0.08;
  const u = 1 - t;
  return { x: u * u * a.x + 2 * u * t * mx + t * t * b.x, y: u * u * a.y + 2 * u * t * my + t * t * b.y };
}
function pathD(a: P, b: P): string {
  const mx = (a.x + b.x) / 2;
  const my = (a.y + b.y) / 2 - Math.abs(b.x - a.x) * 0.08;
  return `M${a.x},${a.y} Q${mx},${my} ${b.x},${b.y}`;
}

interface Pulse {
  pts: P[];
  ids: string[];
  t0: number;
  color: string;
  slot: number;
}

function fire(el: Element | null | undefined, big = 1.9, ms = 600) {
  const a = (el as (Element & { animate?: Element["animate"] }) | null)?.animate;
  if (!el || typeof a !== "function") return;
  a.call(el, [{ transform: `scale(${big})`, opacity: 1 }, { transform: "scale(1)", opacity: 0.55 }], { duration: ms, easing: "ease-out" });
}

export function JarvisNeural({ s, steps, mood }: { s: JState | undefined; steps: JStep[]; mood: Mood }) {
  const [portrait, setPortrait] = useState(() => typeof window !== "undefined" && window.matchMedia?.("(max-width: 700px)").matches);
  useEffect(() => {
    const mq = window.matchMedia?.("(max-width: 700px)");
    if (!mq) return;
    const on = () => setPortrait(mq.matches);
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  const tools = useMemo(() => (s?.tools ?? []).map((t) => t.name), [s?.tools]);
  const tier = useMemo(() => Object.fromEntries((s?.tools ?? []).map((t) => [t.name, t])), [s?.tools]);
  const L = useMemo(() => layout(tools, portrait), [tools, portrait]);
  const heat = useMemo(() => toolHeat(steps), [steps]);
  const active = s?.now?.tool && (s.now.state === "reading" || s.now.state === "acting") ? s.now.tool : null;

  const svg = useRef<SVGSVGElement>(null);
  const dots = useRef<(SVGCircleElement | null)[]>([]);
  const pulses = useRef<Pulse[]>([]);
  const queue = useRef<JStep[]>([]);
  const seen = useRef<number | null>(null);
  const reduce = typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

  // new steps join the queue (the first time: the last few, as a replay)
  useEffect(() => {
    if (!steps.length) return;
    const top = at(steps, steps.length - 1).id;
    if (seen.current === null) {
      queue.current.push(...steps.slice(-REPLAY));
    } else {
      queue.current.push(...steps.filter((x) => x.id > (seen.current ?? 0)));
    }
    seen.current = top;
    queue.current = queue.current.slice(-30);
  }, [steps]);

  // the animation loop: start a queued pulse every ~320 ms, move the dots, fire the neurons
  useEffect(() => {
    if (reduce) return;
    let raf = 0;
    let lastSpawn = 0;
    let lastIdle = 0;
    const node = (id: string) => svg.current?.querySelector(`[data-n="${CSS.escape(id)}"]`);
    const resolve = (h: Hop): [P, string] | null => {
      switch (h.kind) {
        case "sense":
          return [pt(L.senses, h.id), `s:${h.id}`];
        case "h1": {
          const i = Math.floor(Math.random() * L.h1.length);
          return [at(L.h1, i), `h1:${i}`];
        }
        case "h2": {
          const i = Math.floor(Math.random() * L.h2.length);
          return [at(L.h2, i), `h2:${i}`];
        }
        case "core":
          return [L.core, "core"];
        case "tool":
          return pt(L.tools, h.name) ? [pt(L.tools, h.name), `t:${h.name}`] : null;
        case "out":
          return [pt(L.outs, h.id), `o:${h.id}`];
      }
    };
    const loop = (now: number) => {
      raf = requestAnimationFrame(loop);
      if (queue.current.length && now - lastSpawn > 320) {
        const free = [...Array(SLOTS).keys()].find((k) => !pulses.current.some((p) => p.slot === k));
        if (free !== undefined) {
          const st = queue.current.shift()!;
          const r = routeOf(st);
          const hops = r.hops.map(resolve).filter((x): x is [P, string] => x !== null);
          lastSpawn = now;
          if (hops.length === 1) {
            fire(node(at(hops, 0)[1]), r.tone === "error" ? 2.4 : 1.6, 900);
            fire(svg.current?.querySelector(".jvn-ripple"), 2.2, 1100);
          } else if (hops.length > 1) {
            pulses.current.push({ pts: hops.map((h) => h[0]), ids: hops.map((h) => h[1]), t0: now, color: TONE[r.tone], slot: free });
            fire(node(at(hops, 0)[1]));
          }
        }
      }
      // idle: neurons flicker, faster while it thinks
      const idleMs = mood === "thinking" || mood === "acting" ? 160 : mood === "off" ? 4000 : 700;
      if (now - lastIdle > idleMs) {
        lastIdle = now;
        const layer = Math.random() < 0.55 ? "h1" : "h2";
        const n = layer === "h1" ? L.h1.length : L.h2.length;
        fire(node(`${layer}:${Math.floor(Math.random() * n)}`), 1.5, 700);
      }
      for (let k = 0; k < SLOTS * TAIL; k++) {
        const el = dots.current[k];
        if (el) el.setAttribute("opacity", "0");
      }
      pulses.current = pulses.current.filter((p) => {
        const hopsN = p.pts.length - 1;
        const total = (now - p.t0) / HOP_MS; // hops travelled
        if (total >= hopsN) {
          fire(node(at(p.ids, p.ids.length - 1)), 2, 800);
          if (at(p.ids, p.ids.length - 1) === "core") fire(svg.current?.querySelector(".jvn-ripple"), 2, 900);
          return false;
        }
        const passed = Math.floor(total);
        const key = `${p.slot}:${passed}`;
        if (passed > 0 && (p as Pulse & { last?: string }).last !== key) {
          (p as Pulse & { last?: string }).last = key;
          fire(node(at(p.ids, passed)));
        }
        for (let j = 0; j < TAIL; j++) {
          const tt = total - j * 0.06;
          if (tt < 0) continue;
          const i = Math.min(hopsN - 1, Math.floor(tt));
          const pt = curve(at(p.pts, i), at(p.pts, i + 1), tt - i);
          const el = dots.current[p.slot * TAIL + j];
          if (!el) continue;
          el.setAttribute("cx", pt.x.toFixed(1));
          el.setAttribute("cy", pt.y.toFixed(1));
          el.setAttribute("fill", p.color);
          el.setAttribute("opacity", String(1 - j / TAIL));
        }
        return true;
      });
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [L, mood, reduce]);

  const trace = steps.slice(-5).reverse();
  const fs = portrait ? 15 : 12;

  return (
    <div className={`jvn jvn-${mood}`} data-testid="jv-neural">
      <svg ref={svg} viewBox={`0 0 ${L.w} ${L.h}`} role="img" aria-label="Jarvis's network: senses, neurons, core, tools, outputs">
        <defs>
          <radialGradient id="jvnCore" cx="50%" cy="45%" r="60%">
            <stop offset="0%" stopColor="#fff" stopOpacity="0.95" />
            <stop offset="40%" stopColor="currentColor" stopOpacity="0.8" />
            <stop offset="100%" stopColor="currentColor" stopOpacity="0.05" />
          </radialGradient>
          <filter id="jvnGlow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="3" result="b" />
            <feMerge>
              <feMergeNode in="b" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* synapses */}
        <g className="jvn-syn">
          {SENSES.flatMap((sn) => L.h1.map((h, i) => <path key={`${sn.id}-${i}`} d={pathD(pt(L.senses, sn.id), h)} />))}
          {L.h1.flatMap((a, i) => L.h2.map((b, j) => <path key={`h-${i}-${j}`} d={pathD(a, b)} />))}
          {L.h2.map((a, i) => (
            <path key={`c-${i}`} d={pathD(a, L.core)} />
          ))}
          {OUTPUTS.map((o) => (
            <path key={o.id} d={pathD(L.core, pt(L.outs, o.id))} className="jvn-out-syn" />
          ))}
        </g>
        <g className="jvn-axons">
          {tools.map((t) => (
            <path key={t} d={pathD(L.core, pt(L.tools, t))} className={`jvn-axon jvn-${tier[t]?.tier ?? "read"} ${active === t ? "on" : ""}`} />
          ))}
        </g>

        {/* senses */}
        {SENSES.map((sn) => {
          const p = pt(L.senses, sn.id);
          return (
            <g key={sn.id} className="jvn-sense">
              <title>{sn.about}</title>
              <circle data-n={`s:${sn.id}`} cx={p.x} cy={p.y} r={portrait ? 11 : 9} className="jvn-node" />
              <text
                x={portrait ? p.x : p.x - 18}
                y={portrait ? p.y - 20 : p.y + 4}
                textAnchor={portrait ? "middle" : "end"}
                fontSize={fs}
              >
                {sn.label}
              </text>
            </g>
          );
        })}

        {/* hidden layers */}
        {L.h1.map((p, i) => (
          <circle key={`h1-${i}`} data-n={`h1:${i}`} cx={p.x} cy={p.y} r={6} className="jvn-neuron" />
        ))}
        {L.h2.map((p, i) => (
          <circle key={`h2-${i}`} data-n={`h2:${i}`} cx={p.x} cy={p.y} r={7} className="jvn-neuron" />
        ))}

        {/* tools */}
        {tools.map((t) => {
          const p = pt(L.tools, t);
          const h = heat[t] ?? 0;
          return (
            <g key={t} className={`jvn-tool jvn-${tier[t]?.tier ?? "read"} ${active === t ? "on" : ""} ${h ? "used" : ""}`}>
              <title>
                {tier[t]?.about ?? t}
                {h ? ` · used ${h}× recently` : ""}
              </title>
              <circle data-n={`t:${t}`} cx={p.x} cy={p.y} r={5 + Math.min(h, 6) * 0.9} className="jvn-node" />
              <text x={p.x} y={p.y + 20} textAnchor="middle" fontSize={fs - 1}>
                {t}
              </text>
            </g>
          );
        })}

        {/* outputs */}
        {OUTPUTS.map((o) => {
          const p = pt(L.outs, o.id);
          const above = !portrait && p.y < L.core.y;
          return (
            <g key={o.id} className={`jvn-outn jvn-o-${o.id}`}>
              <title>{o.about}</title>
              <rect data-n={`o:${o.id}`} x={p.x - 7} y={p.y - 7} width={14} height={14} rx={3} className="jvn-node" />
              <text x={p.x} y={above ? p.y - 14 : p.y + 24} textAnchor="middle" fontSize={fs}>
                {o.label}
              </text>
            </g>
          );
        })}

        {/* core */}
        <g className="jvn-core">
          <circle className="jvn-ripple" cx={L.core.x} cy={L.core.y} r={44} />
          <circle data-n="core" cx={L.core.x} cy={L.core.y} r={36} fill="url(#jvnCore)" filter="url(#jvnGlow)" className="jvn-coreball" />
          <text x={L.core.x} y={L.core.y + 64} textAnchor="middle" fontSize={fs + 1} className="jvn-corelabel">
            JARVIS
          </text>
        </g>

        {/* pulses */}
        <g className="jvn-pulses" filter="url(#jvnGlow)">
          {Array.from({ length: SLOTS * TAIL }, (_, k) => (
            <circle
              key={k}
              ref={(el) => {
                dots.current[k] = el;
              }}
              r={k % TAIL === 0 ? 4.5 : 3.2 - (k % TAIL) * 0.5}
              opacity={0}
            />
          ))}
        </g>
      </svg>

      <div className="jvn-legend small muted">
        <span><i className="jvn-k jvn-k-sense" /> in from a sense</span>
        <span><i className="jvn-k jvn-k-read" /> reads</span>
        <span><i className="jvn-k jvn-k-safe" /> takes risk away</span>
        <span><i className="jvn-k jvn-k-paper" /> paper change</span>
        <span><i className="jvn-k jvn-k-trade" /> its own trade</span>
        <span><i className="jvn-k jvn-k-propose" /> asks you</span>
        <span><i className="jvn-k jvn-k-answer" /> answer</span>
      </div>
      <ol className="jvn-trace" data-testid="jv-neural-trace">
        {trace.map((t) => (
          <li key={t.id} className={`jv-k-${t.kind}`}>
            <span className="jv-kind">{KIND_LABEL[t.kind]}</span> {t.title}
          </li>
        ))}
        {!trace.length && <li className="muted">Nothing yet: the first event wakes it.</li>}
      </ol>
    </div>
  );
}
