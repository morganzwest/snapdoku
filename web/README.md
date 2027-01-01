# The web page

A static page that runs the `snapdoku` package in the browser with [Pyodide](https://pyodide.org).
It has no server and no framework. Pictures are read in the browser and are never uploaded, and
`tests/picture.spec.ts` checks that.

You need Python 3.11 or later and Node 24. Run these in this folder:

| Command | What it does |
|---|---|
| `npm ci` | Install the build tools |
| `npm run dev` | Build the wheel and start the page at `/snapdoku/` |
| `npm run build` | Build the wheel and the page into `dist/` |
| `npm test` | Test the built page (first run `npx playwright install chromium`) |
| `npm run measure` | Measure the built page and write `measurements.json` |
| `npm run screenshots` | Take the pictures in `screenshots/` |
| `node scripts/make-pictures.mjs` | Redraw the example and the test pictures |

Pull requests run the build and the tests. A push to `master` publishes the page once those and the
Python tests have passed.

- **`src/bridge.py`** is the only Python here. It passes JSON between the page and the package.
- **`src/worker.ts`** loads Pyodide in a worker: the solver first, and NumPy, Pillow and OpenCV only
  when a picture is added.
- **`src/main.ts`** holds the state of the page.
- **`src/performance.ts`** draws the panel behind "Show performance". Its figures are measured only when
  it is opened, and it compares them with `../benchmarks/results.json`.

The fonts are Azeret Mono, Libre Franklin and Shantell Sans, all under the SIL Open Font License.
