/** Where things are on a 9x9 board. What the digits mean is left to the Python package. */

export const CELLS = [...Array(81).keys()];
export const BLANK = "0".repeat(81);

export const rowOf = (cell: number) => Math.floor(cell / 9);
export const columnOf = (cell: number) => cell % 9;
export const boxOf = (cell: number) => Math.floor(cell / 27) * 3 + Math.floor((cell % 9) / 3);

export const cellName = (cell: number) => `R${rowOf(cell) + 1}C${columnOf(cell) + 1}`;

/** The cells of `row 9`, `column 2` or `box 6`. */
export function unitCells(kind: string, number: number): number[] {
  const of = kind === "row" ? rowOf : kind === "column" ? columnOf : boxOf;
  return CELLS.filter((cell) => of(cell) === number - 1);
}

export const seeEachOther = (a: number, b: number) =>
  a !== b && (rowOf(a) === rowOf(b) || columnOf(a) === columnOf(b) || boxOf(a) === boxOf(b));

/** `1`, `1 and 2`, or `1, 2 and 3`. */
export function list(items: (string | number)[], word = "and"): string {
  if (items.length < 2) return items.join("");
  return `${items.slice(0, -1).join(", ")} ${word} ${items.at(-1)}`;
}

/** The cells and units named in an explanation, so that they can be highlighted. */
export function mentioned(reason: string): { cells: number[]; units: number[][] } {
  const cells = [...reason.matchAll(/R([1-9])C([1-9])/g)].map(
    ([, row, column]) => (Number(row) - 1) * 9 + Number(column) - 1,
  );
  const units: number[][] = [];
  for (const [, kind, numbers] of reason.matchAll(
    /\b(row|column|box)(?:s|es)? ([1-9](?:(?:, | and )[1-9])*)/g,
  )) {
    for (const number of numbers!.matchAll(/[1-9]/g)) units.push(unitCells(kind!, Number(number[0])));
  }
  return { cells: [...new Set(cells)], units };
}
