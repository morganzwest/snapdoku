/** Shows the picture that was added, cropped to its puzzle, and where each cell is in it. */

import { columnOf, rowOf } from "./board";
import type { Pixels } from "./engine";

/** Large pictures are shrunk to this first, to save memory. The package shrinks them further. */
const LONGEST_SIDE = 3200;

type Point = [x: number, y: number];

const SVG = "http://www.w3.org/2000/svg";

export class Picture {
  readonly element: SVGSVGElement;
  #image: SVGImageElement;
  #outline: SVGPathElement;
  #cell: SVGPathElement;
  #place: ((x: number, y: number) => Point) | null = null;

  constructor(
    readonly url: string,
    readonly width: number,
    readonly height: number,
  ) {
    this.element = svg("svg", { role: "img", "aria-label": "The picture you added" });
    this.#image = svg("image", { href: url, width: String(width), height: String(height) });
    this.#outline = svg("path", { class: "outline" });
    this.#cell = svg("path", { class: "here" });
    this.element.append(this.#image, this.#outline, this.#cell);
    this.#view(0, 0, width, height);
  }

  /** Crop to the puzzle. The corners are fractions of the picture, clockwise from the puzzle's top left. */
  locate(fractions: Point[]) {
    const corners = fractions.map(([x, y]): Point => [x * this.width, y * this.height]);
    this.#place = fromUnitSquare(corners);
    const xs = corners.map(([x]) => x);
    const ys = corners.map(([, y]) => y);
    const left = Math.min(...xs);
    const top = Math.min(...ys);
    const width = Math.max(...xs) - left;
    const height = Math.max(...ys) - top;
    const margin = 0.03 * Math.max(width, height);
    this.#view(left - margin, top - margin, width + 2 * margin, height + 2 * margin);
    this.element.setAttribute("aria-label", "The picture you added, cropped to its puzzle");

    // Mark the corners found, like the crop marks on a printed page.
    const at = this.#place;
    const mark = (x: number, y: number) => {
      const inward = (v: number) => (v ? v - 0.09 : 0.09);
      return `M${at(inward(x), y)}L${at(x, y)}L${at(x, inward(y))}`;
    };
    this.#outline.setAttribute("d", mark(0, 0) + mark(1, 0) + mark(1, 1) + mark(0, 1));
  }

  point(cell: number | null) {
    if (cell === null || !this.#place) return this.#cell.removeAttribute("d");
    const [row, column] = [rowOf(cell), columnOf(cell)];
    const corners: Point[] = [
      [column, row],
      [column + 1, row],
      [column + 1, row + 1],
      [column, row + 1],
    ];
    const points = corners.map(([x, y]) => this.#place!(x / 9, y / 9));
    this.#cell.setAttribute("d", `M${points.join("L")}Z`);
  }

  #view(x: number, y: number, width: number, height: number) {
    this.element.setAttribute("viewBox", `${x} ${y} ${width} ${height}`);
    this.element.style.aspectRatio = `${width} / ${height}`;
  }
}

export function svg<Tag extends keyof SVGElementTagNameMap>(tag: Tag, attributes: Record<string, string>) {
  const element = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  return element;
}

/** The perspective transform that takes the corners of a unit square to four points. */
function fromUnitSquare(corners: Point[]): (x: number, y: number) => Point {
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = corners as [Point, Point, Point, Point];
  const sx = x0 - x1 + x2 - x3;
  const sy = y0 - y1 + y2 - y3;
  const [dx1, dx2, dy1, dy2] = [x1 - x2, x3 - x2, y1 - y2, y3 - y2];
  const scale = dx1 * dy2 - dx2 * dy1;
  const g = (sx * dy2 - dx2 * sy) / scale;
  const h = (dx1 * sy - sx * dy1) / scale;
  return (x, y) => {
    const w = g * x + h * y + 1;
    return [
      ((x1 - x0 + g * x1) * x + (x3 - x0 + h * x3) * y + x0) / w,
      ((y1 - y0 + g * y1) * x + (y3 - y0 + h * y3) * y + y0) / w,
    ];
  };
}

/** Open any image that the browser can, turned upright. Fails if it is not an image. */
export async function getPixels(file: Blob): Promise<Pixels> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, LONGEST_SIDE / Math.max(bitmap.width, bitmap.height));
  const width = Math.max(1, Math.round(bitmap.width * scale));
  const height = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = Object.assign(document.createElement("canvas"), { width, height });
  const pen = canvas.getContext("2d", { willReadFrequently: true })!;
  pen.fillStyle = "#fff"; // behind any transparent parts
  pen.fillRect(0, 0, width, height);
  pen.drawImage(bitmap, 0, 0, width, height);
  bitmap.close();
  const { data } = pen.getImageData(0, 0, width, height);
  return { data, width, height };
}

export function toPng({ data, width, height }: Pixels): Promise<Blob> {
  const canvas = Object.assign(document.createElement("canvas"), { width, height });
  canvas.getContext("2d")!.putImageData(new ImageData(data, width, height), 0, 0);
  return new Promise((resolve, reject) =>
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("No image was made.")))),
  );
}
