/// <reference lib="webworker" />
/** Runs the chart indicator off the main thread, so the page stays responsive on phones. */
import { computeBayes, type BayesBar, type BayesSettings } from "./bayes";

self.onmessage = (
  e: MessageEvent<{
    id: number;
    bars: BayesBar[];
    settings: BayesSettings;
    bg?: string;
  }>,
) => {
  const { id, bars, settings, bg } = e.data;
  (self as unknown as DedicatedWorkerGlobalScope).postMessage({
    id,
    result: computeBayes(bars, settings, bg),
  });
};
