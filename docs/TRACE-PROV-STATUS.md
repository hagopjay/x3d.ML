# Trace provenance: where it stands (branch `trace-prov`)
First written 2026-10-17 ~22:40 PDT during a wind-down, updated 2026-10-18 after the real scenes landed. Branch `trace-prov` is cut from `feat/suite-physics-provenance` (92295e8, what open PR #5 is built from). Nothing pushed, no PR, `main` untouched, `x3dprov.py` unchanged. Page for readers: `TRACE-PROVENANCE.md`; the real runs: `runs/trace-prov-2026-10-18/RESULT.md`.

## Done
- `src/ingest_trace.py`: one x3dprov chain on the scene: **ingest** (sha256 + size of trace and scene, the trace's whole `source` block verbatim, `claims` = the numbers a scene can show, for `bigquery` the ledger rows of its jobs) -> **transform** (build script sha256, Blender, exporter, params, and the builder's own files by hash as `evidence`) -> **validate** (x3d_mcp XSD + semantic, validator commit, verdict) -> **summary**. `audit_trace()` = `verify()` + the four invariants a to d + a rebuild-from-sources diff that names the leaf + what it could not check + accepted exceptions. a: synthetic flag equal in trace, chain and scene banner; b: claimed numbers == trace file; c: scene bytes and content == file on disk; d (bigquery): public dataset, every job id closed out in `ledger/bq-ledger.jsonl`, <= 10 GB per query, <= 50 GB total, SQL hashes and billed bytes agree with the trace.
- `src/stamp_run.py`: `stamp_run.py TRACE SCENE [--ledger P] [--out P] [--build-script P] [--blender-version S] [--exporter-version S] [--param K=V] [--evidence NAME=PATH] [--validator-json F] [--root D]` and `stamp_run.py audit STAMPED TRACE [--scene S] [--ledger P] [--no-revalidate]`. Never overwrites; exit 0 clean, 1 audit failed, 2 refused.
- `tests/test_ingest_trace.py`: 60 tests, all pass (the real-Kafka test runs now that the scene exists); whole suite 77 passed on the x3d_mcp venv.
- Docs: `docs/TRACE-PROVENANCE.md` (plain language: what the stamp proves and does not), `docs/LOG.md` entries, README section.
- **Real runs stamped (2026-10-18):** `scenes/kafka-gossip.x3d` (synthetic) and `scenes/bq-wikipedia.x3d` (real, 2 BigQuery jobs) -> `scenes/stamped/*.stamped.x3d` under the pipeline root: both `verify()` verified, audit verified (BigQuery: ledger audit ok, the `pre-ledger-metadata-queries` row printed as the accepted exception), x3d_mcp valid; seven tamper edits on copies all caught. Hashes, commands and outputs: `runs/trace-prov-2026-10-18/`.

## Not done
- No push and no PR (policy: the parent asks the user). A PR title and body were drafted in the final report of the session.
- Not claimed by the chain: the trace's `notes` (the caveats shown to the viewer: deleting the SYNTHETIC note changes `trace.sha256` but is not named) and whether the numbers drawn or printed in the scene equal the trace (no text or render check; the builder's own `audit_numbers.py` and render check are hashed as evidence, not read).
- No signing (DESIGN.md): tamper evidence for accidents and pipeline gaps, not proof against someone who re-stamps.

## Re-run
```bash
cd ~/Projects/x3d/x3d.ML && git checkout trace-prov
PY=~/Projects/x3d/x3d_mcp/.venv/bin/python; R=~/Projects/x3d/work/trace-pipeline
$PY -m pytest tests -q                                                           # 77 passed
$PY src/stamp_run.py audit $R/scenes/stamped/bq-wikipedia.stamped.x3d $R/traces/bq-wikipedia.trace.json --scene $R/scenes/bq-wikipedia.x3d --ledger $R/ledger/bq-ledger.jsonl --root $R
```
The stamp commands (Blender string probe, `--param`, `--evidence`) are in `runs/trace-prov-2026-10-18/RESULT.md`. A stamp needs `scripts/scene/trace_to_scene.py` (or `--build-script`) and the x3d_mcp checkout (`X3D_MCP`, default `~/Projects/x3d/x3d_mcp`, or `--validator-json`).

## Unsure / to decide
- **x3dprov.add_step corrupts strings with a backslash or a control character** (Confirmed by a 3-line probe): `_inject_meta` calls `re.sub(r"</head>", metas + "</head>", ...)`, so a backslash in a step's JSON is read as a replacement escape: `a\b` is stored as `a<BS>`, `x\dy` or a newline leave a record that cannot be parsed (the next `add_step` or `summary()` raises), and `verify()` still says `verified` after the first kind. `ingest_trace._add` reads every step back and refuses to stamp a changed one (tested), so a Wikipedia title with a backslash would stop a stamp rather than corrupt it. The one-line core fix is `lambda m: metas + "</head>"` as the replacement; it needs the owner's OK (core code), so it is not made. Suspected, unchecked: chains made earlier by `ingest_runs.py` / `stamp_gpu_phase.py` with such strings are affected.
- An invalid scene is recorded as `invalid` and still audits clean (the record is honest; the verdict is for the reader). Decide whether `stamp_run` should exit non-zero on `invalid` (`--require-valid`).
- GB is read as 10^9 (stricter than GiB): a query billed 10.0 to 10.74 GB would fail here. The parent's caps (`cap_bytes`, about 1.1 x dry run) sit on `planned` rows only; they are not paired with `done` rows, so there is no "billed <= own cap" check. A launched query with no `done` row counts at its cap. The trace's `bytes_billed` must equal the sum over its own jobs (10,837,032,960 = 5,730,467,840 + 5,106,565,120 on the real files), not the whole ledger.
- Build facts: the Blender string is probed from the binary the build script names and is declared; the exporter version comes from the scene's own generator meta (witnessed); params are declared; the builder's report, render check and `.blend` are hashed and re-hashed. The sidecar `<scene stem>.build.json` is still read if present (the real builder's `out/scene/<name>.build.json` is a different format and goes in as evidence).
- The validator is imported (the functions behind `validate_x3d` / `validate_semantic`), not driven through the stdio server; identity = git sha of `$X3D_MCP` (shared checkout, HEAD can move). `audit` re-runs it only when HEAD equals the recorded sha, else it says "not re-run".
- The audit checks a run against the ledger as it is now: it may grow, but the rows of the run's own jobs may not change.
