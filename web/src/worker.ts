/** Runs Python. Everything stays in this browser: the only requests are downloads of code. */

import wheelUrl from "../.cache/snapdoku.whl?url";
import bridge from "./bridge.py?raw";
import type { Difficulty, Part, Reply, Request } from "./engine";

const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
// The size of each part once decompressed, to show progress. The solver is a 6 MB download and the
// reader is 15 MB. It does no harm if a new version makes these slightly out.
const EXPECTED: Record<Part, number> = { solver: 13_570_000, reader: 14_630_000 };
const READER_PACKAGES = ["numpy", "pillow", "opencv-python"];

/** Large pictures are shrunk to this first, to save memory. The package shrinks them further. */
const LONGEST_SIDE = 3200;
const MOST_ATTEMPTS = 300;

interface Python {
  loadPackage(names: string[], options: object): Promise<{ name: string }[]>;
  unpackArchive(archive: ArrayBuffer, format: string): void;
  runPython(code: string): unknown;
  globals: { get(name: string): never };
}
interface Bytes {
  toJs(): Uint8Array<ArrayBuffer>;
  destroy(): void;
}

const send = (reply: Reply) => self.postMessage(reply);

let loading: Part | null = "solver";
let done = 0;
let lastTold = 0;

// Pyodide does its own downloading, so count the bytes on their way through `fetch`.
const plainFetch = self.fetch.bind(self);
self.fetch = async (input, init) => {
  const response = await plainFetch(input, init);
  if (!response.ok || !response.body) return response;
  const count = new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, controller) {
      done += chunk.length;
      report();
      controller.enqueue(chunk);
    },
  });
  return new Response(response.body.pipeThrough(count), {
    status: response.status,
    headers: response.headers,
  });
};

function report() {
  const now = performance.now();
  if (!loading || now - lastTold < 50) return;
  lastTold = now;
  send({ loading, done: Math.min(done, EXPECTED[loading]), total: EXPECTED[loading] });
}

async function download(url: string): Promise<ArrayBuffer> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} gave ${response.status}`);
  return response.arrayBuffer();
}

async function startPython(): Promise<Python> {
  const [{ loadPyodide }, wheel] = await Promise.all([
    import(/* @vite-ignore */ `${PYODIDE}pyodide.mjs`),
    download(wheelUrl),
  ]);
  const python: Python = await loadPyodide({ indexURL: PYODIDE });
  // Unpacking ignores dependencies, which is what we want: Pyodide has OpenCV under another name.
  python.unpackArchive(wheel, "wheel");
  python.runPython(bridge);
  if (import.meta.env.MODE === "test") {
    python.runPython((await import("../tests/fake_vision.py?raw")).default);
  }
  loading = null;
  send({ ready: "solver" });
  return python;
}

let reader: Promise<void> | undefined;

/** Get the packages that read pictures, the first time that one is added. */
function loadReader(python: Python): Promise<void> {
  reader ??= (async () => {
    loading = "reader";
    done = 0;
    const errors: string[] = [];
    const loaded = await python.loadPackage(READER_PACKAGES, {
      messageCallback: () => {},
      errorCallback: (message: string) => errors.push(message),
    });
    if (loaded.length < READER_PACKAGES.length) {
      throw new Error(errors.join("\n") || "The image packages did not load.");
    }
    send({ loading: "reader", done: EXPECTED.reader, total: EXPECTED.reader });
    python.runPython("import cv2, numpy, PIL.Image, snapdoku.vision");
    loading = null;
    send({ ready: "reader" });
  })();
  reader.catch(() => (reader = undefined)); // so that it can be tried again
  return reader;
}

const python = startPython();
python.catch((error) => send({ broken: String(error) }));

let stopped = 0; // searches up to this one are cancelled

self.onmessage = async ({ data }: MessageEvent<Request>) => {
  if ("stop" in data) {
    stopped = data.stop;
    return;
  }
  const { id, name, args } = data;
  const py = await python.catch(() => null);
  if (!py) return; // the page has been told already
  const call = py.globals.get("call") as (name: string, args: string) => string;
  const ask = (command: string, ...given: unknown[]) =>
    JSON.parse(call(command, JSON.stringify(given)));

  try {
    if (name === "scan") {
      try {
        await loadReader(py);
      } catch (error) {
        send({ id, failed: String(error), part: "reader" });
        return;
      }
      send({ id, ...scan(py, args[0] as ImageBitmap) });
    } else if (name === "draw") {
      send({ id, value: await draw(py, args[0] as string) });
    } else if (name === "generate") {
      send({ id, ...(await generate(id, args[0] as Difficulty, ask)) });
    } else {
      send({ id, ...ask(name, ...args) });
    }
  } catch (error) {
    send({ id, failed: String(error) });
  }
};

let size = { width: 0, height: 0 };

function scan(py: Python, picture: ImageBitmap) {
  const scale = Math.min(1, LONGEST_SIDE / Math.max(picture.width, picture.height));
  size = {
    width: Math.max(1, Math.round(picture.width * scale)),
    height: Math.max(1, Math.round(picture.height * scale)),
  };
  const canvas = new OffscreenCanvas(size.width, size.height);
  const context = canvas.getContext("2d")!;
  context.fillStyle = "#fff"; // behind any transparent parts
  context.fillRect(0, 0, size.width, size.height);
  context.drawImage(picture, 0, 0, size.width, size.height);
  picture.close();
  const pixels = context.getImageData(0, 0, size.width, size.height).data;
  const read = py.globals.get("scan_pixels") as (...args: unknown[]) => string;
  const reply = JSON.parse(read(pixels, size.width, size.height));
  // The page shows the picture at its own size, so give the corners as fractions of it.
  if (reply.value) {
    reply.value.corners = reply.value.corners.map(([x, y]: [number, number]) => [
      x / size.width,
      y / size.height,
    ]);
  }
  return reply;
}

async function draw(py: Python, line: string): Promise<Blob> {
  const drawn = (py.globals.get("draw_answer") as (line: string) => Bytes)(line);
  const bytes = drawn.toJs();
  const pixels = new Uint8ClampedArray(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  drawn.destroy();
  const canvas = new OffscreenCanvas(size.width, size.height);
  canvas.getContext("2d")!.putImageData(new ImageData(pixels, size.width, size.height), 0, 0);
  return canvas.convertToBlob({ type: "image/png" });
}

async function generate(id: number, wanted: Difficulty, ask: (...args: [string, number]) => any) {
  for (let tried = 1; tried <= MOST_ATTEMPTS; tried++) {
    await new Promise((resolve) => setTimeout(resolve)); // let a message to stop arrive
    if (stopped >= id) return { refused: "Stopped", message: "" };
    const seed = crypto.getRandomValues(new Uint32Array(1))[0]!;
    const { value } = ask("attempt", seed);
    if (value.difficulty === wanted) return { value };
    send({ tried });
  }
  return { refused: "NoPuzzle", message: `None of ${MOST_ATTEMPTS} puzzles was ${wanted}.` };
}
