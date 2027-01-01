/** The message panel, and the live region that reads it out. */

import { CELLS, cellName } from "./board";
import { make } from "./grid";

export interface Action {
  label: string;
  run(button: HTMLButtonElement): void;
  main?: boolean;
  /** The id of something that this opens and closes. */
  controls?: string;
}

export interface Message {
  title: string;
  tone?: "plain" | "good" | "bad" | "busy";
  /** Paragraphs. Cell names in them, such as R4C7, become buttons that go to the cell. */
  lines?: string[];
  actions?: Action[];
  /** From 0 to 1, or null when there is no telling. */
  progress?: number | null;
}

export class Printer {
  onselect: (cell: number) => void = () => {};
  onpoint: (cell: number | null) => void = () => {};
  onshow: () => void = () => {};
  #live = document.querySelector<HTMLElement>("#live")!;
  #bar: HTMLProgressElement | null = null;

  constructor(readonly element: HTMLElement) {}

  show(message: Message) {
    this.onshow();
    const { title, tone = "plain", lines = [], actions = [], progress } = message;
    this.element.dataset.tone = tone;
    const parts: Node[] = [make("h2", "", title)];
    this.#bar = null;
    if (progress !== undefined) {
      this.#bar = make("progress");
      this.#bar.setAttribute("aria-label", title);
      parts.push(this.#bar);
    }
    for (const line of lines) parts.push(this.text(line));
    if (actions.length) {
      const row = make("div", "row");
      for (const { label, run, main, controls } of actions) {
        const button = make("button", main ? "strong" : "", label);
        button.type = "button";
        if (controls) {
          button.setAttribute("aria-controls", controls);
          button.setAttribute("aria-expanded", "false");
        }
        button.addEventListener("click", () => run(button));
        row.append(button);
      }
      parts.push(row);
    }
    this.element.replaceChildren(...parts);
    if (progress !== undefined) this.progress(progress);
    this.say([title, ...lines].join(". ").replaceAll(/([.?!])\. /g, "$1 "));
  }

  /** Whether the message on show is about work that is still going on. */
  get busy() {
    return this.element.dataset.tone === "busy";
  }

  progress(value: number | null, note?: string) {
    if (!this.#bar) return;
    if (value === null) this.#bar.removeAttribute("value");
    else this.#bar.value = value;
    if (note !== undefined) {
      const line = this.element.querySelector("p.count") ?? make("p", "count");
      line.textContent = note;
      this.#bar.after(line);
    }
  }

  say(text: string) {
    if (this.#live.textContent !== text) this.#live.textContent = text;
  }

  text(line: string): HTMLParagraphElement {
    const paragraph = make("p");
    for (const part of line.split(/(R[1-9]C[1-9])/)) {
      const cell = CELLS.find((cell) => cellName(cell) === part);
      if (cell === undefined) {
        paragraph.append(part);
        continue;
      }
      const button = make("button", "code", part);
      button.type = "button";
      button.addEventListener("click", () => this.onselect(cell));
      button.addEventListener("pointerenter", () => this.onpoint(cell));
      button.addEventListener("pointerleave", () => this.onpoint(null));
      paragraph.append(button);
    }
    return paragraph;
  }
}
