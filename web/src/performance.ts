/** The panel of figures about a solve: how long it took, and what the solver had to do. */

import { engine as benchmarks } from "../../benchmarks/results.json";
import { cellName, CELLS } from "./board";
import type { Performance, Scanned } from "./engine";
import { make } from "./grid";
import { svg } from "./picture";
import { percent } from "./words";

type Row = [name: string, value: string | number];
type Bar = [name: string, size: number, value?: string];

const count = (n: number) => n.toLocaleString("en");
const many = (n: number, word: string) => `${count(n)} ${word}${n === 1 ? "" : "s"}`;

function duration(ms: number): string {
  if (ms < 0.1) return "under 0.1 ms";
  if (ms < 9.95) return `${ms.toFixed(1)} ms`;
  if (ms < 999.5) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export class PerformancePanel {
  /** With less room than this, all but the main figures are folded away. */
  #wide = matchMedia("(min-width: 64rem)");
  #opened = 0;
  #onclose: (() => void) | null = null;
  #opener: HTMLElement | null = null;

  constructor(readonly element: HTMLElement) {}

  get isOpen() {
    return !this.element.hidden;
  }

  /** Open with nothing in it yet, and give back a way to tell whether it is still wanted. */
  open(onclose: () => void, opener: HTMLElement): () => boolean {
    this.#onclose = onclose;
    this.#opener = opener;
    const bar = make("progress");
    bar.setAttribute("aria-label", "Measuring");
    this.element.replaceChildren(this.#heading("Measuring"), bar);
    this.element.dataset.busy = "";
    this.element.hidden = false;
    const mine = ++this.#opened;
    return () => this.isOpen && mine === this.#opened;
  }

  close() {
    if (!this.isOpen) return;
    const inside = this.element.contains(document.activeElement);
    this.element.hidden = true;
    this.element.replaceChildren();
    this.#onclose?.();
    if (inside && this.#opener?.isConnected) this.#opener.focus();
  }

  /** Show the figures, with those for the picture if there was one. Returns the total time. */
  fill(found: Performance, scan: Scanned | null): string {
    const times = stages(found, scan);
    const total = `${duration(times.reduce((sum, [, ms]) => sum + ms, 0))} in all`;
    const main = [
      section("Time", bars(times.map(([name, ms]) => [name, ms, duration(ms)])), "Timed in this browser."),
      section("The search", rows(search(found))),
    ];
    const more = [
      section("Solving speed", rows(speed(found))),
      section("Search steps, compared", compared(found), "Steps are the same on any device. Times are not."),
      section("Squares filled, move by move", chart(found), found.undone ? "Drops are guesses being undone." : "No guess had to be undone."),
      techniques(found),
      ...(scan ? [section("Reading the picture", rows(reading(scan)))] : []),
    ];
    more[2]!.classList.add("wide");

    const details = make("details", "wide", make("summary", "", "More detail"), make("div", "figures", ...more));
    details.open = this.#wide.matches;
    delete this.element.dataset.busy;
    // Keep the heading, so that focus stays where it is.
    this.element.querySelector(".total")!.textContent = total;
    this.element.querySelector("progress")!.replaceWith(make("div", "figures", ...main, details));
    return total;
  }

  #heading(status: string) {
    const close = make("button", "quiet", "Close");
    close.type = "button";
    close.addEventListener("click", () => {
      close.focus(); // some browsers do not focus a button when it is clicked
      this.close();
    });
    return make("div", "title", make("h2", "", "Performance"), make("p", "total", status), close);
  }
}

function stages({ solve, first, first_nodes, nodes, rate }: Performance, scan: Scanned | null) {
  const times: [name: string, ms: number][] = [];
  if (scan) {
    const { find, cut, read, check } = scan.stages;
    times.push(["Finding the grid", find], ["Cutting out 81 squares", cut], ["Reading the digits", read]);
    if (scan.corrections.length) times.push(["Finding the misread", check]);
  }
  // With no more steps to take, any difference between the two is only noise.
  const proof = nodes > first_nodes ? Math.max(0, solve.typical - first) : 0;
  times.push(["Finding the answer", first], ["Proving it is the only one", proof], ["Rating the difficulty", rate]);
  return times;
}

const search = (found: Performance): Row[] => [
  ["Steps to find the answer", count(found.first_nodes)],
  ["More steps to prove it", count(found.nodes - found.first_nodes)],
  ["Squares filled before guessing", `${found.before} of ${81 - found.given}`],
  ["Guesses", count(found.guesses)],
  ["Guesses undone", count(found.undone)],
  ["Most guesses at once", count(found.most)],
  ["Digits written, with undone ones", count(found.written)],
];

const speed = ({ solve, nodes }: Performance): Row[] => [
  ["Timed over", many(solve.runs, "solve")],
  ["Typical time", duration(solve.typical)],
  ["Fastest", duration(solve.fastest)],
  ["Slowest", duration(solve.slowest)],
  ["Search steps a second", count(Number(((nodes / solve.typical) * 1000).toPrecision(2)))],
];

function reading(scan: Scanned): Row[] {
  const digits = CELLS.filter((cell) => scan.read[cell] !== "0");
  const least = digits.reduce((a, b) => (scan.confidence[b]! < scan.confidence[a]! ? b : a));
  const sure = scan.confidence[least]!;
  return [
    ["Digits read", digits.length],
    ["Read as blank", 81 - digits.length],
    ["Least sure digit", `${cellName(least)}, ${sure > 0.999 ? "over 99.9%" : percent(sure)}`],
    ["Corrected", scan.corrections.length || "none"],
  ];
}

function compared({ nodes }: Performance) {
  const { p50, max } = benchmarks.corpus.nodes;
  const hardest = benchmarks.named.find(({ puzzle, limit }) => puzzle === "hardest" && limit === 2)!;
  const list = bars([
    ["This puzzle", nodes],
    ["A typical puzzle", p50],
    [`Most in ${benchmarks.corpus.puzzles} puzzles`, max],
    ["Built to be very hard", hardest.nodes],
  ]);
  list.classList.add("against");
  return list;
}

function techniques({ techniques, finished }: Performance) {
  const title = "Techniques a person would use";
  const steps = techniques.reduce((sum, [, times]) => sum + times, 0);
  if (!steps) {
    return section(title, null, "None of them gets anywhere on this puzzle, so it takes trial and error from the start.");
  }
  const note = finished
    ? `${many(steps, "step")} in all.`
    : `${many(steps, "step")}, and then they run out. The rest takes trial and error.`;
  const named = techniques.map(([name, times]): Bar => [name[0]!.toUpperCase() + name.slice(1), times]);
  return section(title, bars(named), note);
}

function section(title: string, content: Node | null, note?: string) {
  const parts = [make("h3", "", title)] as Node[];
  if (content) parts.push(content);
  if (note) parts.push(make("p", "small", note));
  return make("section", "", ...parts);
}

const rows = (list: Row[]) =>
  make("dl", "", ...list.map(([name, value]) => make("div", "", make("dt", "", name), make("dd", "", String(value)))));

function bars(list: Bar[]) {
  const most = Math.max(...list.map(([, size]) => size));
  return make(
    "dl",
    "bars",
    ...list.map(([name, size, value = count(size)]) => {
      const bar = make("i");
      bar.style.setProperty("--part", String(most ? size / most : 0));
      return make("div", "", make("dt", "", name), make("dd", "", bar, value));
    }),
  );
}

/** How many squares were filled after each move. Every guess that fails shows as a drop. */
function chart({ curve, given, undone }: Performance) {
  const moves = curve.at(-1)![0];
  const line = `M${curve.map(([move, filled]) => `${move} ${81 - filled}`).join("L")}`;
  const drawing = svg("svg", {
    viewBox: `0 0 ${moves} 81`,
    preserveAspectRatio: "none",
    role: "img",
    "aria-label": `From ${given} squares filled to 81 in ${many(moves, "move")}. Guesses undone: ${count(undone)}`,
  });
  drawing.append(svg("path", { class: "under", d: `${line}V81H0Z` }), svg("path", { class: "line", d: line }));

  const cursor = make("i", "cursor");
  const tip = make("p", "tip");
  const plot = make("div", "plot", drawing, cursor, tip);
  for (const filled of [0, 27, 54, 81]) {
    const tick = make("span", "tick", String(filled));
    tick.style.setProperty("--up", String(filled / 81));
    plot.append(tick);
  }
  cursor.hidden = tip.hidden = true;
  plot.addEventListener("pointermove", (event) => {
    const { left, width } = drawing.getBoundingClientRect();
    const at = ((event.clientX - left) / width) * moves;
    const [move, filled] = curve.reduce((a, b) => (Math.abs(b[0] - at) < Math.abs(a[0] - at) ? b : a));
    cursor.hidden = tip.hidden = false;
    plot.style.setProperty("--at", String(move / moves));
    tip.textContent = `Move ${count(move)}: ${filled} filled`;
  });
  plot.addEventListener("pointerleave", () => (cursor.hidden = tip.hidden = true));
  const ends = make("div", "ends", make("span", "", "Start"), make("span", "", many(moves, "move")));
  return make("div", "chart", plot, ends);
}
