/** Phone layout for wide tables.
 *
 * On a phone, a table wider than its card becomes a list of cards (one per row, each cell as
 * "label  value", the label taken from the column header). Tables that fit stay tables;
 * desktop is untouched (the CSS for `table.stacked` only applies under 640 px).
 * Opt out with class `no-stack` (or the order book / indicator tables).
 */
export const PHONE_QUERY = "(max-width: 640px)";
const SKIP = ".no-stack, .order-book table, .indicator-table table";

/** Column header text for each body / footer cell (colSpan aware). */
export function labelCells(table: HTMLTableElement): void {
  const head = table.tHead?.rows[table.tHead.rows.length - 1];
  if (!head) return;
  const labels: string[] = [];
  for (const th of Array.from(head.cells)) {
    for (let i = 0; i < th.colSpan; i++)
      labels.push((th.textContent ?? "").trim());
  }
  for (const body of [...Array.from(table.tBodies), table.tFoot].filter(
    Boolean,
  )) {
    for (const row of Array.from((body as HTMLTableSectionElement).rows)) {
      let col = 0;
      for (const cell of Array.from(row.cells)) {
        const label =
          cell.colSpan > 1 && row.cells.length === 1 ? "" : (labels[col] ?? "");
        if (cell.getAttribute("data-label") !== label)
          cell.setAttribute("data-label", label);
        col += cell.colSpan;
      }
    }
  }
}

/** True when the table is wider than the space its container gives it. */
export function tooWide(table: HTMLElement): boolean {
  const parent = table.parentElement;
  if (!parent || table.offsetWidth === 0) return false;
  return table.offsetWidth > parent.clientWidth + 1;
}

export function stackTables(
  root: HTMLElement,
  phone: boolean,
  sizes?: ResizeObserver,
): void {
  for (const table of Array.from(
    root.querySelectorAll<HTMLTableElement>("table"),
  )) {
    if (table.matches(SKIP)) continue;
    sizes?.observe(table); // re-check when it grows without a DOM change (fonts, late layout)
    if (!phone) {
      table.classList.remove("stacked");
      continue;
    }
    labelCells(table);
    if (!table.classList.contains("stacked") && tooWide(table))
      table.classList.add("stacked");
  }
}

/** Keep `root`'s tables stacked as content and screen size change. Returns a cleanup. */
export function watchTables(root: HTMLElement): () => void {
  const mq = window.matchMedia(PHONE_QUERY);
  let frame = 0;
  const run = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => stackTables(root, mq.matches, sizes));
  };
  const mo = new MutationObserver(run);
  const sizes =
    typeof ResizeObserver === "undefined" ? undefined : new ResizeObserver(run);
  mo.observe(root, { childList: true, subtree: true, characterData: true });
  mq.addEventListener("change", run);
  run();
  return () => {
    cancelAnimationFrame(frame);
    mo.disconnect();
    sizes?.disconnect();
    mq.removeEventListener("change", run);
  };
}
