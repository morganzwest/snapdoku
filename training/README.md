# Training the digit reader

Everything here runs on the CPU. Install the extras first: `pip install -e ".[dev,vision,train]"`.

| Step | Command |
|---|---|
| Download the fonts | `python training/fonts.py` |
| Look at some boards | `python training/render.py --count 36` |
| Train and export | `python training/train.py` |
| Measure on unseen fonts and real photos | `python training/evaluate.py` |
| The published figures | `python training/evaluate.py --seed 2 --boards 2400 --save` |
| Redraw the test boards | `python training/fixtures.py` |

- **`fonts.json`** pins every font to one commit of [google/fonts](https://github.com/google/fonts),
  with its SHA-256, licence and copyright line. The font files are not committed.
- **Splits are by family.** `train` fonts make the training data. `val` fonts choose settings and
  calibrate the confidence. `test` fonts are only for the final figures. Families that share digit
  shapes, such as Lato and Carlito, stay together.
- **Glyphs come from the real pipeline.** Boards are rendered and then cut up by the same code that
  reads a user's image, so the model learns from what it will be given.
- **`run.json`** records the seed, settings, package versions and results of the last run.
- **`evaluation.json`** holds the published figures, written by the last command in the table. They
  cover reading, the answers after solving, confidence, timing and the real photos, and they list
  every image that was not read perfectly. `evaluate.py` explains what each figure counts.

Rendered photos are not proof that real ones work. Only six real photos were found that could be
used, so treat support for photos as experimental.
[SOURCES.md](../tests/data/vision/photos/SOURCES.md) lists them. The lowest score at which a grid is
accepted was looked at again after one of them was misread, so they are not a fully independent test.
