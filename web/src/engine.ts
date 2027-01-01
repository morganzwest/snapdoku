/** Talks to the Python package, which runs in a worker so that the page never freezes. */

export interface Conflict {
  unit: string;
  digit: number;
  cells: number[];
}

export type Problem =
  | { kind: "cell"; cells: number[] }
  | { kind: "digit"; digit: number; unit: string; cells: number[] }
  | { kind: "clues"; cells: number[] };

/** RGBA, as in an `ImageData`. */
export interface Pixels {
  data: Uint8ClampedArray<ArrayBuffer>;
  width: number;
  height: number;
}

export type Difficulty = "easy" | "medium" | "hard" | "expert";

export interface Solved {
  status: "unique" | "multiple" | "unsolvable" | "invalid";
  solutions: string[];
  conflicts: Conflict[];
  difficulty: Difficulty | null;
  problem: Problem | null;
  ms?: number;
}

export interface Scanned extends Solved {
  /** The clues, with any corrections made. */
  line: string;
  /** The clues exactly as read. */
  read: string;
  confidence: number[];
  ink: number[];
  /** Clockwise from the top left of the puzzle, whichever way up it is in the picture. */
  corners: [number, number][];
  /** How far clockwise the puzzle is turned in the picture, in degrees. */
  turned: 0 | 90 | 180 | 270;
  corrections: [cell: number, read: number, corrected: number][];
  doubtful: number[];
  /** How long each part of the reading took, in milliseconds. */
  stages: { find: number; cut: number; read: number; check: number };
}

/** What a solve cost. Times are in milliseconds. */
export interface Performance {
  /** Finding the answer and proving that it is the only one, timed over and over. */
  solve: { runs: number; typical: number; fastest: number; slowest: number };
  /** Only finding it. */
  first: number;
  rate: number;
  nodes: number;
  first_nodes: number;
  techniques: [name: string, count: number][];
  finished: boolean;
  given: number;
  /** Squares filled in before the first guess. */
  before: number;
  guesses: number;
  undone: number;
  /** The most guesses standing at one time. */
  most: number;
  /** Digits written, including those rubbed out again. */
  written: number;
  curve: [move: number, filled: number][];
}

export interface Step {
  technique: string;
  level: "easy" | "medium" | "hard";
  placements: [cell: number, digit: number][];
  eliminations: [cell: number, digit: number][];
  reason: string;
}

export interface Explanation {
  steps: Step[];
  difficulty: Difficulty;
  finished: boolean;
}

export type TraceEvent = [
  kind: "given" | "single" | "guess" | "backtrack" | "solved",
  line: string,
  cell: number | null,
  digit: number | null,
];

export interface Commands {
  parse: { in: [text: string]; out: string };
  conflicts: { in: [line: string]; out: Conflict[] };
  solve: { in: [line: string]; out: Solved };
  hint: { in: [line: string]; out: Step | null };
  explain: { in: [line: string]; out: Explanation };
  trace: { in: [line: string]; out: TraceEvent[] };
  performance: { in: [line: string]; out: Performance };
  generate: { in: [difficulty: Difficulty]; out: { line: string; difficulty: Difficulty } };
  scan: { in: [picture: Pixels]; out: Scanned };
  draw: { in: [line: string]; out: Pixels };
}

export type Part = "solver" | "reader";

export type Request = { id: number; name: keyof Commands; args: unknown[] } | { stop: number };

export type Reply =
  | { id: number; value: unknown }
  | { id: number; refused: string; message: string }
  | { id: number; failed: string; part?: Part }
  | { loading: Part; done: number; total: number }
  | { ready: Part }
  | { broken: string }
  | { tried: number };

/** The package looked at the input and said no, such as when a picture has no grid in it. */
export class Refused extends Error {
  constructor(
    readonly kind: string,
    message: string,
  ) {
    super(message);
  }
}

/** Python or one of its packages could not be downloaded. */
export class LoadFailed extends Error {}

/** The work was stopped, so there is nothing to report. */
export class Stopped extends Error {}

export class Engine extends EventTarget {
  #worker!: Worker;
  #waiting = new Map<number, { resolve(value: never): void; reject(reason: Error): void }>();
  #next = 1;
  state: "loading" | "ready" | "broken" = "loading";

  constructor() {
    super();
    this.#start();
  }

  #start() {
    this.state = "loading";
    this.#worker = new Worker(new URL("./worker.ts", import.meta.url), {
      type: "module",
      name: "snapdoku",
    });
    this.#worker.onmessage = ({ data }: MessageEvent<Reply>) => this.#receive(data);
    this.#worker.onerror = (event) => {
      event.preventDefault();
      this.#receive({ broken: event.message || "The worker did not start." });
    };
  }

  /** Throw away the worker, and any work in it, and start another. */
  restart() {
    this.#worker.terminate();
    this.#abandon(new Stopped());
    this.#start();
    this.#tell("state");
  }

  /** Cancel the search for a puzzle, which stops between attempts. */
  stopGenerating() {
    this.#worker.postMessage({ stop: this.#next - 1 } satisfies Request);
  }

  run<Name extends keyof Commands>(
    name: Name,
    ...args: Commands[Name]["in"]
  ): Promise<Commands[Name]["out"]> {
    if (this.state === "broken") return Promise.reject(new LoadFailed());
    const id = this.#next++;
    return new Promise((resolve, reject) => {
      this.#waiting.set(id, { resolve, reject });
      const moved = args.flatMap((arg) => (typeof arg === "string" ? [] : [arg.data.buffer]));
      this.#worker.postMessage({ id, name, args } satisfies Request, moved);
    });
  }

  #receive(reply: Reply) {
    if ("loading" in reply || "tried" in reply) {
      this.#tell("progress", reply);
    } else if ("ready" in reply) {
      if (reply.ready === "solver") this.state = "ready";
      this.#tell("state");
    } else if ("broken" in reply) {
      console.error(reply.broken);
      this.state = "broken";
      this.#abandon(new LoadFailed(reply.broken));
      this.#tell("state");
    } else {
      const call = this.#waiting.get(reply.id);
      this.#waiting.delete(reply.id);
      if (!call) return;
      if ("value" in reply) call.resolve(reply.value as never);
      else if ("refused" in reply) {
        call.reject(
          reply.refused === "Stopped" ? new Stopped() : new Refused(reply.refused, reply.message),
        );
      } else {
        console.error(reply.failed);
        call.reject(reply.part ? new LoadFailed(reply.failed) : new Error(reply.failed));
      }
    }
  }

  #abandon(reason: Error) {
    for (const call of this.#waiting.values()) call.reject(reason);
    this.#waiting.clear();
  }

  #tell(type: string, detail?: unknown) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }
}
