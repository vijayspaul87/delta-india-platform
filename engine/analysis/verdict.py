"""A clear BUY / SELL / WAIT call for a trading alert, from what the timeframes say, and how
often each kind of call has worked (graded on candles afterwards).

The call: the idea's side (a signal's buy or sell) checked against the 15m, 1h, 4h and 1d
frames of the trend report (engine/analysis/trend.py: close vs EMA 20 / 50, RSI 14). It stays
BUY / SELL when most frames agree and neither of the big ones (4h, 1d) is against it, and when
the 1h RSI is not stretched the wrong way; otherwise WAIT, with the reason in one line. Rules
only (no AI), so every alert gets one for free; Jarvis reads the record (call_scorecard tool).

The grade: every call is kept (market_calls) with the idea's entry, stop and 2R target and
graded on 1m candles over GRADE_HOURS: target first, stop first, or neither (time). For a WAIT
that is the idea's outcome too: a WAIT whose idea hit the stop was right.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis.trend import Report

GRADE_HOURS = 48
MIN_RECORD = 5  # graded calls before a card shows a track record
BIG = ("4h", "1d")
ICON = {"BUY": "🟢", "SELL": "🔴", "WAIT": "⏸️"}
ARROW = {1: "🟩 ▲ up", -1: "🟥 ▼ down", 0: "⬜ ▬ mixed"}
STARS = {"high": "★★★", "medium": "★★☆", "low": "★☆☆"}


def _ema_pos(close: float, e20: float, e50: float) -> str:
    if close > max(e20, e50):
        return "above"
    if close < min(e20, e50):
        return "below"
    return "between"


def make(report: Report | None, side: str, doubt: str | None = None) -> dict[str, Any] | None:
    """The call for an idea on `side` ("buy" / "sell"), or None without a trend report. `doubt`:
    why this kind of alert is doubted (alert_trust): its call is WAIT whatever the frames say."""
    if report is None or not report.frames:
        return None
    want = 1 if side == "buy" else -1
    word = "BUY" if want > 0 else "SELL"
    frames = []
    agree = against = 0
    big_against = []
    for f in report.frames:
        rsi = None if math.isnan(f.rsi) else round(f.rsi)
        frames.append(
            {"tf": f.tf, "trend": f.trend, "rsi": rsi, "ema": _ema_pos(f.close, f.ema20, f.ema50)}
        )
        if f.trend == want:
            agree += 1
        elif f.trend == -want:
            against += 1
            if f.tf in BIG:
                big_against.append(f.tf)
    n = len(frames)
    h1 = next((f for f in report.frames if f.tf == "1h"), None)
    rsi1 = None if h1 is None or math.isnan(h1.rsi) else h1.rsi
    stretched = rsi1 is not None and (rsi1 >= 70 if want > 0 else rsi1 <= 30)
    why = ""
    if big_against:
        tfs = " and ".join(big_against)
        why = f"the {tfs} trend {'is' if len(big_against) == 1 else 'are'} against it"
    elif agree * 2 <= n:
        why = f"only {agree} of {n} timeframes agree"
    elif stretched:
        why = f"1h RSI {rsi1:.0f}: {'overbought' if want > 0 else 'oversold'}, wait for a" + (
            " pullback" if want > 0 else " bounce"
        )
    elif doubt:
        why = doubt
    call = "WAIT" if why else word
    confidence = (
        "low" if call == "WAIT" else "high" if agree == n else "medium" if agree >= 3 else "low"
    )
    return {
        "call": call,
        "idea_side": side,
        "agree": agree,
        "against": against,
        "frames_n": n,
        "confidence": confidence,
        "why": why,
        "frames": frames,
        "rsi_1h": None if rsi1 is None else round(rsi1),
    }


def title_prefix(v: dict[str, Any]) -> str:
    """'🟢 BUY 4/4 · ' before the alert's own title, so the phone notice says it first."""
    return f"{ICON[v['call']]} {v['call']} {v['agree']}/{v['frames_n']} · "


def card(v: dict[str, Any], record: str = "") -> str:
    """The call and the timeframe table, at the top of the Mattermost card."""
    head = f"### {ICON[v['call']]} **{v['call']}** {ICON[v['call']]}"
    head += f" · {v['agree']} of {v['frames_n']} timeframes agree"
    if v["call"] != "WAIT":
        head += f" · {STARS[v['confidence']]} {v['confidence']} confidence"
    else:
        head += f" (a {v['idea_side'].upper()} idea): {v['why']}"
    tfs = [f["tf"] for f in v["frames"]]
    rows = [
        "| | " + " | ".join(tfs) + " |",
        "|---|" + "---|" * len(tfs),
        "| Trend | " + " | ".join(ARROW[f["trend"]] for f in v["frames"]) + " |",
        "| RSI 14 | "
        + " | ".join("-" if f["rsi"] is None else str(f["rsi"]) for f in v["frames"])
        + " |",
        "| vs EMA 20/50 | " + " | ".join(f["ema"] for f in v["frames"]) + " |",
    ]
    out = [head, "", *rows]
    if record:
        out += ["", f":bar_chart: {record}"]
    return "\n".join(out)


# ---- the record
async def save(pool: Any, source: str, alert_id: str, symbol: str, v: dict[str, Any],
               entry: float, stop: float, target: float, title: str = "",
               review: str | None = None) -> None:  # fmt: skip
    await pool.execute(
        "INSERT INTO market_calls (source, alert_id, symbol, call, idea_side, entry, stop,"
        " target, agree, against, frames, confidence, why, title, review) VALUES ($1, $2, $3, $4,"
        " $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15)"
        " ON CONFLICT (source, alert_id) DO NOTHING",
        source,
        alert_id,
        symbol,
        v["call"],
        v["idea_side"],
        float(entry),
        float(stop),
        float(target),
        v["agree"],
        v["against"],
        v["frames_n"],
        v["confidence"],
        v["why"],
        title,
        review,
    )


def outcome(side: str, stop: float, target: float, bars: list[Any]) -> tuple[str, float | None]:
    """(target / stop / time / no_data, move % in the idea's favour at the end)."""
    out, move, _ = judge(side, stop, target, bars)
    return out, move


def _at(b: Any) -> str:
    ts = b["ts"]
    return f"{ts:%d %b %H:%M} UTC" if isinstance(ts, datetime) else str(ts)


def judge(side: str, stop: float, target: float, bars: list[Any]) -> tuple[
    str, float | None, str
]:  # fmt: skip
    """(outcome, move %, what happened in words) of an idea over its candles."""
    if not bars:
        return "no_data", None, "no candles in the window (the price feed was down)"
    long = side == "buy"
    entry_ref = float(bars[0]["close"])
    for b in bars:
        hi, lo = float(b["high"]), float(b["low"])
        bad = lo <= stop if long else hi >= stop
        hit = hi >= target if long else lo <= target
        if bad:  # both in the same minute: counted as the stop (the order is unknown)
            return "stop", None, f"the stop {stop:,.1f} was hit at {_at(b)}"
        if hit:
            return "target", None, f"the 2R target {target:,.1f} was reached at {_at(b)}"
    last = float(bars[-1]["close"])
    move = (last - entry_ref) / entry_ref * 100 * (1 if long else -1) if entry_ref else None
    mv = None if move is None else round(move, 3)
    words = "" if mv is None else f"; ended {mv:+.2f}% for the idea"
    return "time", mv, f"neither the stop nor 2R within {GRADE_HOURS} h{words}"


def result(r: Any) -> tuple[str, str, str]:
    """(passed / failed / no_result, the message title, the reason) for a graded call."""
    call, out, note = r["call"], r["outcome"], r["note"] or ""
    what = f"{call} {r['symbol']} at {r['entry']:,.1f} ({r['created_at']:%d %b %H:%M} UTC)"
    if out in ("time", "no_data"):
        return "no_result", f"⌛ NO RESULT · {what}", note
    if call == "WAIT":
        right = out == "stop"
        verdict_ = "WAIT was right" if right else "WAIT missed a move"
        icon = "✅" if right else "❌"
        side = r["idea_side"].upper()
        return (
            "passed" if right else "failed",
            f"{icon} {verdict_} · {side} idea {r['symbol']} at {r['entry']:,.1f}",
            f"The {side} idea: {note}."
            + (" Waiting saved a loss." if right else " The call was too cautious this time."),
        )
    ok = out == "target"
    why = f"{note}." + ("" if ok else " " + (r["why"] or "The move went the other way."))
    if not ok and not r["why"]:
        why = f"{note}. The idea failed although {r['agree']} of {r['frames']} timeframes agreed."
    return ("passed" if ok else "failed", f"{'✅ PASSED' if ok else '❌ FAILED'} · {what}", why)


async def grade(pool: Any, now: datetime | None = None) -> list[Any]:
    """Grade the calls whose window is over (or whose levels were reached). Returns the rows
    graded now (with outcome and note), for the result messages."""
    from engine.analysis.marketjournal import _bars

    now = now or datetime.now(UTC)
    rows = await pool.fetch(
        "SELECT * FROM market_calls WHERE outcome IS NULL ORDER BY created_at LIMIT 200"
    )
    done = []
    for r in rows:
        end = min(now, r["created_at"] + timedelta(hours=GRADE_HOURS))
        bars = await _bars(pool, r["symbol"], r["created_at"], end)
        out, move, note = judge(r["idea_side"], r["stop"], r["target"], bars)
        if out in ("time", "no_data") and now < r["created_at"] + timedelta(hours=GRADE_HOURS):
            continue  # still running
        done.append(
            await pool.fetchrow(
                "UPDATE market_calls SET outcome = $2, move_pct = $3, graded_at = $4, note = $5"
                " WHERE id = $1 RETURNING *",
                r["id"],
                out,
                move,
                now,
                note,
            )
        )
    return done


async def scorecard(pool: Any, days: int = 60, symbol: str | None = None) -> list[dict[str, Any]]:
    """Per alert kind and call type (follow = BUY/SELL, wait = WAIT): graded calls, how often the
    idea reached 2R before its stop, and how often it hit the stop."""
    rows = await pool.fetch(
        "SELECT source, CASE WHEN call = 'WAIT' THEN 'wait' ELSE 'follow' END AS kind,"
        " count(*) FILTER (WHERE outcome IN ('target', 'stop', 'time')) AS graded,"
        " count(*) FILTER (WHERE outcome = 'target') AS target,"
        " count(*) FILTER (WHERE outcome = 'stop') AS stop,"
        " count(*) FILTER (WHERE outcome IS NULL) AS open"
        " FROM market_calls WHERE created_at > now() - make_interval(days => $1)"
        " AND ($2::text IS NULL OR symbol = $2) GROUP BY 1, 2 ORDER BY 1, 2",
        days,
        symbol,
    )
    return [dict(r) for r in rows]


def record_line(rows: list[dict[str, Any]], source: str, call: str) -> str:
    """The card's track record for this kind of alert and call, once there are enough."""
    kind = "wait" if call == "WAIT" else "follow"
    r = next((x for x in rows if x["source"] == source and x["kind"] == kind), None)
    if not r or r["graded"] < MIN_RECORD:
        n = r["graded"] if r else 0
        return f"Track record: {n} graded so far (shown from {MIN_RECORD})"
    pct = round(r["target"] / r["graded"] * 100)
    if kind == "follow":
        return (
            f"Track record: {r['target']} of {r['graded']} of these calls reached 2R before the"
            f" stop ({pct}%), {r['stop']} hit the stop"
        )
    return (
        f"Track record: of {r['graded']} WAITs on these, the idea hit the stop {r['stop']} times"
        f" (waiting was right) and reached 2R {r['target']} times"
    )


def scorecard_text(rows: list[dict[str, Any]]) -> str:
    """For Jarvis: one line per alert kind and call type."""
    if not rows:
        return "No graded calls yet (the alerts' BUY / SELL / WAIT calls are graded after 48 h)."
    out = []
    for r in rows:
        g = r["graded"]
        pct = f"{round(r['target'] / g * 100)}% reached 2R" if g else "none graded yet"
        out.append(
            f"{r['source']} {r['kind'].upper()}: {g} graded, {pct}, {r['stop']} stopped,"
            f" {r['open']} open"
        )
    return "\n".join(out)


# ---- learning which kinds of alert to trust (the weekly tune-up, engine/analysis/tuneup.py)
DOUBT_MIN = 20  # graded BUY / SELL calls of a kind before it can be doubted
DOUBT_BELOW = 0.30  # reached 2R less often than this: doubted (2R pays from about 1 in 3)
TRUST_MIN = 10  # graded WAITs of a doubted kind before trusting it again is proposed
TRUST_ABOVE = 0.45  # its ideas reached 2R at least this often while it was doubted


async def doubts(pool: Any) -> dict[str, str]:
    """Alert kinds doubted now -> why (their calls are WAIT)."""
    rows = await pool.fetch("SELECT source, why FROM alert_trust WHERE NOT trusted")
    return {r["source"]: r["why"] for r in rows}


def trust_changes(
    rows: list[dict[str, Any]], since_doubt: dict[str, tuple[int, int]]
) -> list[dict[str, Any]]:
    """Kinds to doubt now (from the scorecard: their FOLLOW calls rarely reach 2R), and doubted
    kinds whose ideas have worked since the doubt (`since_doubt`: kind -> (graded, reached 2R)),
    to propose trusting again."""
    out = []
    for r in rows:
        if r["kind"] != "follow" or r["source"] in since_doubt or r["graded"] < DOUBT_MIN:
            continue
        if r["target"] / r["graded"] < DOUBT_BELOW:
            pct = round(r["target"] / r["graded"] * 100)
            out.append({"source": r["source"], "trusted": False, "why": (
                f"{r['source']} calls reached 2R only {r['target']} of {r['graded']} times"
                f" ({pct}%) lately"
            )})  # fmt: skip
    for src, (graded, target) in since_doubt.items():
        if graded >= TRUST_MIN and target / graded >= TRUST_ABOVE:
            out.append({"source": src, "trusted": True, "why": (
                f"since it was doubted, {target} of {graded} of its ideas reached 2R"
                f" ({round(target / graded * 100)}%)"
            )})  # fmt: skip
    return out


async def since_doubt(pool: Any) -> dict[str, tuple[int, int]]:
    """Doubted kinds -> (graded calls since the doubt, how many of their ideas reached 2R)."""
    rows = await pool.fetch(
        "SELECT t.source, count(m.id) FILTER (WHERE m.outcome IN ('target', 'stop', 'time'))"
        " AS graded, count(m.id) FILTER (WHERE m.outcome = 'target') AS target"
        " FROM alert_trust t LEFT JOIN market_calls m ON m.source = t.source"
        " AND m.created_at > t.updated_at WHERE NOT t.trusted GROUP BY t.source"
    )
    return {r["source"]: (int(r["graded"]), int(r["target"])) for r in rows}
