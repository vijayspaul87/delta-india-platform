/// <reference lib="webworker" />
/** Runs the chart indicator off the main thread, so the page stays responsive on phones. */
import { computeBayes } from "./bayes";
self.onmessage = (e) => {
    const { id, bars, settings, bg } = e.data;
    self.postMessage({
        id,
        result: computeBayes(bars, settings, bg),
    });
};
