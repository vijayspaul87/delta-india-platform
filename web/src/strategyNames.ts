/** How each strategy is called in the app (engine/strategies/registry.py STRATEGY_NAMES). */
export const STRATEGY_NAMES: Record<string, string> = {
  pullback: "Pullback (bot)",
  mtf_trend: "MTF trend",
  ob_bands: "OB bands (uses vj_bayes_ob)",
  ob_zones_7m: "OB zones (3m, trailing)",
  ob_zones_tp: "OB zones (3m, fixed 1:4 target)",
  confluence: "Confluence (30m, 2R)",
  confluence_strong: "Confluence STRONG (2R)",
  confluence_wide: "Confluence with room (4x stop, trailing)",
  missed_near: "Missed: near miss (2R)",
  missed_reversal: "Missed: trend reversal (2R)",
  missed_retest: "Missed: retest (2R)",
  missed_failed: "Missed: false break (2R)",
  frvp_poc: "FRVP POC retest (2R)",
  club_pullback: "Club: confluence after a deep pullback (2R)",
  conviction: "STRONG alerts (2R)",
  smc_15m: "Smart money 15m (2R)",
  smc_60m: "Smart money 1h (2R)",
  autopilot: "Autopilot (paper: BTC, gold)",
  jarvis: "Jarvis (its own paper book)",
};

/** Bots stopped on 2026-12-26: they lost or did not hold in the long tests (registry.py STOPPED). */
export const STOPPED = [
  "mtf_trend", "ob_zones_tp", "confluence", "confluence_strong", "club_pullback", "missed_near",
  "missed_reversal", "missed_retest", "missed_failed", "frvp_poc", "smc_15m", "smc_60m",
  "autopilot", "pullback",
];

/** The idea types paper-traded to measure them (migration 0032): their own leaderboard. */
export const isIdeaStrategy = (name: string) =>
  name.startsWith("missed_") || name.startsWith("confluence") || name === "frvp_poc" ||
  name.startsWith("smc_") || name.startsWith("ai_idea_");

/** Claude's own strategies from the idea desk: ai_idea_<number>. */
export const strategyLabel = (name: string) =>
  STRATEGY_NAMES[name] ?? (name.startsWith("ai_idea_") ? `Claude's idea #${name.slice(8)}` : name);
