/** What the page says about a result, and which cells it marks. */

import { cellName, CELLS, list } from "./board";
import type { Conflict, Difficulty, Scanned, Solved } from "./engine";
import type { Mark } from "./grid";
import type { Message } from "./print";

export type Marks = Map<number, Mark>;

const MOST_DIFFERENCES = 12;
const MOST_SUSPECTS = 5;

export const LEVELS: Record<Difficulty, string> = {
  easy: "Easy. Every square gives way to simple elimination.",
  medium: "Medium. It needs pairs, or digits locked into a line.",
  hard: "Hard. It needs patterns that span the grid.",
  expert: "Expert. The techniques here run out, so part of it takes trial and error.",
};

const names = (cells: number[], word?: string) => list(cells.map(cellName), word);

export function describeConflicts(conflicts: Conflict[]): { lines: string[]; marks: Marks } {
  // Two digits in the same row and the same box are one mistake, so say it once.
  const byCells = new Map<string, { digit: number; units: string[]; cells: number[] }>();
  for (const { digit, unit, cells } of conflicts) {
    const key = cells.join();
    const same = byCells.get(key) ?? { digit, units: [], cells };
    same.units.push(unit);
    byCells.set(key, same);
  }
  const lines = [...byCells.values()].map(
    ({ digit, units, cells }) =>
      `${digit} appears ${cells.length === 2 ? "twice" : `${cells.length} times`} in ${list(units)}: ${names(cells)}.`,
  );
  const marks: Marks = new Map();
  for (const { digit, unit, cells } of conflicts) {
    for (const cell of cells) marks.set(cell, { type: "clash", say: `clashes: ${digit} repeats in ${unit}` });
  }
  return { lines, marks };
}

/** Explain a puzzle that does not have exactly one answer. */
export function describeProblem(line: string, result: Solved): { message: Message; marks: Marks } {
  const marks: Marks = new Map();
  if (result.status === "invalid") {
    const found = describeConflicts(result.conflicts);
    return {
      message: { title: "Some clues clash", tone: "bad", lines: found.lines },
      marks: found.marks,
    };
  }

  if (result.status === "multiple") {
    const [first, second] = result.solutions as [string, string];
    const differ = CELLS.filter((cell) => first[cell] !== second[cell]);
    for (const cell of differ.slice(0, MOST_DIFFERENCES)) {
      const either = `${first[cell]} or ${second[cell]}`;
      marks.set(cell, {
        type: "differs",
        note: `${first[cell]}/${second[cell]}`,
        say: `could be ${either}`,
      });
    }
    const [cell] = differ as [number, ...number[]];
    const others = differ.slice(1);
    const lines = [
      `${cellName(cell)} could be ${first[cell]} or ${second[cell]}, and ` +
        (others.length <= 5
          ? `${names(others)} would change with it.`
          : `${others.length} other squares would change with it.`),
      "A proper puzzle has one answer, so a clue may be missing.",
    ];
    return { message: { title: "More than one answer fits", tone: "bad", lines }, marks };
  }

  const problem = result.problem!;
  let lines: string[];
  if (problem.kind === "cell") {
    const [cell] = problem.cells as [number];
    marks.set(cell, { type: "clash", note: "×", say: "no digit fits" });
    lines = [`Nothing fits in ${cellName(cell)}: its row, column and box already use all nine digits.`];
  } else if (problem.kind === "digit") {
    for (const blank of problem.cells) {
      marks.set(blank, { type: "clash", note: "×", say: `cannot be ${problem.digit}` });
    }
    lines = [
      `There is nowhere for ${problem.digit} in ${problem.unit}: ` +
        `${names(problem.cells)} cannot take it.`,
    ];
  } else if (problem.cells.length && problem.cells.length <= MOST_SUSPECTS) {
    for (const cell of problem.cells) {
      marks.set(cell, { type: "clash", say: "may be the wrong clue" });
    }
    const wrong = problem.cells.map((cell) => `the ${line[cell]} at ${cellName(cell)}`);
    lines = [`It can be solved without ${list(wrong, "or")}, so check ${wrong.length > 1 ? "those" : "that"} first.`];
  } else if (problem.cells.length) {
    const start = problem.cells.slice(0, MOST_SUSPECTS).map(cellName);
    lines = [
      `No two clues clash, but together they rule out every answer. At least one is wrong or in the wrong place.`,
      `Taking away any one of ${problem.cells.length} clues would fix it, such as ${list(start, "or")}.`,
    ];
  } else {
    lines = [
      "No two clues clash, but together they rule out every answer. More than one clue is wrong.",
    ];
  }
  return { message: { title: "No answer fits these clues", tone: "bad", lines }, marks };
}

export const percent = (chance: number) => `${Math.floor(chance * 100)}%`;

/** Say so if the picture had to be turned. */
export function describeTurn({ turned }: Scanned): string[] {
  if (!turned) return [];
  const way = turned === 180 ? "upside down" : "on its side";
  return [`Your picture is ${way}, so it was turned to read the puzzle.`];
}

/** Say what was changed or is in doubt in a picture, and mark those cells. */
export function describeReading(scan: Scanned): { lines: string[]; marks: Marks } {
  const marks: Marks = new Map();
  const lines: string[] = [];
  const digit = (value: number) => (value ? String(value) : "blank");

  for (const [cell, read, corrected] of scan.corrections) {
    lines.push(`Read ${cellName(cell)} as ${digit(read)}, corrected to ${digit(corrected)}.`);
    marks.set(cell, {
      type: "corrected",
      note: read ? `was ${read}` : "new",
      say: read ? `was ${read}, corrected` : "new, read as blank",
    });
  }

  const doubtful = scan.doubtful.filter((cell) => !marks.has(cell));
  const digits = doubtful.filter((cell) => scan.line[cell] !== "0");
  const blanks = doubtful.filter((cell) => scan.line[cell] === "0");
  for (const cell of doubtful) {
    const sure = `${percent(scan.confidence[cell]!)} sure`;
    marks.set(cell, { type: "doubtful", note: "?", say: `in doubt, ${sure}` });
  }
  if (digits.length) {
    const each = digits.map(
      (cell) => `${cellName(cell)} (read as ${scan.line[cell]}, ${percent(scan.confidence[cell]!)} sure)`,
    );
    lines.push(`Not certain about ${list(each)}. Check ${digits.length > 1 ? "them" : "it"} against your picture.`);
  }
  if (blanks.length) {
    lines.push(`Read ${names(blanks)} as blank, but not with certainty.`);
  }
  return { lines, marks };
}
