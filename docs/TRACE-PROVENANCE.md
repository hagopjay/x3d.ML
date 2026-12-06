# Trace runs as X3D: what the stamp proves, and what it does not

17 Oct 2026. Branch `trace-prov`. Written for X3D readers; no hash-chain background assumed. Grades as in DESIGN.md (**C** confirmed by running it, **L** likely, **S** suspected). Code: `src/ingest_trace.py` (library), `src/stamp_run.py` (command), `tests/test_ingest_trace.py`. Run with the x3d_mcp venv python (it has lxml). Where it stands and how to resume: `TRACE-PROV-STATUS.md`.

## The setting

A trace pipeline turns a run of a data system into an animated 3D scene. A **trace** (`x3d-trace/1` JSON: what the engine reported, plus the flag `source.synthetic`) is turned into a **scene** (`.x3d`, built in Blender, exported by X3D Blender I/O). Two runs so far: a Kafka gossip stream that is a simulation (`synthetic: true`) and Wikipedia pageviews read through Google BigQuery (`synthetic: false`). The stamp ties the two files, and the tools between them, into one record written into the scene's own `<head><meta>` lines (x3dprov, DESIGN.md). Each step carries the fingerprint (sha256) of the step before it, so a removed or edited step shows.

```
python src/stamp_run.py TRACE.json SCENE.x3d [--ledger bq-ledger.jsonl]   # writes <root>/out/<scene>.stamped.x3d, never overwrites
python src/stamp_run.py audit STAMPED.x3d TRACE.json --scene SCENE.x3d    # later: do the files still match the record?
```

## What is in the record

| Step | In plain words |
|---|---|
| ingest | which trace and which scene (sha256 and size of each); the trace's `source` block copied word for word (kind, synthetic, engine, where the data came from, BigQuery job ids and bytes, and what was left out and by which rule); every number the scene can show (headline metrics, per-stage metrics, flows, entities, each time series as a short fingerprint); for BigQuery, what the spend ledger says about its jobs |
| transform | which build script (its sha256), which Blender and exporter versions, which parameters, and the hashes of the files the builder left behind (its build report, its render check, the `.blend`; `--evidence`) |
| validate | what the x3d_mcp validator said about the scene (schema and semantic checks), which commit of the validator said it, and the verdict |
| summary | a short roll-up, so the validate step is not the last one (DESIGN.md section 3, limit 1) |

## Four promises the audit checks

`verify()` says the record is intact. `audit` says more: it rebuilds what the record should say from the files on disk and compares, so it also catches a record that is intact but wrong. The four checks fail independently and each has a test that breaks it.

**a. Synthetic stays synthetic.** The flag is copied verbatim and repeated in the summary. The audit refuses any disagreement between trace, record and scene. The scene must carry an uppercase `SYNTHETIC` banner exactly when the flag is true ("NOT SYNTHETIC" is not a claim of synthetic data). A simulator (`kafka-sim`) cannot be stamped as `false`, and a missing or non-boolean flag is refused at ingest. Fails when: a record says false for a synthetic trace or the reverse; the trace is edited after stamping; a synthetic scene has no banner; a real scene wears one.

**b. The numbers are the trace's numbers.** Every number the record claims is compared with the trace file as it is now, and the audit names the one that moved: `claims.metrics.peak_lag_messages: record 2791 vs source 2792`. The `source` block counts too, so the omission rule of the BigQuery trace (`data.omitted_by_rule`, two titles left out of the labelled entities) is part of what is audited.

**c. The scene is the scene that was stamped.** Edit the stamped scene (move a node, change a size) and `verify()` says `stale`. Give the audit the unstamped scene and it also compares its bytes, which catches edits that leave the geometry alone (a comment, whitespace). Give it only the stamped file and it says that the byte comparison was not possible.

**d. BigQuery stayed in budget, on public data** (`kind: bigquery` only). The audit fails unless: the dataset is under `bigquery-public-data`; every job id of the trace is in `ledger/bq-ledger.jsonl` and closed out with bytes billed; no query billed more than 10 GB (every ledger row, not only this trace's); the ledger total is at most 50 GB (decimal GB; a query launched but never closed out counts at its cap, a dry run costs nothing); the trace's SQL hashes and its total billed bytes match the ledger rows of its own jobs. Rows that bill without a job id (the back-filled `pre-ledger-metadata-queries`, 20,971,520 bytes) are listed as an accepted exception, counted in the total, and never fail the audit.

### Measured (C, the two real runs: real traces, real scenes, real ledger; `runs/trace-prov-2026-10-18/RESULT.md`)

The Kafka scene (752,673 B) and the BigQuery scene (502,624 B) each became a 4-step chain (about 25 KB of record) that `verify()` and `audit` pass; x3d_mcp says valid with 0 semantic errors. Edits were made on copies only:

| What was done | `verify()` | `audit` |
|---|---|---|
| nothing (Kafka, BigQuery) | verified | verified; BigQuery lists the one exception |
| one metric edited in a copy of the Kafka trace | verified | evidence-mismatch, names `claims.metrics.peak_lag_messages` |
| `synthetic` flipped to false in a copy of the Kafka trace | verified | violation `[a]` |
| `data.omitted_by_rule.count` edited in a copy of the BigQuery trace | verified | evidence-mismatch, names it |
| one query's `bytes_billed` set to 10 GB + 1 in a copy of the ledger | verified | violation `[d]` |
| one query's row removed from a copy of the ledger | verified | violation `[d] job ...: not in the ledger` |
| ONE byte of a copy of the stamped Kafka scene | stale | stale |
| ONE extra space in a copy of the unstamped Kafka scene | verified | evidence-mismatch, names `scene.bytes` and `scene.file_sha256` |

`verify()` stays `verified` after a trace edit on purpose: the record cannot see a file it does not carry. That is what the audit is for. Exit codes of `stamp_run.py`: 0 clean, 1 audit failed, 2 refused (bad trace, no build script, output exists).

## What the stamp does not prove

- **That the data or the physics are right.** It proves which bytes and which tools. A simulator's lag spike is the model's output; a BigQuery number is BigQuery's. Synthetic data is labelled, not validated.
- **That the scene draws the numbers faithfully.** It proves the trace and the scene are the files that were stamped and that the scene passed the validator. It does not read the scene's text or geometry against the trace, and does not render it. A scene can match its hash and still draw the wrong bar.
- **That the build facts are true.** The script hash and the exporter's `generator` meta are witnessed. The Blender version, the exporter version and the parameters are declared by whoever built the scene (a declared exporter version that disagrees with the generator meta is flagged).
- **That the ledger is Google's bill.** It is the pipeline's own log of the queries it ran.
- **That the trace was produced honestly upstream.** The record starts at the trace file.
- **Tamper-proofing.** There is no signature (DESIGN.md): the record catches accidents and pipeline gaps. Someone who edits everything and re-stamps passes. Signing is the next step.
- **Everything a viewer reads.** The trace's `notes` (the caveats shown to the viewer) are not claimed yet; deleting one changes the trace's sha256 but is not named.

## Reading an audit (C, the real BigQuery run)

```
verify: verified (4 steps)
audit:  verified
  a synthetic flag  ok
  b trace numbers   ok
  c scene file      ok
  d bigquery ledger ok
  exception: ledger row 'pre-ledger-metadata-queries': 20971520 bytes billed with no job id or sql hash (accepted exception; counted in the 50 GB total)
  not checked: blender version, exporter version and build params: declared by the builder, nothing on disk to compare
```

`audit` status is one of `verified`, `evidence-mismatch` (a record or a file moved), `violation` (check a or d failed), or a `verify()` status (`stale`, `broken-chain`, `no-record`). It always lists what it could not check.

## A limit found on the way

`x3dprov.add_step` injects the record with `re.sub`, which reads a backslash in a step as an escape: `a\b` is stored as `a<BS>` and `verify()` still says `verified`; `x\dy` or a newline leaves a record that cannot be parsed (C, 3-line probe). `ingest_trace` reads every step back and refuses to stamp one that changed, so such a title stops a stamp instead of corrupting it. The fix is one line in the core (a function as the replacement); it needs the owner's OK and is not made here. Older chains with such strings may be affected (S).
