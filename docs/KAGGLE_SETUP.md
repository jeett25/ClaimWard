# Kaggle setup for the Phase 4 retrain

Everything needed to run the Phase 4 notebooks, in the order you do it. Written
so it works after a gap of weeks — nothing here depends on remembering a
conversation.

**Nothing in this phase trains on the Mac.** The Mac's jobs are: hold the
decision docs, archive the old weights, and receive the new ones.

---

## 1. One-time account setup

| step | where | note |
|---|---|---|
| Phone-verify the account | kaggle.com → Settings → Phone Verification | **required** for internet access and GPU in notebooks. Without it every notebook fails at `pip install` |
| Check the GPU quota | the Notebook editor's right pane | community reports ~30 GPU-h/week on a rolling window; your account page is the authority |
| Note the accelerator on offer | Notebook → Settings → Accelerator | **P100 may have been retired in Sept 2026.** If you only see `T4 x2`, that is expected — the notebooks pass `--device 0,1` to use both |

## 2. GitHub token

The repo is private, so the notebook clones with a token. Keep it minimal:

1. GitHub → Settings → Developer settings → **Personal access tokens →
   Fine-grained tokens** → Generate new token
2. **Resource owner:** your account · **Repository access:** *Only select
   repositories* → `jeett25/fraud-detection`
3. **Permissions → Repository permissions → Contents: Read-only.** Nothing else.
4. Expiry: 30 days is plenty for this phase.

Read-only is deliberate. A headless overnight run holding a write token to your
own repo is a wider blast radius than this work needs — which is why the
notebooks write results to Kaggle output and you commit them by hand.

## 3. Kaggle Secrets

In any notebook: **Add-ons → Secrets → Add a new secret.** Two entries, named
**exactly** this, because the notebooks read them by name:

| name | value |
|---|---|
| `GITHUB_PAT` | the fine-grained token from step 2 |
| `ROBOFLOW_API_KEY` | Roboflow → Settings → API Keys |

Then **attach both to each notebook** (the toggle beside each secret). A secret
that exists but isn't attached reads back empty, and the first cell asserts on
that rather than failing later.

> Never paste either value into a cell. Notebook source is saved with every
> version, so a pasted key is permanent. Notebook 0 also scrubs the token out of
> git's output and rewrites the remote immediately after cloning, so it cannot
> end up in `.git/config` either.

## 4. Per-notebook settings

Every notebook in this phase:

- **Accelerator:** GPU (`T4 x2` if that's what's offered)
- **Internet:** On
- **Persistence:** Variables and files — off. The notebooks are deliberately
  self-contained; persistence hides state and makes a run unreproducible
- **Environment:** pinned to `ultralytics==8.3.40`, matching `requirements.txt`,
  so a number measured on Kaggle means the same thing on the Mac

## 5. Interactive vs. commit runs — the important one

| | interactive session | **Save Version → Save & Run All (Commit)** |
|---|---|---|
| runs where | tied to your browser tab | **on Kaggle's servers** |
| survives closing the laptop | **no** | **yes** |
| max duration | 12 h | 12 h |
| output | lives in the session | saved as a version, downloadable later |
| needs you present | yes | **no** |

**Anything that runs while you sleep must be a commit run.** An interactive
session dies with the tab, and a 4-hour training run then dies with it.

The consequence, which shapes the notebooks: **a commit run cannot ask you
anything.** Every decision it needs must already be baked in. That's why the
class set is settled in `CLASS_SET_DECISION.md` *before* the ingredients
notebook is written, rather than being chosen from counts at runtime.

Start a commit run, confirm the log is moving, close the tab. In the morning:
Notebook → Output.

## 6. Notebook order

| notebook | what | GPU | when |
|---|---|---|---|
| `00_audit_no_training.ipynb` | leakage, class counts, co-occurrence, merge gate, imgsz, folds | ~none | interactive, ~15–25 min ✅ done |
| `01_baselines.ipynb` | ~10 min | interactive | ✅ done, re-run after the imgsz fix |
| `02_kfold_retrain.ipynb` | ~6–7 h | **commit run**, overnight | 3 arms: spillage@640, FO@512, FO@768 |
| `03_ingredients.ipynb` | ~2–3 h | **commit run** | Roboflow v7, class set computed at runtime |

Notebook 0 must finish first: the rest attach the dataset it saves.

**Notebook 1 measures only what can honestly be measured.** The deployed
spillage weights trained on nearly every source photo, so no held-out data
exists for them and there is no valid score to report — Notebook 1 reproduces
the old split to *demonstrate* the memorisation, and the honest figure comes
from Notebook 2's cross-validation. Foreign object is different: its
`prepare_dataset.py` already grouped by source photo and is seeded, so its
original test split reproduces exactly and its baseline is real. That baseline
is §4.1's missing number, and the model it describes has the most financial
authority in the system.

Notebook 2 trains both small models in one commit run so there is a single
"start it and sleep" step rather than two. It checkpoints `kfold.json` after
every fold and skips remaining work if it nears the 12 h cap, so a timeout still
leaves usable results.

## 7. No dataset handoff — the folds rebuild themselves

**Originally the plan was to save Notebook 0's output as a Kaggle Dataset.
It doesn't work, and it isn't needed.**

*Doesn't work:* **Quick Save persists the notebook but not `/kaggle/working`.**
The saved version's Output tab comes back empty apart from a
`kaggle kernels output` hint, so there is nothing to turn into a Dataset. Only
a full **Save & Run All** persists output files — a 25-minute re-run, including
a second 1.2 GB FoodSeg download, purely to hand over files that cost a minute
to regenerate.

*Isn't needed:* the folds are **deterministic**. `build_folds` groups by source
photo, stratifies on the classes a photo contains and shuffles with **seed 42**,
against **immutable** Roboflow versions (`spill-mcspt` v3, `insect-kuend` v1).
Same inputs, same seed, same folds. Notebooks 1 and 2 each rebuild them in about
a minute from a 33 MB and a 27 MB download.

Verified rather than assumed: Notebook 0's and Notebook 1's `build_folds` were
run against the same export and compared — identical fold assignment, identical
per-split file lists.

So **nothing to attach**, and every notebook still trains and evaluates on
exactly the same split, which is what makes a before/after comparison mean
anything.

> Determinism is doing real work here, so don't break it: changing the seed, the
> fold count, or the stratification silently makes new numbers incomparable with
> old ones.

## 8. Getting results back

Each notebook's last cell writes `results.json` (machine-readable) plus a
`SUMMARY.md` of ready-to-paste markdown tables. In the morning, download the
output folders and the new `best.pt` files, then on the Mac:

1. **Archive first.** Copy the current `best.pt` to
   `backend/<model>/weights_archive/v1_<classes>_<date>.pt` with a `.md`
   sidecar recording its metrics and why it was replaced — `§0` of
   `ML_RETRAINING_NOTES.md`. **Never overwrite `best.pt` in place.** A retrain
   can score worse; it already did once here (0.3142 against 0.3228, correctly
   discarded). Without the old file that comparison is impossible and the
   regression is permanent.
2. Only then copy the new weights in.
3. Work `§6`'s post-retrain checklist — it is mandatory and it is long. The
   `classes.yaml` regeneration and
   `detector_classes.verify_against_weights()` returning `matches: True` are
   the two that cause silent wrongness if skipped.

## 9. Troubleshooting

| symptom | cause |
|---|---|
| saved version's Output tab is empty | Quick Save does not persist `/kaggle/working`. Nothing is lost — see §7, nothing needs persisting |
| `pip install` fails, no network | internet off, or the account isn't phone-verified |
| secret reads back empty | the secret exists but isn't **attached** to this notebook |
| clone fails 403 | PAT lacks *Contents: Read-only*, or the repo wasn't selected under *Only select repositories* |
| Ultralytics hunts for the dataset in an odd folder | its stored `datasets_dir` is stale. `yolo settings` and reset. Also why the generated `data.yaml` files have **no `path:` key** — a relative `path` resolves against that global setting, not the yaml |
| training says `nc=104` | pointed at the old merged `data.yaml` |
| `ImportError: libGL.so.1` | `apt install -y libgl1 libglib2.0-0`. Kaggle images normally have it |
| run died around 12 h | the session cap. Reduce epochs or image size; the ingredients run is sized to land well inside it |

## 8. The ray / RayTune crash

**Symptom.** Training dies at the end of epoch 1, every time:

```
AttributeError: module 'ray.train._internal.session' has no attribute
'_get_session'. Did you mean: 'get_session'?
```

under DDP it arrives dressed up as `ChildFailedError` and then
`CalledProcessError`, which hides the real line.

**Cause.** `ultralytics==8.3.40` registers a RayTune callback on
`on_fit_epoch_end`. It calls `ray.train._internal.session._get_session()`.
Kaggle's image ships a newer `ray` that renamed the function to `get_session()`.
Nothing in this project uses ray; the callback is registered purely because the
package happens to be importable.

**Two fixes that look obvious and do not work.** `pip uninstall -y ray` and
`SETTINGS["raytune"] = False` were both tried first, and both failed. The reason
is in `add_integration_callbacks()`:

```python
if "Trainer" in instance.__class__.__name__:
    from .raytune import callbacks as tune_cb      # at TRAINER creation
```

The callback is **not** registered when `ultralytics` is imported. It is
registered every time a trainer is constructed, by reading the `callbacks`
attribute of the cached `raytune` module. Both the uninstall and the settings
flag are consulted only while that module first imports — after that they are
read from nowhere.

**What does work** is emptying the dict the module hands out:

```python
import ultralytics.utils.callbacks.raytune as _rt
_rt.callbacks = {}
```

Verified against ultralytics 8.3.40 rather than assumed: a fake trainer
registers `on_fit_epoch_end:ultralytics.utils.callbacks.raytune` before the
guard and nothing after it.

The `pip uninstall` and the `SETTINGS` flag are kept as cheap extra layers, but
they are not the fix.

**Pinning ultralytics is still right.** The pin is what makes runs comparable;
the bug is an interaction with Kaggle's image, not a reason to float the version
and change the trainer under us mid-experiment.

## 9. One GPU, deliberately

Kaggle's "T4 x2" makes Ultralytics spawn DDP whenever `device` names both. For
these datasets that is a bad trade — 531 images at batch 16 is 34 steps an
epoch, where gradient sync costs more than it saves — and it turns every error
into a subprocess traceback. The notebooks set `device=0`.

## 10. A failed fold must not end the night

Each fold in `02_kfold_retrain.ipynb` is wrapped so a failure is recorded in
`RESULTS["failed"]`, checkpointed to `kfold.json`, and the loop continues. An
honest 4-fold mean beats an empty results file and a wasted night, which is
exactly what the first attempt produced.


## 11. The two-epoch smoke test

`02_kfold_retrain.ipynb` trains two epochs on one fold and aborts the notebook
if that fails, before the real loop starts.

**Two, not one, and that is the whole point.** The ray crash fires at the *end*
of epoch 1, so a single-epoch check passes and still loses the night. Two epochs
is the shortest run that proves the epoch boundary is survivable.

The first attempt at this run produced five consecutive one-epoch failures in
1.8 minutes. Per-fold error isolation meant the notebook kept going and reported
them instead of dying — which is right — but a smoke test would have stopped it
at the first one and said so.
