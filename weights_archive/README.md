# Archived model weights

Kept because a retrain can score worse, and because the numbers published
against a model are meaningless once that model is gone. Nothing here is
deleted; replacements are added alongside.

| file | model | imgsz | archived | why |
|---|---|---|---|---|
| `spillage_pre-phase4_768_2cls.pt` | spillage | 768 | 2026-12-05 | replaced by the Phase 4 retrain |

## spillage, replaced 2026-12-05

**Published as mAP@50 0.98 — that number does not reproduce.** Notebook 1 scored
these exact weights at **0.7401** on the original split, at the 768 they were
trained for, on data where **63 of 68 test images shared a source photo with
training**. The 0.98 was almost certainly the training loop's best-epoch
validation score, which is a maximum over a noisy sequence and biased upward by
construction.

Replaced by a model with an honest 5-fold grouped cross-validation:
mAP@50 **0.8395 ± 0.056**, and **0.9496 ± 0.031** on the `spill` class alone.

The replacement is not provably *better* — no clean held-out set exists for the
old weights, because it trained on nearly every source photo. It is the only one
of the two that can be described truthfully, and it is trained at 640 rather
than 768.

| `foreign_object_pre-phase4_768_3cls.pt` | foreign object | 768 | 2026-12-05 | replaced by the Phase 4 retrain at 512 |

## foreign object, replaced 2026-12-05

Replaced by a 512-trained model, **not because mAP is higher — it is lower** —
but because mAP is the wrong metric for what this model decides.

| metric | old (768) | new (512) |
|---|---|---|
| mAP@50 | 0.586 (27-image test split) | 0.5005 ± 0.030 (grouped 5-fold, 266 images) |
| `foreign_object` presence recall | 0.200 | **0.338** |
| `insect` presence recall | 0.478 | **0.587** |
| CPU latency | 1.00x | **0.47x** |

The decision engine asks one question of this model: *is there something in the
food?* A missed contaminant sends a real complaint to `MANUAL_REVIEW` with
`safe_conf` 0.000 — in the Phase 4 ladder run, **0 of 16** contaminated photos
produced a correct verdict. Presence recall is therefore the metric that matters,
and 512 is substantially better on it while being 2.15x faster.

The two mAP figures are not comparable: the old 0.586 is one draw from a
27-image split, and the new model trained on those 27 images, so no fair
head-to-head is possible. **Both models are weak in absolute terms.** This is a
choice between two poor detectors on the axis that carries the cost, not a claim
that the problem is solved.

## These files are not in git, and do not need to be

Each `.pt` here is byte-identical to the previous committed version of the
`best.pt` it replaced — verified by sha256 on 2026-12-05. Git is therefore
already the archive, and committing these would add ~36 MB of permanent
duplication to a repository that already carries four 18 MB weights. They are
kept on disk only because recovering from a local file is quicker than
recovering from git when a rollback is urgent.

To recover either weight without this directory, from the commit *before* the
Phase 4 swap:

```bash
# the swap commit is the one titled "Capture LLM usage, add a metrics endpoint"
git log --oneline -- backend/spillage_detect/best.pt
git show <commit-before-the-swap>:backend/spillage_detect/best.pt > rollback.pt
sha256sum rollback.pt   # compare against the table above
```

Remember that `imgsz` travels with the weights. Rolling back a weight without
restoring its resolution — 768 for both of these, against 640 spillage and 512
foreign object now — measures train/test mismatch rather than the model. The
five files per detector that carry it are listed above.
