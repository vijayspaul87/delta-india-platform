import type { ReactNode } from "react";
import { createPortal } from "react-dom";

/** Draws a pop-up at the end of the page instead of inside the card that opened it. A card with a
 * blurred background (HUD and Aurora themes) shifts and clips anything `position: fixed` in it. */
export const toBody = (node: ReactNode): ReactNode =>
  typeof document === "undefined" ? node : createPortal(node, document.body);
