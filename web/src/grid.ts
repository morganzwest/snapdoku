/** Draws the board and handles moving around it. It knows nothing about solving. */

import { boxOf, CELLS, cellName, columnOf, rowOf } from "./board";

export type Kind = "clue" | "answer" | "solver";
export type MarkType = "clash" | "corrected" | "wrong" | "doubtful" | "differs" | "guess";

export interface Mark {
  type: MarkType;
  /** Shown small in the corner, so that colour is never the only sign. */
  note?: string;
  /** Read out after the digit. */
  say: string;
}

export interface CellView {
  digit: number;
  kind: Kind;
  mark?: Mark;
  /** Highlighted: part of the unit in question, a cell named in the step, or its target. */
  light?: "unit" | "cell" | "target" | "same";
  /** The digits that could go here, and those that this step rules out. */
  candidates?: { digit: number; out: boolean }[];
}

const KIND_NAMES: Record<Kind, string> = { clue: "clue", answer: "answer", solver: "answer" };

export class Grid {
  readonly cells: HTMLElement[];
  selected = 0;
  onselect: (cell: number) => void = () => {};
  onkey: (key: "digit" | "blank" | "back" | "solve", digit: number) => void = () => {};

  constructor(readonly element: HTMLElement) {
    this.cells = CELLS.map((cell) => {
      const div = document.createElement("div");
      div.setAttribute("role", "gridcell");
      div.dataset.cell = String(cell);
      div.dataset.row = String(rowOf(cell));
      div.dataset.column = String(columnOf(cell));
      div.style.setProperty("--at", String(rowOf(cell) + columnOf(cell))); // for the animation
      if (boxOf(cell) % 2 === 0) div.classList.add("band");
      div.tabIndex = cell ? -1 : 0;
      return div;
    });
    for (let row = 0; row < 9; row++) {
      const line = document.createElement("div");
      line.setAttribute("role", "row");
      line.append(...this.cells.slice(row * 9, row * 9 + 9));
      element.append(line);
    }
    element.addEventListener("focusin", (event) => {
      const cell = (event.target as HTMLElement).dataset.cell;
      if (cell) this.#mark(Number(cell));
    });
    element.addEventListener("keydown", (event) => this.#press(event));
    this.#mark(0);
  }

  select(cell: number, focus = true) {
    if (focus) this.cells[cell]!.focus();
    this.#mark(cell);
  }

  #mark(cell: number) {
    this.cells[this.selected]!.tabIndex = -1;
    this.cells[this.selected]!.removeAttribute("aria-selected");
    this.selected = cell;
    this.cells[cell]!.tabIndex = 0;
    this.cells[cell]!.setAttribute("aria-selected", "true");
    this.onselect(cell);
  }

  /** Point at a cell from elsewhere on the page, or at none. */
  point(cell: number | null) {
    this.element.querySelector(".pointed")?.classList.remove("pointed");
    if (cell !== null) this.cells[cell]!.classList.add("pointed");
  }

  #press(event: KeyboardEvent) {
    if (event.ctrlKey && (event.key === "Home" || event.key === "End")) {
      this.select(event.key === "Home" ? 0 : 80);
    } else if (event.ctrlKey || event.metaKey || event.altKey) {
      return;
    } else if (/^[1-9]$/.test(event.key)) {
      this.onkey("digit", Number(event.key));
    } else {
      const row = rowOf(this.selected);
      const column = columnOf(this.selected);
      const go = (r: number, c: number) => this.select(((r + 9) % 9) * 9 + ((c + 9) % 9));
      switch (event.key) {
        case "ArrowUp":
          go(row - 1, column);
          break;
        case "ArrowDown":
          go(row + 1, column);
          break;
        case "ArrowLeft":
          go(row, column - 1);
          break;
        case "ArrowRight":
          go(row, column + 1);
          break;
        case "Home":
          go(row, 0);
          break;
        case "End":
          go(row, 8);
          break;
        case "0":
        case ".":
        case " ":
          this.onkey("blank", 0);
          break;
        case "Backspace":
        case "Delete":
          this.onkey("back", 0);
          break;
        case "Enter":
          this.onkey("solve", 0);
          break;
        default:
          return;
      }
    }
    event.preventDefault();
  }

  render(views: CellView[]) {
    views.forEach((view, cell) => {
      const element = this.cells[cell]!;
      const { digit, kind, mark, light, candidates } = view;
      element.className = [
        boxOf(cell) % 2 === 0 ? "band" : "",
        digit ? kind : "",
        mark ? `marked ${mark.type}` : "",
        light ? `lit-${light}` : "",
        element.classList.contains("pointed") ? "pointed" : "",
      ]
        .filter(Boolean)
        .join(" ");

      const parts: HTMLElement[] = [];
      if (digit) parts.push(make("span", "digit", String(digit)));
      else if (candidates) {
        const box = make("span", "candidates");
        for (const { digit, out } of candidates) {
          const small = make(out ? "s" : "span", "", String(digit));
          small.style.gridArea = `${Math.ceil(digit / 3)} / ${((digit - 1) % 3) + 1}`;
          box.append(small, " ");
        }
        parts.push(box);
      }
      if (mark?.note) parts.push(make("span", "note", ` ${mark.note}`));
      // The name below says all of this in words.
      for (const part of parts) part.setAttribute("aria-hidden", "true");
      element.replaceChildren(...parts);

      let label = `${cellName(cell)}, ${digit ? `${KIND_NAMES[kind]} ${digit}` : "blank"}`;
      if (!digit && candidates) label += `, could be ${candidates.map(({ digit }) => digit).join(" ")}`;
      if (mark) label += `, ${mark.say}`;
      if (light === "target") label += ", this step";
      else if (light === "cell") label += ", used in this step";
      const out = candidates?.filter((candidate) => candidate.out).map(({ digit }) => digit);
      if (out?.length) label += `, not ${out.join(" or ")}`;
      element.setAttribute("aria-label", label);
    });
  }
}

export function make<Tag extends keyof HTMLElementTagNameMap>(
  tag: Tag,
  className = "",
  ...content: (Node | string)[]
): HTMLElementTagNameMap[Tag] {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...content);
  return element;
}
