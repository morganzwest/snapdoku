import "@fontsource-variable/azeret-mono/wght.css";
import "@fontsource-variable/libre-franklin/wght.css";
import "@fontsource/shantell-sans/latin-500.css";
import "./style.css";
import { BLANK, CELLS, cellName, list, mentioned, seeEachOther } from "./board";
import {
  type Difficulty,
  Engine,
  type Explanation,
  LoadFailed,
  type Pixels,
  type Reply,
  type Scanned,
  Refused,
  type Step,
  Stopped,
  type TraceEvent,
} from "./engine";
import { type CellView, Grid, type Kind, make } from "./grid";
import { PerformancePanel } from "./performance";
import { getPixels, Picture, toPng } from "./picture";
import { type Action, Printer } from "./print";
import { describeConflicts, describeProblem, describeReading, describeTurn, LEVELS, type Marks } from "./words";

interface Entry {
  digit: number;
  kind: Kind;
}

const $ = <T extends HTMLElement>(selector: string) => document.querySelector<T>(selector)!;
const button = (id: string) => $<HTMLButtonElement>(`#${id}`);

const touch = matchMedia("(pointer: coarse)");
const calm = matchMedia("(prefers-reduced-motion: reduce)");

const engine = new Engine();
const grid = new Grid($("#grid"));
const printer = new Printer($("#print"));
const performancePanel = new PerformancePanel($("#performance"));

// ---------------------------------------------------------------------------------------------
// What is on the page

let entries: Entry[] = fromLine(BLANK, "clue");
let marks: Marks = new Map();
type Typing = "clue" | "answer";
let typing: Typing = "clue";
const history: { entries: Entry[]; typing: Typing; photo: Photo | null }[] = [];

/** Steps on show, from a list or as a single hint. They sit on top of the entries. */
let guide: { start: string; explanation: Explanation; at: number; single: boolean } | null = null;
let replay: { views: CellView[]; timer: number } | null = null;

interface Photo {
  file: File;
  picture: Picture;
  scanned: Scanned | null; // null until it has been read, and an answer can be drawn on it
  lost?: boolean; // the file can no longer be opened, so no answer can be drawn on it
}

/** The picture that the puzzle on the grid came from. Undo puts it back along with the digits. */
let photo: Photo | null = null;
/** A picture still being read. It is on show, but the grid does not hold its puzzle yet. */
let incoming: Photo | null = null;
/** Whether a picture is being downloaded or opened, before there is anything of it to show. */
let opening = false;
/** Every picture that can still be shown, so that the others can be released. */
const photos = new Set<Photo>();
/** The last picture given to Python, which is the only one that it can draw on. */
let given: { photo: Photo; read: boolean } | null = null;

/** Goes up whenever the user starts something, so that late results can be ignored. */
let job = 0;
let generating = false;

function fromLine(line: string, kind: Kind): Entry[] {
  return [...line].map((digit) => ({ digit: Number(digit), kind }));
}

const blank: Entry = { digit: 0, kind: "clue" };

const lineOf = (...kinds: Kind[]) =>
  entries.map(({ digit, kind }) => (kinds.includes(kind) ? digit : 0)).join("");
const clues = () => lineOf("clue");
const isEmpty = () => !entries.some(({ digit }) => digit);

function render() {
  performancePanel.close(); // it is about the answer that was on the board
  grid.element.classList.remove("written"); // only a new answer is written in, not every redraw
  grid.render(replay?.views ?? (guide ? guideViews() : entryViews()));
  document.body.dataset.mode = guide ? (guide.single ? "hint" : "steps") : "edit";
  button("undo").disabled = !history.length;
  button("clear").disabled = isEmpty() && !photo && !incoming;
}

function entryViews(): CellView[] {
  return entries.map((entry, cell) => ({ ...entry, mark: marks.get(cell) }));
}

/** The board before a step, with the cells it uses picked out. */
function guideViews(): CellView[] {
  const { start, explanation, at } = guide!;
  const views = entryViews().map((view, cell): CellView => {
    const digit = Number(start[cell]);
    return { digit, kind: view.kind === "clue" ? "clue" : "answer" };
  });
  const ruledOut = CELLS.map(() => new Set<number>());
  for (const step of explanation.steps.slice(0, at)) {
    for (const [cell, digit] of step.placements) views[cell] = { digit, kind: "answer" };
    for (const [cell, digit] of step.eliminations) ruledOut[cell]!.add(digit);
  }
  const step = explanation.steps[at];
  if (!step) return views;

  const { cells, units } = mentioned(step.reason);
  const target = step.placements[0];
  for (const cell of units.flat()) views[cell]!.light = "unit";
  if (target && !units.length) {
    // The reason is about everything that this cell can see.
    for (const cell of CELLS) if (seeEachOther(cell, target[0])) views[cell]!.light = "unit";
  } else if (target) {
    // The digit goes here because these ones keep it out of the other squares.
    views.forEach((view) => view.digit === target[1] && (view.light = "same"));
  }
  const out = new Map<number, number[]>();
  for (const [cell, digit] of step.eliminations) out.set(cell, [...(out.get(cell) ?? []), digit]);
  for (const cell of new Set([...cells, ...out.keys()])) {
    const view = views[cell]!;
    view.light = "cell";
    if (view.digit) continue;
    const seen = CELLS.filter((peer) => seeEachOther(cell, peer)).map((peer) => views[peer]!.digit);
    view.candidates = [1, 2, 3, 4, 5, 6, 7, 8, 9]
      .filter((digit) => !seen.includes(digit) && !ruledOut[cell]!.has(digit))
      .map((digit) => ({ digit, out: out.get(cell)?.includes(digit) ?? false }));
  }
  if (target) {
    // A hint leaves the square blank. The steps fill it in.
    views[target[0]] = guide!.single
      ? { digit: 0, kind: "answer", light: "target" }
      : { digit: target[1], kind: "answer", light: "target" };
  }
  return views;
}

// ---------------------------------------------------------------------------------------------
// Messages

function invite() {
  if (entries.some(({ digit }) => digit)) {
    printer.show({
      title: typing === "clue" ? "Ready when you are" : "Your move",
      lines: [
        typing === "clue"
          ? "Press Solve once all the clues are in, or ask for a hint."
          : "Fill in your answers. Ask for a hint if you get stuck.",
      ],
    });
  } else {
    printer.show({
      title: "Add a picture, or type the clues",
      lines: [
        touch.matches
          ? "Tap a square, then a number."
          : "Drop or paste a picture anywhere on the page. To type instead, pick a square and use the number keys. Arrow keys move, Backspace clears and Enter solves.",
      ],
    });
  }
}

const tryExample: Action = { label: "Try an example", run: () => void scanExample() };
const choosePicture: Action = { label: "Choose another picture", run: () => $("#file").click() };

/** Start something new, and give back a way to tell whether it is still wanted. */
function begin(): () => boolean {
  if (generating) engine.stopGenerating();
  generating = false;
  opening = false;
  stopReplay();
  stopReading();
  const mine = ++job;
  return () => mine === job;
}

/** Run some work in Python, and deal with everything that can go wrong with it. */
async function attempt(
  title: string,
  work: (wanted: () => boolean) => Promise<void>,
  again = () => void attempt(title, work),
) {
  const wanted = begin();
  const loading = engine.state === "loading";
  const show = () => {
    if (!wanted()) return;
    printer.show({
      title,
      tone: "busy",
      progress: null,
      actions: loading ? [] : [{ label: "Stop", run: stopEverything }],
    });
    if (loading) {
      const note = "The solver is still loading. This will start as soon as it is ready.";
      printer.progress(null, note);
      printer.say(`${title}. ${note}`);
    }
  };
  const waiting = setTimeout(show, loading ? 0 : 400);
  try {
    await work(wanted);
  } catch (error) {
    if (!wanted() || error instanceof Stopped) return;
    if (error instanceof LoadFailed) loadFailed(again);
    else {
      console.error(error);
      printer.show({
        title: "Something went wrong",
        tone: "bad",
        lines: ["The solver hit an error. Your digits are still here, so you can try again."],
        actions: [{ label: "Try again", run: again }],
      });
    }
  } finally {
    clearTimeout(waiting);
    if (wanted()) stopReading();
  }
}

/** Give up on something that the solver has no part in, or that it can stop by itself. */
function stopWaiting() {
  begin();
  printer.show({ title: "Stopped", lines: ["Nothing on the grid has changed."] });
}

/** The solver cannot be interrupted, so stopping means starting it again. */
function stopEverything() {
  stopWaiting();
  engine.restart();
}

function loadFailed(again?: () => void) {
  printer.show({
    title: "The solver could not be downloaded",
    tone: "bad",
    lines: [
      "It comes from cdn.jsdelivr.net. Check your connection, and that nothing is blocking that site. Your digits are still here.",
    ],
    actions: [
      {
        label: "Try again",
        main: true,
        run: () => {
          if (engine.state === "broken") engine.restart();
          if (again) again();
          else invite();
        },
      },
    ],
  });
}

// ---------------------------------------------------------------------------------------------
// Editing

function remember() {
  history.push({ entries, typing, photo });
  if (history.length <= 200) return;
  history.shift();
  releasePictures();
}

function setTyping(kind: Typing) {
  typing = kind;
  $<HTMLInputElement>(`input[name=typing][value=${kind}]`).checked = true;
}

/** Put another puzzle on the grid, along with the picture that it came from, if any. */
function replaceAll(next: Entry[], kind: Typing, from: Photo | null = null) {
  remember();
  closeGuide(false);
  entries = next;
  photo = from;
  incoming = null;
  showPicture();
  marks = new Map();
  setTyping(kind);
  render();
}

function put(cell: number, digit: number): boolean {
  if (digit && (opening || incoming)) {
    // A picture must not replace a puzzle that is being typed, even if this digit changes nothing.
    begin();
    invite();
  }
  const old = entries[cell]!;
  if (typing === "answer" && old.kind === "clue" && old.digit) {
    printer.show({
      title: `${cellName(cell)} is a clue`,
      lines: ["To change it, switch to entering clues first."],
      actions: [
        {
          label: "Enter clues",
          run: () => {
            setTyping("clue");
            grid.select(cell);
            invite();
          },
        },
      ],
    });
    return false;
  }
  const solved = entries.some(({ kind, digit }) => kind === "solver" && digit);
  if (!solved && old.digit === digit && (old.kind === typing || !digit)) return true;

  begin();
  remember();
  closeGuide(false);
  // The rest of an answer worked out from other clues may no longer be right.
  entries = entries.map((entry) => (entry.kind === "solver" ? blank : entry));
  const kind: Kind = digit ? typing : "clue";
  entries[cell] = { digit, kind };
  // Doubts about other cells still stand. Everything else was about the board as it was.
  marks = new Map([...marks].filter(([at, mark]) => at !== cell && mark.type === "doubtful"));
  invite();
  render();
  void check();
  return true;
}

/** Point out clashes while typing, and notice when the puzzle is finished. */
async function check() {
  if (engine.state !== "ready") return; // checked once it is
  const board = lineOf("clue", "answer");
  const mine = job;
  try {
    const conflicts = await engine.run("conflicts", board);
    if (job !== mine) return;
    if (conflicts.length) {
      const found = describeConflicts(conflicts);
      marks = new Map([...marks, ...found.marks]);
      printer.show({ title: "Those digits clash", tone: "bad", lines: found.lines });
      render();
    } else if (!board.includes("0")) {
      printer.show({ title: "Finished", tone: "good", lines: ["Every row, column and box is right."] });
    }
  } catch (error) {
    if (!(error instanceof Stopped || error instanceof LoadFailed)) throw error;
  }
}

grid.onkey = (key, digit) => {
  const cell = grid.selected;
  if (key === "solve") return void solve();
  if (key === "back") {
    // As in a text box: clear this square, or step back and clear the one before.
    const empty = !entries[cell]!.digit && !guide;
    if (empty && cell && typing === "clue") grid.select(cell - 1);
    put(grid.selected, 0);
    return;
  }
  // Typing clues moves along, so that a puzzle can be copied out in one go. When fixing a picture
  // or filling in answers, digits are typed one at a time, so stay put.
  if (put(cell, digit) && typing === "clue" && !photo && cell < 80) grid.select(cell + 1);
};

grid.onselect = (cell) => {
  photo?.picture.point(cell);
};
printer.onselect = (cell) => grid.select(cell);
printer.onpoint = (cell) => {
  grid.point(cell);
  photo?.picture.point(cell ?? grid.selected);
};

for (const digit of [1, 2, 3, 4, 5, 6, 7, 8, 9, 0]) {
  const key = make("button", digit ? "" : "erase", digit ? String(digit) : "Erase");
  key.type = "button";
  if (!digit) key.setAttribute("aria-label", "Erase this square");
  key.addEventListener("click", () => {
    put(grid.selected, digit);
    grid.select(grid.selected, false);
    printer.say(`${cellName(grid.selected)}, ${digit || "blank"}`);
  });
  $(".pad").append(key);
}

for (const radio of document.querySelectorAll<HTMLInputElement>("input[name=typing]")) {
  radio.addEventListener("change", () => (typing = radio.value as Typing));
}

function undo() {
  if (!history.length) return;
  begin();
  closeGuide(false);
  const last = history.pop()!;
  entries = last.entries;
  setTyping(last.typing);
  marks = new Map([...marks].filter(([, mark]) => mark.type === "doubtful"));
  if (photo !== last.photo) {
    marks = new Map(); // the doubts were about the other picture
    photo = last.photo;
    showPicture();
  }
  invite();
  render();
  void check();
}

button("undo").addEventListener("click", undo);
document.addEventListener("keydown", (event) => {
  const inText = (event.target as HTMLElement).matches?.("textarea");
  if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key === "z" && !inText) {
    event.preventDefault();
    undo();
  }
});
button("clear").addEventListener("click", () => {
  begin();
  replaceAll(fromLine(BLANK, "clue"), "clue");
  invite();
  grid.select(0);
});

// ---------------------------------------------------------------------------------------------
// Solving

function solve() {
  if (clues() === BLANK) {
    begin();
    printer.show({
      title: "The grid is empty",
      lines: ["Type some clues first, or start from a picture."],
      actions: [tryExample],
    });
    return;
  }
  void attempt("Solving", async (wanted) => {
    const line = clues();
    const result = await engine.run("solve", line);
    if (!wanted()) return;
    closeGuide(false);
    if (result.status !== "unique") {
      const { message, marks: found } = describeProblem(line, result);
      marks = found;
      if (result.status === "multiple") {
        message.actions = [
          { label: "Fill in one of them", run: () => fillIn(result.solutions[0]!, "One of several answers", [], new Map(), false) },
        ];
      }
      printer.show(message);
      render();
      return;
    }
    const time = result.ms! < 1 ? "under a millisecond" : `${Math.round(result.ms!)} ms`;
    fillIn(result.solutions[0]!, `Solved in ${time}`, [LEVELS[result.difficulty!]]);
  });
}

/** Write an answer into the blanks. */
function fillIn(
  solution: string,
  title: string,
  lines: string[] = [],
  keep: Marks = new Map(),
  unique = true,
) {
  const line = clues();
  const wrong = CELLS.filter((cell) => {
    const { digit, kind } = entries[cell]!;
    return kind === "answer" && digit && String(digit) !== solution[cell];
  });
  remember();
  marks = new Map(keep);
  for (const cell of wrong) {
    const was = entries[cell]!.digit;
    marks.set(cell, { type: "wrong", note: `not ${was}`, say: `not ${was}, as you had` });
  }
  if (wrong.length) {
    const said = wrong.length > 5 ? `${wrong.length} of your answers were` : `Your ${wrong.length > 1 ? "answers" : "answer"} in ${list(wrong.map(cellName))} ${wrong.length > 1 ? "were" : "was"}`;
    lines = [`${said} not right.`, ...lines];
  }
  entries = entries.map(({ digit, kind }, cell) =>
    kind === "clue" && digit
      ? { digit, kind }
      : { digit: Number(solution[cell]), kind: kind === "answer" && !wrong.includes(cell) && digit ? kind : "solver" },
  );
  const actions: Action[] = [];
  if (line !== solution) actions.push({ label: "Watch it solve", run: () => void watch(line) });
  const from = photo;
  if (from?.scanned && !from.lost && unique) actions.push({ label: "Save the solved picture", run: () => void save(line, from) });
  if (unique && line !== solution) {
    actions.push({
      label: SHOW_PERFORMANCE,
      controls: "performance",
      run: (toggle) => void showPerformance(line, toggle),
    });
  }
  printer.show({ title, tone: "good", lines, actions });
  render();
  if (!calm.matches) {
    void grid.element.offsetWidth; // so that the animation starts again
    grid.element.classList.add("written");
  }
}

button("solve").addEventListener("click", solve);

const SHOW_PERFORMANCE = "Show performance";
printer.onshow = () => performancePanel.close();

/** Open or close the figures about a solve. They are only worked out when asked for. */
async function showPerformance(line: string, toggle: HTMLButtonElement) {
  if (performancePanel.isOpen) return performancePanel.close();
  const wanted = performancePanel.open(() => {
    toggle.setAttribute("aria-expanded", "false");
    toggle.textContent = SHOW_PERFORMANCE;
  }, toggle);
  toggle.setAttribute("aria-expanded", "true");
  toggle.textContent = "Hide performance";
  printer.say("Measuring the performance");
  performancePanel.element.scrollIntoView({
    block: "start",
    behavior: calm.matches ? "auto" : "smooth",
  });
  try {
    const found = await engine.run("performance", line);
    if (!wanted()) return;
    // Someone may have changed the clues since the picture was read.
    const scanned = photo?.scanned;
    const total = performancePanel.fill(found, scanned?.line === line ? scanned : null);
    printer.say(`Performance. ${total}.`);
  } catch (error) {
    if (!wanted()) return;
    performancePanel.close();
    if (error instanceof Stopped) return;
    console.error(error);
    printer.show({
      title: "The solve could not be measured",
      tone: "bad",
      lines: ["The answer is still on the grid. Press Solve to try again."],
    });
  }
}

async function watch(line: string) {
  const solved = entries;
  await attempt("Getting the steps", async (wanted) => {
    const events = await engine.run("trace", line);
    if (!wanted()) return;
    const moves = events.filter(([kind]) => kind !== "given");
    const count = (kind: TraceEvent[0]) => moves.filter((move) => move[0] === kind).length;
    const guesses = count("guess");
    const undone = count("backtrack");
    const many = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "es"}`;

    // Aim for something short however long the search was, and with few changes if motion is off.
    const gap = calm.matches ? 400 : 40;
    const frames = Math.min(moves.length, calm.matches ? 10 : 120);
    const start = performance.now();
    printer.show({
      title: "Solving it again, slowly",
      lines: [guesses ? "Digits in dashes are guesses." : "This one needs no guesses."],
      actions: [{ label: "Stop", run: finish }],
      progress: 0,
    });

    function finish() {
      stopReplay();
      entries = solved;
      printer.show({
        title: guesses ? `${many(guesses, "guess")}, ${undone} of them undone` : "Solved without a guess",
        tone: "good",
        lines: ["That is every step the solver took."],
        actions: [{ label: "Watch again", run: () => void watch(line) }],
      });
      render();
    }

    const show = () => {
      const frame = Math.floor((performance.now() - start) / gap);
      if (frame >= frames) return finish();
      const at = Math.floor(((frame + 1) / frames) * moves.length) - 1;
      const guessed = new Set<number>();
      for (const [kind, , cell] of moves.slice(0, at + 1)) {
        if (kind === "guess") guessed.add(cell!);
        else if (kind === "backtrack") guessed.delete(cell!);
      }
      replay!.views = [...moves[at]![1]].map((digit, cell) => ({
        digit: Number(digit),
        kind: line[cell] === "0" ? "solver" : "clue",
        mark: guessed.has(cell) ? { type: "guess", say: "a guess" } : undefined,
      }));
      printer.progress((frame + 1) / frames);
      render();
    };
    replay = { views: entryViews(), timer: window.setInterval(show, gap) };
    show();
  });
}

function stopReplay() {
  if (!replay) return;
  clearInterval(replay.timer);
  replay = null;
  render();
}

// ---------------------------------------------------------------------------------------------
// Hints and steps

/** Get the board to explain: the clues and any answers so far, if they are all right. */
async function explainable(wanted: () => boolean): Promise<string | null> {
  const line = clues();
  const board = lineOf("clue", "answer");
  if (line === BLANK) {
    printer.show({
      title: "The grid is empty",
      lines: ["There is nothing to explain yet. Type some clues, or start from a picture."],
      actions: [tryExample],
    });
    return null;
  }
  const result = await engine.run("solve", line);
  if (!wanted()) return null;
  if (result.status !== "unique") {
    const { message, marks: found } = describeProblem(line, result);
    marks = found;
    printer.show(message);
    render();
    return null;
  }
  const solution = result.solutions[0]!;
  const wrong = CELLS.filter((cell) => board[cell] !== "0" && board[cell] !== solution[cell]);
  if (wrong.length) {
    marks = new Map(wrong.map((cell) => [cell, { type: "wrong", note: "×", say: "not right" }]));
    printer.show({
      title: wrong.length > 1 ? "Some of your answers are not right" : "One of your answers is not right",
      tone: "bad",
      lines: [`Clear ${list(wrong.map(cellName))} first. There is no way on from there.`],
    });
    render();
    return null;
  }
  return board;
}

function hint() {
  if (guide?.single) return;
  void attempt("Looking for the next step", async (wanted) => {
    const start = await explainable(wanted);
    if (!start) return;
    if (!start.includes("0")) {
      printer.show({ title: "Nothing left to do", tone: "good", lines: ["Every square is filled, and right."] });
      return;
    }
    const step = await engine.run("hint", start);
    if (!wanted()) return;
    if (!step) {
      printer.show({
        title: "No simple step from here",
        lines: ["The techniques here do not help with this one. It takes trial and error, which Solve will do for you."],
      });
      return;
    }
    dropSolution();
    guide = { start, explanation: { steps: [step], difficulty: "easy", finished: false }, at: 0, single: true };
    const close: Action = { label: "Close", run: () => closeGuide() };
    const target = step.placements[0];
    printer.show({
      title: capital(step.technique),
      lines: [step.reason],
      actions: target
        ? [{ label: `Write in the ${target[1]}`, main: true, run: () => writeIn(step) }, close]
        : [{ label: "Show the steps from here", main: true, run: steps }, close],
    });
    if (target) grid.select(target[0], false);
    render();
    reveal();
  });
}

function writeIn(step: Step) {
  const [cell, digit] = step.placements[0]!;
  remember();
  guide = null;
  entries = entries.with(cell, { digit, kind: "answer" });
  marks = new Map([...marks].filter(([, mark]) => mark.type === "doubtful"));
  invite();
  grid.select(cell);
  render();
  void check();
}

function steps() {
  void attempt("Working out the steps", async (wanted) => {
    const start = await explainable(wanted);
    if (!start) return;
    if (!start.includes("0")) {
      printer.show({ title: "Nothing left to do", tone: "good", lines: ["Every square is filled, and right."] });
      return;
    }
    const explanation = await engine.run("explain", start);
    if (!wanted()) return;
    dropSolution();
    guide = { start, explanation, at: 0, single: false };
    showSteps();
    reveal();
    $<HTMLButtonElement>("#working .next").focus({ preventScroll: true });
  });
}

/** The steps start before the answer, so take a filled-in answer off the board again. */
function dropSolution() {
  if (!entries.some(({ kind, digit }) => kind === "solver" && digit)) return;
  remember();
  entries = entries.map((entry) => (entry.kind === "solver" ? blank : entry));
}

function showSteps() {
  const { explanation } = guide!;
  const { steps, finished, difficulty } = explanation;
  const box = $("#working");
  const heading = make("h2");
  const kind = make("p", "kind");
  const reason = make("div", "reason");
  const [back, next, close] = ["Back", "Next step", "Close"].map((label) => {
    const element = make("button", "", label);
    element.type = "button";
    return element;
  }) as [HTMLButtonElement, HTMLButtonElement, HTMLButtonElement];
  next.className = "strong next";
  close.className = "quiet";

  const items = steps.map((step, at) => {
    const jump = make("button", "", make("b", "", capital(step.technique)), ` ${summary(step)}`);
    jump.type = "button";
    jump.addEventListener("click", () => go(at));
    return make("li", "", jump);
  });
  const all = make("details", "", make("summary", "", `All ${steps.length} steps`), make("ol", "", ...items));
  all.open = matchMedia("(min-width: 64rem)").matches;

  const go = (at: number) => {
    guide!.at = Math.max(0, Math.min(steps.length, at));
    const step = steps[guide!.at];
    items.forEach((item, i) => item.firstElementChild!.setAttribute("aria-current", i === at ? "step" : "false"));
    const item = items[guide!.at];
    if (item && all.open) {
      const listing = item.parentElement!; // scroll the list and not the page
      listing.scrollTop = item.offsetTop - listing.offsetTop - listing.clientHeight / 2;
    }
    back.disabled = guide!.at === 0;
    if (step) {
      const [cell] = step.placements[0] ?? step.eliminations[0]!;
      grid.select(cell, false); // so that the picture shows it too
      heading.textContent = `Step ${guide!.at + 1} of ${steps.length}`;
      kind.textContent = `${capital(step.technique)}, ${step.level}`;
      reason.replaceChildren(printer.text(step.reason));
      next.textContent = "Next step";
    } else {
      heading.textContent = finished ? "Solved" : "Out of steps";
      kind.textContent = `Rated ${difficulty}`;
      const text = finished ? LEVELS[difficulty] : "The techniques here go no further. The rest takes trial and error.";
      reason.replaceChildren(printer.text(text));
      next.textContent = finished ? "Done" : "Solve the rest";
    }
    printer.say(`${heading.textContent}. ${kind.textContent}. ${reason.textContent}`);
    render();
  };
  back.addEventListener("click", () => {
    go(guide!.at - 1);
    if (back.disabled) next.focus();
  });
  next.addEventListener("click", () => {
    if (guide!.at < steps.length) return go(guide!.at + 1);
    closeGuide(false);
    button("solve").focus();
    solve();
  });
  close.addEventListener("click", () => closeGuide());

  box.replaceChildren(make("div", "row", back, next, close), heading, kind, reason, all);
  box.hidden = false;
  printer.element.hidden = true;
  go(0);
}

const capital = (text: string) => text[0]!.toUpperCase() + text.slice(1);

function summary(step: Step) {
  const [placed] = step.placements;
  if (placed) return `${cellName(placed[0])} is ${placed[1]}`;
  const cells = [...new Set(step.eliminations.map(([cell]) => cell))].map(cellName);
  return cells.length > 3 ? `narrows ${cells.length} squares` : `narrows ${list(cells)}`;
}

function closeGuide(refresh = true) {
  if (!guide) return;
  const { single } = guide;
  guide = null;
  $("#working").hidden = true;
  printer.element.hidden = false;
  if (!refresh) return;
  invite();
  render();
  button(single ? "hint" : "steps").focus();
}

/** On a phone, bring the board to the top, so that what is said about it shows just below. */
function reveal() {
  if (matchMedia("(min-width: 64rem)").matches) return;
  $(".board").scrollIntoView({ block: "start", behavior: calm.matches ? "auto" : "smooth" });
}

button("hint").addEventListener("click", hint);
button("steps").addEventListener("click", steps);

// ---------------------------------------------------------------------------------------------
// New puzzles and text

const levels = $("#levels");
button("new").addEventListener("click", () => {
  levels.hidden = !levels.hidden;
  button("new").setAttribute("aria-expanded", String(!levels.hidden));
  if (!levels.hidden) levels.querySelector("button")!.focus();
});
levels.addEventListener("click", (event) => {
  const level = (event.target as HTMLElement).dataset.level as Difficulty | undefined;
  if (level) generate(level);
});
levels.addEventListener("keydown", (event) => {
  if (event.key === "Escape") button("new").click();
  if (event.key === "Escape") button("new").focus();
});

function generate(level: Difficulty) {
  const article = /^[aeiou]/.test(level) ? "an" : "a";
  const title = `Making ${article} ${level} puzzle`;
  void attempt(title, async (wanted) => {
    generating = true;
    printer.show({
      title,
      tone: "busy",
      progress: null,
      lines: level === "hard" ? ["Only about one random puzzle in nine turns out hard, so this can take a while."] : [],
      actions: [{ label: "Stop", run: stopWaiting }],
    });
    reveal();
    try {
      const made = await engine.run("generate", level);
      if (!wanted()) return;
      replaceAll(fromLine(made.line, "clue"), "answer");
      const count = [...made.line].filter((digit) => digit !== "0").length;
      printer.show({
        title: `${capital(article)} ${level} puzzle with ${count} clues`,
        lines: ["It has exactly one answer. Fill it in, or ask for a hint."],
      });
      grid.select(CELLS.find((cell) => made.line[cell] === "0")!, !touch.matches);
    } catch (error) {
      if (!(error instanceof Refused) || !wanted()) throw error;
      printer.show({
        title: `No ${level} puzzle turned up`,
        lines: [error.message],
        actions: [{ label: "Try again", run: () => generate(level) }],
      });
    } finally {
      if (wanted()) generating = false;
    }
  });
}

const dialog = $<HTMLDialogElement>("#paste");
const pasted = $<HTMLTextAreaElement>("#pasted");
button("text").addEventListener("click", () => {
  $("#paste-error").textContent = "";
  dialog.showModal();
  pasted.select();
});
button("paste-cancel").addEventListener("click", () => dialog.close());
dialog.querySelector("form")!.addEventListener("submit", (event) => {
  event.preventDefault();
  $("#paste-error").textContent = engine.state === "loading" ? "Waiting for the solver to load." : "";
  void useText(pasted.value, (problem) => ($("#paste-error").textContent = problem)).then(
    (used) => used && dialog.close(),
  );
});

async function useText(text: string, complain: (problem: string) => void): Promise<boolean> {
  const wanted = begin();
  if (printer.busy) invite(); // that work has just been given up, whether or not this text is any good
  try {
    const line = await engine.run("parse", text);
    if (!wanted()) return false;
    replaceAll(fromLine(line, "clue"), "clue");
    invite();
    void check();
    return true;
  } catch (error) {
    if (error instanceof Refused) complain(error.message);
    else if (error instanceof LoadFailed) complain("The solver could not be downloaded. Check your connection.");
    else if (!(error instanceof Stopped)) throw error;
    return false;
  }
}

document.addEventListener("paste", (event) => {
  if ((event.target as HTMLElement).matches?.("textarea")) return;
  const file = [...(event.clipboardData?.files ?? [])][0];
  const text = event.clipboardData?.getData("text/plain") ?? "";
  if (!file && !text.trim()) return;
  event.preventDefault();
  if (file) void scan(file);
  else takeText(text);
});

function takeText(text: string) {
  void useText(text, (problem) =>
    printer.show({
      title: "That text is not a puzzle",
      tone: "bad",
      lines: [problem, "It needs 81 characters, with 0 or a full stop for each blank."],
    }),
  );
}

// ---------------------------------------------------------------------------------------------
// Pictures

for (const [id, input] of [["choose", "file"], ["camera", "shot"]] as const) {
  button(id).addEventListener("click", () => $(`#${input}`).click());
  $<HTMLInputElement>(`#${input}`).addEventListener("change", (event) => {
    const chooser = event.target as HTMLInputElement;
    const file = chooser.files?.[0];
    chooser.value = ""; // so that the same file can be chosen again
    if (file) void scan(file);
  });
}
button("example").addEventListener("click", () => void scanExample());

/** Show that a picture is on its way, and give back a way to tell whether it is still wanted. */
function awaitPicture(title: string): () => boolean {
  const wanted = begin();
  opening = true;
  closeGuide(false);
  render();
  printer.show({
    title,
    tone: "busy",
    progress: null,
    actions: [{ label: "Stop", run: stopWaiting }],
  });
  reveal();
  return wanted;
}

async function scanExample() {
  const wanted = awaitPicture("Getting the example");
  let file: File;
  try {
    const response = await fetch(`${import.meta.env.BASE_URL}example.png`);
    if (!response.ok) throw new Error(String(response.status));
    file = new File([await response.blob()], "example.png");
  } catch {
    if (!wanted()) return;
    opening = false;
    printer.show({
      title: "The example could not be downloaded",
      tone: "bad",
      lines: ["Check your connection and try again."],
      actions: [tryExample],
    });
    return;
  }
  if (wanted()) await scan(file);
}

const isFile = (event: DragEvent) =>
  ["Files", "text/plain"].some((type) => event.dataTransfer?.types.includes(type));
window.addEventListener("dragover", (event) => {
  if (!isFile(event)) return;
  event.preventDefault();
  $("#drop").hidden = false;
});
window.addEventListener("dragleave", (event) => {
  if (!event.relatedTarget) $("#drop").hidden = true;
});
window.addEventListener("drop", (event) => {
  $("#drop").hidden = true;
  if (!isFile(event)) return;
  event.preventDefault();
  const file = event.dataTransfer!.files[0];
  if (file) void scan(file);
  else takeText(event.dataTransfer!.getData("text/plain"));
});

async function scan(file: File, again = false) {
  const stillWanted = awaitPicture("Opening your picture");
  let pixels: Pixels;
  try {
    pixels = await getPixels(file);
  } catch {
    if (!stillWanted()) return;
    opening = false;
    if (again) return pictureLost("To have it read, add it again.");
    printer.show({
      title: "That file is not a picture",
      tone: "bad",
      lines: [`This browser cannot open ${file.name || "it"} as an image. Try a PNG or JPEG.`],
      actions: [choosePicture, tryExample],
    });
    return;
  }

  if (!stillWanted()) return;
  const { width, height } = pixels;

  const work = async (wanted: () => boolean) => {
    const picture = new Picture(URL.createObjectURL(file), width, height);
    const added: Photo = { file, picture, scanned: null };
    photos.add(added);
    incoming = added;
    if (isEmpty()) photo = null; // there is no puzzle for it to belong to
    showPicture();
    render();
    printer.show({ title: "Reading your picture", tone: "busy", progress: null });
    try {
      const found = await read(added, pixels);
      if (!wanted()) return;
      added.scanned = found;
      picture.locate(found.corners);
      const reading = describeReading(found);
      const turned = describeTurn(found);
      replaceAll(fromLine(found.line, "clue"), "clue", added);

      if (found.status === "unique") {
        const fixed = found.corrections.length;
        const doubts = found.doubtful.length;
        const title = fixed
          ? `Solved, after ${fixed === 1 ? "a correction" : `${fixed} corrections`}`
          : doubts
            ? "Solved, but check the reading"
            : "Read and solved";
        const lines = reading.lines.length
          ? reading.lines
          : ["Every digit read clearly. Compare the clues with your picture to be sure."];
        fillIn(found.solutions[0]!, title, [...turned, ...lines, LEVELS[found.difficulty!]], reading.marks);
      } else if (found.status === "multiple") {
        // Nothing shows that a digit was misread: the puzzle itself may have several answers.
        const { message, marks: problem } = describeProblem(found.line, found);
        marks = new Map([...problem, ...reading.marks]);
        printer.show({
          title: "Read, but more than one answer fits",
          tone: "bad",
          lines: [
            message.lines![0]!,
            ...turned,
            ...reading.lines,
            "Compare the grid with your picture. If a clue is missing, add it and press Solve. If they match, the puzzle itself has several answers.",
          ],
          actions: [
            { label: "Fill in one of them", run: () => fillIn(found.solutions[0]!, "One of several answers", [], new Map(), false) },
          ],
        });
        render();
      } else {
        const { message, marks: problem } = describeProblem(found.line, found);
        marks = new Map([...problem, ...reading.marks]);
        for (const [cell, mark] of problem) if (mark.type === "clash") marks.set(cell, mark);
        const clear = !found.doubtful.length;
        printer.show({
          title: clear ? "Read, but the puzzle has no answer" : "Read, but some digits look wrong",
          tone: "bad",
          lines: [
            `${message.title}.`,
            ...message.lines!.slice(0, 3),
            ...turned,
            ...reading.lines,
            clear
              ? "Every digit was read clearly, so the puzzle itself may have a mistake. Compare the grid with your picture to be sure."
              : "Compare the grid with your picture, fix what is wrong, then press Solve.",
          ],
        });
        render();
      }
      reveal();
    } catch (error) {
      if (!(error instanceof Refused) || !wanted()) throw error;
      printer.show({
        title: "No Sudoku grid found",
        tone: "bad",
        lines: [
          "The whole 9x9 grid needs to be in the picture, with its outer edge showing. A straight, sharp picture helps.",
        ],
        actions: [choosePicture, tryExample],
      });
    }
  };
  // The pixels are handed over to the worker, so trying again means opening the file again.
  await attempt("Reading your picture", work, () => void scan(file, true));
}

/** Have Python read a picture, and keep it to draw on. */
async function read(from: Photo, pixels: Pixels): Promise<Scanned> {
  const mine = { photo: from, read: false };
  given = mine;
  const found = await engine.run("scan", pixels);
  mine.read = true;
  return found;
}

/** Once a picture is no longer being read, go back to the one that the grid came from. */
function stopReading() {
  if (!incoming) return;
  if (isEmpty()) photo = incoming; // it can stay, to copy the clues from
  incoming = null;
  showPicture();
}

function showPicture() {
  const shown = incoming ?? photo;
  const box = $("#picture");
  box.hidden = !shown;
  box.replaceChildren();
  if (shown) {
    const title = shown.scanned ? "Your picture, to check against" : "Your picture";
    box.append(make("h2", "", title), shown.picture.element);
    shown.picture.point(grid.selected);
  }
  releasePictures();
}

/** Let go of the pictures that Undo can no longer bring back. */
function releasePictures() {
  const wanted = new Set([photo, incoming, ...history.map((past) => past.photo)]);
  for (const old of photos) {
    if (wanted.has(old)) continue;
    URL.revokeObjectURL(old.picture.url);
    photos.delete(old);
  }
}

async function save(line: string, from: Photo) {
  await attempt("Drawing the answer", async (wanted) => {
    if (given?.photo !== from || !given.read) {
      // Python has been given another picture or started again since, so it needs this one again.
      const pixels = await getPixels(from.file).catch(() => null);
      if (!wanted()) return;
      if (!pixels) {
        from.lost = true;
        return pictureLost("To save the picture with its answer, add it again.");
      }
      await read(from, pixels);
      if (!wanted()) return;
    }
    const blob = await toPng(await engine.run("draw", line));
    if (!wanted()) return;
    const link = make("a");
    link.href = URL.createObjectURL(blob);
    link.download = `${from.file.name.replace(/\.[^.]*$/, "") || "sudoku"}-solved.png`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
    printer.show({
      title: "Picture saved",
      tone: "good",
      lines: [`Look for ${link.download} in your downloads.`],
      actions: [{ label: "Save it again", run: () => void save(line, from) }],
    });
  });
}

/** A file that has been moved or changed since it was added cannot be opened a second time. */
function pictureLost(remedy: string) {
  printer.show({
    title: "The picture could not be opened again",
    tone: "bad",
    lines: [`The file may have been moved or changed. ${remedy} Your digits are still here.`],
    actions: [choosePicture],
  });
}

// ---------------------------------------------------------------------------------------------
// Loading

const megabytes = (bytes: number) => (bytes / 1e6).toFixed(1);

engine.addEventListener("progress", (event) => {
  const reply = (event as CustomEvent<Reply>).detail;
  if ("tried" in reply) {
    if (generating) printer.progress(null, `${reply.tried} tried so far`);
  } else if ("loading" in reply) {
    const part = reply.done / reply.total;
    if (reply.loading === "solver") {
      $("#engine span").textContent = `Loading the solver: ${Math.floor(part * 100)}%. You can start typing now.`;
      $("#engine").style.setProperty("--done", String(part));
    } else {
      printer.progress(
        part === 1 ? null : part,
        part === 1
          ? "Starting the picture reader"
          : `Getting the picture reader: ${megabytes(reply.done)} of ${megabytes(reply.total)} MB. This only happens once.`,
      );
    }
  }
});

function showEngine() {
  if (engine.state === "loading") given = null; // a new worker has not been given any picture
  document.documentElement.dataset.engine = engine.state;
  $("#engine span").textContent = {
    loading: "Loading the solver. You can start typing now.",
    ready: "The solver is ready. It runs in this browser.",
    broken: "The solver did not load.",
  }[engine.state];
  if (engine.state === "ready") void check();
  if (engine.state === "broken") loadFailed();
}
engine.addEventListener("state", showEngine);

showEngine();
invite();
render();
