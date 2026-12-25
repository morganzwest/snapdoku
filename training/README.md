# Training the digit reader

Everything here runs on the CPU. Install the extras first: `pip install -e ".[dev,vision,train]"`.

| Step | Command |
|---|---|
| Download the fonts | `python training/fonts.py` |
| Look at some boards | `python training/render.py --count 36` |
| Train and export | `python training/train.py` |
| Measure on unseen fonts | `python training/evaluate.py` |
| Measure on real photos | `python training/evaluate.py --photos` |
| Redraw the test boards | `python training/fixtures.py` |

- **`fonts.json`** pins every font to one commit of [google/fonts](https://github.com/google/fonts),
  with its SHA-256, licence and copyright line. The font files are not committed.
- **Splits are by family.** `train` fonts make the training data. `val` fonts choose settings and
  calibrate the confidence. `test` fonts are only for the final figures. Families that share digit
  shapes, such as Lato and Carlito, stay together.
- **Glyphs come from the real pipeline.** Boards are rendered and then cut up by the same code that
  reads a user's image, so the model learns from what it will be given.
- **`run.json`** records the seed, settings, package versions and results of the last run.
