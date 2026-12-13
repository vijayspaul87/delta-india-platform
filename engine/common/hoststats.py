"""Host figures readable from any container (no Docker access, no Prometheus needed): the
root filesystem is the host's disk (overlay), /proc/meminfo, /proc/loadavg and /proc/uptime
are not namespaced. Plus the alarm rules used by the Server page and the alerts agent."""

from __future__ import annotations

import os
from datetime import date
from typing import Any

DISK_WARN, DISK_CRIT = 80.0, 85.0
MEM_WARN = 10.0  # % available
RENEWAL_DAYS = (30, 14, 7, 3, 1, 0)


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def disk(path: str = "/") -> dict[str, float]:
    st = os.statvfs(path)
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = total - st.f_bfree * st.f_frsize
    return {
        "total_gb": round(total / 1e9, 1),
        "free_gb": round(free / 1e9, 1),
        "used_pct": round(used / total * 100, 1) if total else 0.0,
    }


def memory(meminfo: str | None = None) -> dict[str, float]:
    vals = {}
    for line in (meminfo if meminfo is not None else _read("/proc/meminfo")).splitlines():
        k, _, rest = line.partition(":")
        if rest.strip():
            vals[k] = int(rest.split()[0]) * 1024  # kB
    total, avail = vals.get("MemTotal", 0), vals.get("MemAvailable", 0)
    return {
        "total_gb": round(total / 1e9, 1),
        "available_gb": round(avail / 1e9, 1),
        "available_pct": round(avail / total * 100, 1) if total else 0.0,
    }


def load() -> dict[str, Any]:
    parts = _read("/proc/loadavg").split()
    cpus = os.cpu_count() or 1
    l1, l5, l15 = (float(x) for x in parts[:3]) if len(parts) >= 3 else (0.0, 0.0, 0.0)
    up = _read("/proc/uptime").split()
    return {
        "cpus": cpus,
        "load1": l1,
        "load5": l5,
        "load15": l15,
        "busy_pct": round(min(l5 / cpus, 9.99) * 100),
        "uptime_days": round(float(up[0]) / 86400, 1) if up else None,
    }


def alarms(
    d: dict[str, float], m: dict[str, float], ld: dict[str, Any], renewal: date | None, today: date
) -> list[dict[str, str]]:
    """What deserves attention: [{level: critical|warning, text}]."""
    out = []
    if d["used_pct"] >= DISK_CRIT:
        out.append(
            {
                "level": "critical",
                "text": f"Disk {d['used_pct']:.0f}% full: free space"
                f" (old candles / backups / docker images) or a bigger disk",
            }
        )
    elif d["used_pct"] >= DISK_WARN:
        out.append({"level": "warning", "text": f"Disk {d['used_pct']:.0f}% full"})
    if m["total_gb"] and m["available_pct"] < MEM_WARN:
        out.append({"level": "warning", "text": f"Only {m['available_pct']:.0f}% memory free"})
    if ld["load5"] > ld["cpus"] * 1.5:
        out.append(
            {"level": "warning", "text": f"CPU busy: load {ld['load5']:.1f} on {ld['cpus']} cores"}
        )
    if renewal is not None:
        left = (renewal - today).days
        if left < 0:
            out.append({"level": "critical", "text": f"Server renewal was due {-left} days ago"})
        elif left <= 7:
            out.append({"level": "critical", "text": f"Server renewal in {left} days ({renewal})"})
        elif left <= 30:
            out.append({"level": "warning", "text": f"Server renewal in {left} days ({renewal})"})
    return out
