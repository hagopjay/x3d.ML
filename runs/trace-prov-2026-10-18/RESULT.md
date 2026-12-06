# Trace runs stamped for real: kafka-gossip (synthetic) and bq-wikipedia (real BigQuery)

18 Oct 2026, branch `trace-prov`. `$R` = `~/Projects/x3d/work/trace-pipeline`. Grades as in DESIGN.md: everything below was run (**C**). The stamped scenes are not committed (0.5 and 0.8 MB: path + sha256 below); the whole chains are in `*.steps.json`; the audit outputs are in `audits-and-tamper.txt`. The scenes, traces and ledger were re-hashed after the tamper checks and again hours later: unchanged.

## Files (sha256)

| file | bytes | sha256 |
|---|---|---|
| `$R/traces/kafka-gossip.trace.json` | 49,507 | `3e85b454890bcbc87a9ce74be0bdda8303a386e8237aab04c33ffe0d0813af30` |
| `$R/traces/bq-wikipedia.trace.json` | 26,056 | `0ed4d871f59728951c05814a819ba6dd91e52b342d6587afaa59a6d6ee79d1ea` |
| `$R/scenes/kafka-gossip.x3d` | 752,673 | `f4d174ae72e12c4a77df3c46d3c7fb0b30a1aaa515a384d1108e64d135f48ca8` |
| `$R/scenes/bq-wikipedia.x3d` | 502,624 | `c4be8bef6442557468c462d0cda0648b1e385481b184c368ac86003551508c6a` |
| `$R/ledger/bq-ledger.jsonl` | 2,098 | `530cf5a5d0b9e193aac0a500670aa9850e5450f44d76ffe02304b776b58d730f` |
| `$R/scripts/scene/trace_to_scene.py` | 70,446 | `b79d16d7acbbe352bc1c6187e093a8248ba603c14878697f5d0733675ef301e2` |
| `$R/scenes/stamped/kafka-gossip.stamped.x3d` | 778,105 | `8a76e6aa913bcf822c05f34c05fdda2afaadc731b3f11436c8e743b1789ef36f` |
| `$R/scenes/stamped/bq-wikipedia.stamped.x3d` | 527,094 | `7028aef43b32fe07f1083f0d699a55a74d56951e1ff03fd0256115485e0d9344` |

## Commands (x3d.ML checkout, x3d_mcp venv python; `N` is `kafka-gossip` or `bq-wikipedia`)

```bash
BL=$(/Applications/Blender.app/Contents/MacOS/Blender --version | sed 's/\t//g' | grep -E "^Blender|^build date|^build hash" | paste -sd';' -)
python src/stamp_run.py $R/traces/$N.trace.json $R/scenes/$N.x3d --out $R/scenes/stamped/$N.stamped.x3d --blender-version "$BL" \
  --param step=1 --param frames=360 --param fps=24 --param amb_total=140 --param max_kb=900 --param compact=true \
  --evidence build_report=out/scene/$N.build.json --evidence render_check=out/scene/$N.render.json --evidence blend=scenes/$N.blend --ledger $R/ledger/bq-ledger.jsonl
python src/stamp_run.py audit $R/scenes/stamped/$N.stamped.x3d $R/traces/$N.trace.json --scene $R/scenes/$N.x3d --ledger $R/ledger/bq-ledger.jsonl --root $R
```

## Result

| | kafka-gossip | bq-wikipedia |
|---|---|---|
| `source.kind`, `synthetic` | kafka-sim, **true** | bigquery, **false** |
| chain | 4 steps, `verify()` verified | 4 steps, `verify()` verified |
| audit | verified: a, b, c ok; d n/a | verified: a, b, c, d ok |
| x3d_mcp `fa0b389` | valid: XSD 4.0, 0 semantic errors, 0 warnings | valid: XSD 4.0, 0 semantic errors, 0 warnings |
| claims in the chain | 19 channels, 10 entities, 80 flows, 22 metrics, 22 stages | 10 channels, 38 entities, 11 flows, 11 metrics, 9 stages |
| stamped scene | 778,105 B (scene + 25,432 B of record) | 527,094 B (scene + 24,470 B of record) |

BigQuery ledger audit (d): job `x3d_q1_rising_1792300697` (5,730,467,840 B billed) and `x3d_q2_hourly_1792300758` (5,106,565,120 B) are both in `ledger/bq-ledger.jsonl`, closed out, each under 10 GB; their sum is the trace's `provenance.bytes_billed` (10,837,032,960); the trace's two `query_sql_sha256` match the ledger rows; `data.origin` is under `bigquery-public-data`; the ledger holds 7 rows and 10,858,004,480 B billed (10.86 GB of 50 GB). The audit prints the one accepted exception, which is also in the chain (`ledger.at_stamp.unattributed`): `pre-ledger-metadata-queries`, 20,971,520 B billed, no job id, no sql hash; it counts in the total and does not fail the audit. The trace's `data.omitted_by_rule` (2 violence-related titles kept out of the labelled entities) is in the ingest step verbatim and audited.

Transform step (both runs): build script `scripts/scene/trace_to_scene.py` sha256 `b79d16d7acbbe352...`; Blender `Blender 5.1.0;build date: 2026-03-17;build hash: adfe2921d5f3` (probed from the binary `run_all.sh` uses, declared); exporter `X3D Blender I/O v2.6.1` (the scene's own generator meta, witnessed); params {"amb_total": 140, "compact": true, "fps": 24, "frames": 360, "max_kb": 900, "step": 1} (declared); evidence files hashed and re-hashed by the audit:
Kafka:
  - `blend`: `scenes/kafka-gossip.blend`, 200,848 B, sha256 `9cb171940738a599...`
  - `build_report`: `out/scene/kafka-gossip.build.json`, 2,362 B, sha256 `66e2e39824efe37a...`
  - `render_check`: `out/scene/kafka-gossip.render.json`, 2,565 B, sha256 `0483a45f38ec0c42...`
BigQuery:
  - `blend`: `scenes/bq-wikipedia.blend`, 193,305 B, sha256 `122a16ad42209383...`
  - `build_report`: `out/scene/bq-wikipedia.build.json`, 2,205 B, sha256 `52f0706abab5847c...`
  - `render_check`: `out/scene/bq-wikipedia.render.json`, 1,918 B, sha256 `33709a111abed386...`

## Tamper checks on COPIES of the real artefacts

| # | edit | `verify()` | `audit` | what it names |
|---|---|---|---|---|
| K1 | trace copy: `metrics.peak_lag_messages` 2791 -> 2792 | verified | evidence-mismatch | `[b] claims.metrics.peak_lag_messages: record 2791 vs source 2792` |
| K2 | trace copy: `synthetic` -> false (Kafka) | verified | violation | `[a] source.kind 'kafka-sim' is a simulator, so source.synthetic must be true` |
| K3 | ONE byte of a stamped-scene copy (`7.840000` -> `7.840001`) | stale | stale | `file content differs from last recorded output` |
| K4 | ONE extra space (whitespace only) in a copy of the unstamped scene | verified | evidence-mismatch | `[c] scene.bytes: record 752673 vs source 752674` and `scene.file_sha256` |
| B1 | trace copy: `data.omitted_by_rule.count` 2 -> 0 | verified | evidence-mismatch | `[b] source.data.omitted_by_rule.count: record 2 vs source 0` |
| B2 | ledger copy: q1 `bytes_billed` -> 10 GB + 1 | verified | violation | `[d] ledger job x3d_q1_rising_...: bytes_billed 10000000001 > 10000000000 (10 GB per query)` |
| B3 | ledger copy: q2's `done` row removed | verified | violation | `[d] job x3d_q2_hourly_...: not in the ledger` |

K4 shows what the byte hash adds: the whitespace edit leaves the scene's content hash alone (so `verify()` cannot see it); the audit sees it when it is given the unstamped scene.

## Limits
- The chain does not read the scene against the trace. The scene builder's own number and render checks (`out/scene/*.render.json`, `audit_numbers.py`) are hashed as evidence, not interpreted.
- The Blender string was probed when stamping, from the binary the build script names; whether that binary built these exact scenes is declared, not witnessed.
- A stamped run is checked against the ledger as it is now; the ledger may grow, the rows of the run's own jobs may not change.
