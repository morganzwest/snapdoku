/** Runs Python. Everything stays in this browser: the only requests are downloads of code. */

import wheelUrl from "../.cache/snapdoku.whl?url";
import bridge from "./bridge.py?raw";
import type { Difficulty, Part, Pixels, Reply, Request } from "./engine";

// This decides the versions of Python, NumPy, Pillow and OpenCV. The "browser" job in
// .github/workflows/ci.yml tests with the same ones, so change both together.
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
// The size of each part once decompressed, to show progress. The solver is a 6 MB download and the
// reader is 15 MB. It does no harm if a new version makes these slightly out.
const EXPECTED: Record<Part, number> = { solver: 13_570_000, reader: 14_630_000 };
const READER_PACKAGES = ["numpy", "pillow", "opencv-python"];

const DOWNLOAD_ATTEMPTS = 3;
const MOST_ATTEMPTS = 300;

interface Python {
  loadPackage(names: string[], options: object): Promise<unknown>;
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

// Pyodide does its own downloading through `fetch`. Replacing that lets us show progress, and try
// again when a connection drops part of the way through, which does happen with files this big.
const plainFetch = self.fetch.bind(self);
self.fetch = async (input, init) => {
  for (let attempt = 1; ; attempt++) {
    let received = 0;
    try {
      const response = await plainFetch(input, init);
      if (!response.ok || !response.body) return response;
      const chunks: Uint8Array<ArrayBuffer>[] = [];
      const reader = response.body.getReader();
      for (let part = await reader.read(); !part.done; part = await reader.read()) {
        chunks.push(part.value);
        received += part.value.length;
        done += part.value.length;
        report();
      }
      const { status, headers } = response;
      return new Response(new Blob(chunks), { status, headers });
    } catch (error) {
      done -= received;
      if (attempt === DOWNLOAD_ATTEMPTS) throw error;
      console.warn(`Trying a download again after: ${error}`);
      await new Promise((resolve) => setTimeout(resolve, 500 * attempt));
    }
  }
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
  loading = null;
  send({ ready: "solver" });
  return python;
}

let reader: Promise<void> | undefined;

/** Get the packages that read pictures, the first time that one is added. */
function loadReader(python: Python): Promise<void> {
  reader ??= startReader(python);
  reader.catch(() => (reader = undefined)); // so that the user can try again
  return reader;
}

async function startReader(python: Python) {
  loading = "reader";
  done = 0;
  const errors: string[] = [];
  await python.loadPackage(READER_PACKAGES, {
    messageCallback: () => {},
    errorCallback: (message: string) => errors.push(message),
  });
  send({ loading: "reader", done: EXPECTED.reader, total: EXPECTED.reader });
  try {
    python.runPython("import cv2, numpy, PIL.Image, snapdoku.vision");
  } catch (error) {
    // A failed download is reported without throwing, so this is where it shows.
    throw new Error([...errors, error].join("\n"));
  }
  loading = null;
  send({ ready: "reader" });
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
      send({ id, ...scan(py, args[0] as Pixels) });
    } else if (name === "draw") {
      send({ id, value: draw(py, args[0] as string) });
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

function scan(py: Python, { data, width, height }: Pixels) {
  size = { width, height };
  const read = py.globals.get("scan_pixels") as (...args: unknown[]) => string;
  const reply = JSON.parse(read(data, width, height));
  // The page shows the picture at its own size, so give the corners as fractions of it.
  if (reply.value) {
    reply.value.corners = reply.value.corners.map(([x, y]: [number, number]) => [
      x / width,
      y / height,
    ]);
  }
  return reply;
}

function draw(py: Python, line: string): Pixels {
  const drawn = (py.globals.get("draw_answer") as (line: string) => Bytes)(line);
  const { buffer, byteOffset, byteLength } = drawn.toJs();
  drawn.destroy();
  return { data: new Uint8ClampedArray(buffer, byteOffset, byteLength), ...size };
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
