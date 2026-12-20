// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { requester } from "./pages/Deployments";
import { labelCells, stackTables } from "./stackTables";

function table(html: string): HTMLTableElement {
  const div = document.createElement("div");
  div.innerHTML = html;
  document.body.appendChild(div);
  return div.querySelector("table")!;
}

describe("stacked tables on phones", () => {
  it("labels each cell with its column header, colSpan aware", () => {
    const t = table(
      "<table><thead><tr><th>When</th><th colspan='2'>What</th><th></th></tr></thead>" +
        "<tbody><tr><td>1</td><td>a</td><td>b</td><td><button>Log</button></td></tr>" +
        "<tr><td colspan='4'>No deploys yet</td></tr></tbody></table>",
    );
    labelCells(t);
    const cells = Array.from(t.querySelectorAll("td")).map((c) =>
      c.getAttribute("data-label"),
    );
    expect(cells).toEqual(["When", "What", "What", "", ""]);
  });

  it("stacks only tables wider than their container, and only on phones", () => {
    const wide = table(
      "<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>x</td></tr></tbody></table>",
    );
    const parent = wide.parentElement!;
    Object.defineProperty(wide, "offsetWidth", { value: 600 });
    Object.defineProperty(parent, "clientWidth", { value: 400 });
    stackTables(parent, false);
    expect(wide.classList.contains("stacked")).toBe(false);
    stackTables(parent, true);
    expect(wide.classList.contains("stacked")).toBe(true);
    stackTables(parent, false);
    expect(wide.classList.contains("stacked")).toBe(false);

    const fits = table(
      "<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>x</td></tr></tbody></table>",
    );
    Object.defineProperty(fits, "offsetWidth", { value: 300 });
    Object.defineProperty(fits.parentElement!, "clientWidth", { value: 400 });
    stackTables(fits.parentElement!, true);
    expect(fits.classList.contains("stacked")).toBe(false);
  });

  it("skips tables that opt out", () => {
    const t = table(
      "<table class='no-stack'><thead><tr><th>A</th></tr></thead><tbody><tr><td>x</td></tr></tbody></table>",
    );
    Object.defineProperty(t, "offsetWidth", { value: 600 });
    Object.defineProperty(t.parentElement!, "clientWidth", { value: 400 });
    stackTables(t.parentElement!, true);
    expect(t.classList.contains("stacked")).toBe(false);
  });
});

describe("deploy requester", () => {
  it("shows people, not ids", () => {
    expect(requester("user:vijay")).toBe("vijay");
    expect(requester("mattermost:8weqyqbhffgdjk38989cp7g57h")).toBe(
      "Mattermost",
    );
    expect(requester("server:vijay")).toBe("vijay (terminal)");
  });
});
