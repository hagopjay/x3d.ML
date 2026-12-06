"""Stamp a trace-pipeline run (an x3d-trace/1 file + the scene exported from it) with an x3dprov chain on the scene itself (docs/TRACE-PROVENANCE.md).
  ingest     trace + scene sha256/size, the trace's source block verbatim (kind, synthetic, engine, origin, provenance incl. BigQuery job ids and bytes),
             and the numbers the scene shows (metrics, per-stage metrics, flows, entities, per-channel series digests) as "claims"
  transform  the scene build: build-script sha256, Blender version, exporter version, build parameters, hashes of the builder's own reports (evidence)
  validate   x3d_mcp XSD + semantic results on the scene (verdict valid / invalid; an honest invalid record still audits clean)
  summary    redundant roll-up so validate has a successor (DESIGN.md section 3, limit 1)
audit_trace() = verify() plus four honesty invariants, each of which has a test that breaks it (tests/test_ingest_trace.py):
  a  the trace's source.synthetic == the chain's (ingest and summary) == what the scene says (an uppercase SYNTHETIC banner iff synthetic)
  b  every number the chain claims from the trace still equals the trace file on disk (names the metric / stage / flow / channel)
  c  the scene the chain hashed is the scene on disk (verify() says 'stale' for content edits; the byte hash also sees comment and whitespace edits)
  d  kind bigquery: origin under bigquery-public-data, every job id in the ledger, bytes_billed <= 10 GB per query, ledger total <= 50 GB
x3dprov is used as is (add_step / verify / summary). Run with a python that has lxml (and the x3d_mcp checkout for the validate step), e.g. x3d_mcp/.venv/bin/python.
CLI: stamp_run.py"""
import sys, os, re, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import x3dprov as P
import ingest_runs as R

SCHEMA = "x3d-trace/1"
SYNTHETIC_KINDS = {"kafka-sim"}                            # a simulator's output is synthetic by definition (TRACE_SCHEMA.md rule)
BANNER = re.compile(r"(?<!NOT )(?<!NON-)(?<!NON )\bSYNTHETIC\b")   # the visible label the schema demands; "NOT SYNTHETIC" is not a claim of synthetic data
PUBLIC, GB = "bigquery-public-data", 10 ** 9
PER_QUERY_CAP, LEDGER_CAP = 10 * GB, 50 * GB               # user-approved 18 Oct 2026 (TRACE_SCHEMA.md); decimal GB, the stricter reading
X3D_MCP = os.environ.get("X3D_MCP", os.path.expanduser("~/Projects/x3d/x3d_mcp"))
SCRIPT_REL, LEDGER_REL = "scripts/scene/trace_to_scene.py", "ledger/bq-ledger.jsonl"
OPS = ["ingest", "transform", "validate", "summary"]
LEDGER_FIELDS = {"event": ("event",), "name": ("name",), "sql_sha256": ("sql_sha256",), "job_id": ("job_id",), "dry_run_bytes": ("dry_run_bytes",),
                 "cap": ("cap_bytes", "cap"), "bytes_billed": ("bytes_billed",), "dry_only": ("dry_only",)}
FACT_FIELDS = ("name", "sql_sha256", "dry_run_bytes", "cap", "bytes_billed")
ABSENT = type("Absent", (), {"__repr__": lambda s: "<absent>"})()


def default_root(trace_path):
    """The pipeline root (TRACE_SCHEMA.md): the parent of traces/, else the trace's own directory."""
    d = os.path.dirname(os.path.abspath(trace_path))
    return os.path.dirname(d) if os.path.basename(d) == "traces" else d


# ---- trace + scene facts ------------------------------------------------------------------------------------------------

def load_trace(path):
    """The trace, refused unless it is x3d-trace/1 with an honest synthetic flag (required, a bool, true for a simulator)."""
    t = json.load(open(path, encoding="utf-8"))
    src = t.get("source") if isinstance(t, dict) else None
    if not isinstance(src, dict) or t.get("schema") != SCHEMA:
        raise ValueError(f"{os.path.basename(path)}: not an {SCHEMA} trace")
    if not isinstance(src.get("synthetic"), bool):
        raise ValueError("source.synthetic is required and must be true or false (TRACE_SCHEMA.md); never omitted")
    if src.get("kind") in SYNTHETIC_KINDS and src["synthetic"] is not True:
        raise ValueError(f"source.kind {src['kind']!r} is a simulator, so source.synthetic must be true (trace says false)")
    return t


def _digest(v):
    return R._sha(P._dumps(v))[:16]


def _keyed(rows, key):
    """{key: value} with '#n' on a repeated key, so every claim has a name an audit can print."""
    out = {}
    for row in rows:
        k = key(row); n = 1
        while (k if n == 1 else f"{k}#{n}") in out:
            n += 1
        out[k if n == 1 else f"{k}#{n}"] = row
    return out


def trace_claims(t):
    """The numbers a scene built from the trace can show, named; series are digests (n, 16 hex, max) per channel."""
    ser = t.get("series") or {}
    pick = lambda d, ks: {k: d.get(k) for k in ks}
    nums = lambda v: [x for x in v if isinstance(x, (int, float)) and not isinstance(x, bool)]
    return {"time": t.get("time"), "metrics": t.get("metrics") or {},
            "stages": {k: {**pick(s, ("kind", "layer", "start_s", "end_s", "parallelism")), "metrics": s.get("metrics") or {}}
                       for k, s in _keyed(t.get("stages") or [], lambda s: str(s.get("id"))).items()},
            "flows": {k: pick(f, ("records", "bytes", "start_s", "end_s")) for k, f in _keyed(t.get("flows") or [], lambda f: f"{f.get('from')}>{f.get('to')}").items()},
            "entities": {k: {**pick(e, ("label", "value", "rank", "stage")), "series": _digest(e["series"]) if e.get("series") else None}
                         for k, e in _keyed(t.get("entities") or [], lambda e: str(e.get("id"))).items()},
            "series": {"t": [len(ser.get("t") or []), _digest(ser.get("t") or [])],
                       "channels": {c: [len(v), _digest(v), max(nums(v), default=None)] for c, v in (ser.get("channels") or {}).items()}}}


def scene_facts(raw, name=None, stamped_ok=False):
    """Facts about a scene file's bytes. Refuses a scene that already carries a record (stamp the unstamped export) or has no <head>
    (add_step would have to create one, and the pre-stamp bytes could no longer be told apart)."""
    text = raw.decode("utf-8"); stamped = bool(P._META_RE.search(text))
    if stamped and not stamped_ok:
        raise ValueError("scene already carries an x3dprov record; stamp the unstamped export")
    if not stamped and "</head>" not in text:
        raise ValueError("scene has no <head>...</head>; the Blender X3D exporter always writes one")
    bare = P._META_RE.sub("", text); gen = re.search(r"""<meta\s+name=(["'])generator\1\s+content=(["'])(.*?)\2""", bare)
    return {"file": name, "file_sha256": None if stamped else R._sha(raw), "bytes": None if stamped else len(raw), "content_sha256": P.content_hash(text),
            "says_synthetic": bool(BANNER.search(bare)), "generator": gen and gen.group(3)}


# ---- build + validate facts ---------------------------------------------------------------------------------------------

def evidence_facts(root, evidence):
    """{name: {path (relative to root), sha256, bytes}} for files the builder left behind (its build report, its render check); a missing file is refused."""
    out = {}
    for name, p in (evidence or {}).items():
        p = p if os.path.isabs(p) else os.path.join(root, p)
        if not os.path.isfile(p):
            raise FileNotFoundError(f"evidence file not found: {p}")
        out[name] = {"path": os.path.relpath(p, root), "sha256": R.file_sha(p), "bytes": os.path.getsize(p)}
    return out


def resolve_build(root, scene_path, script=None, blender=None, exporter=None, params=None, evidence=None):
    """Build facts: flags win over <scene stem>.build.json (written by the builder, optional) over defaults. Blender, exporter and params are
    DECLARED by whoever builds; the script and the evidence files are hashed. A missing script or evidence file is refused (a null hash would look like a record)."""
    side = os.path.splitext(scene_path)[0] + ".build.json"
    d = json.load(open(side)) if os.path.exists(side) else {}
    script = script or d.get("script") or os.path.join(root, SCRIPT_REL)
    script = script if os.path.isabs(script) else os.path.join(root, script)
    if not os.path.isfile(script):
        raise FileNotFoundError(f"build script not found: {script} (pass --build-script)")
    return {"script": script, "script_rel": os.path.relpath(script, root), "blender": blender or d.get("blender"), "exporter": exporter or d.get("exporter"),
            "params": {**(d.get("params") or {}), **(params or {})}, "evidence": evidence_facts(root, evidence)}


def _section(report, name):
    m = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % name, report, re.S | re.M)
    return m.group(1) if m else ""


def validate_scene(text, tree=None):
    """XSD + semantic results from the functions behind x3d_mcp's validate_x3d / validate_semantic tools (src/tools/validate_tool.py wraps them);
    the checkout's git sha is the validator's identity."""
    tree = tree or X3D_MCP
    if not os.path.isdir(os.path.join(tree, "src", "validation")):
        raise FileNotFoundError(f"x3d_mcp checkout not found at {tree} (set X3D_MCP, or pass --validator-json)")
    sys.path.insert(0, os.path.join(tree, "src"))
    try:
        from validation.validate import validate_xml
        from validation.semantic import validate_semantic
    finally:
        sys.path.pop(0)
    x, rep = validate_xml(text), validate_semantic(text); repo = R.git_ref(tree)
    codes = lambda s: sorted(set(re.findall(r"\*\*\[([\w-]+)\]\*\*", s)))
    n = lambda w: int((re.search(r"(\d+) %s\(s\)" % w, rep) or [0, 0])[1])
    return {"validator_ref": repo and repo["sha"], "repo": repo,
            "xsd": {"valid": bool(x.get("valid")), "schema_version": x.get("schema_version"), "n_errors": len(x.get("errors") or []), "errors": [e[:200] for e in (x.get("errors") or [])[:3]]},
            "semantic": {"errors": n("error"), "error_codes": codes(_section(rep, "Errors")), "warnings": n("warning"), "report_sha256": R._sha(rep)}}


def _validation_from_record(rec):
    return {k: rec.get(k) for k in ("validator_ref", "repo", "xsd", "semantic")}


# ---- the ledger ---------------------------------------------------------------------------------------------------------

def _jid(j):
    return str(j).split(":")[-1].split(".")[-1]              # project:US.job -> job; ids hold only letters, digits, _ and -


def _int(v):
    try:
        return None if v is None or isinstance(v, bool) else int(v)
    except (TypeError, ValueError):
        return None


def read_ledger(path):
    """-> (rows, bad line numbers). The parent's bq-ledger.jsonl is an append-only event log: "planned" rows (sql_sha256, dry_run_bytes, cap_bytes,
    dry_only) are written before a query and a "done" row (job_id, bytes_billed ...) after it; field names and aliases in LEDGER_FIELDS."""
    rows, bad = [], []
    for i, line in enumerate(open(path, encoding="utf-8"), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            r = None
        if not isinstance(r, dict):
            bad.append(i); continue
        row = {k: next((r[a] for a in al if r.get(a) is not None), None) for k, al in LEDGER_FIELDS.items()}
        jid = row["job_id"]                                   # prose in job_id (the back-filled pre-ledger row) is not a job id: None, see unattributed()
        row.update({k: _int(row[k]) for k in ("dry_run_bytes", "cap", "bytes_billed")}, job_id=_jid(jid) if isinstance(jid, str) and re.fullmatch(r"[\w\-:.]+", jid) else None)
        rows.append(row)
    return rows, bad


def unattributed(rows):
    """Billed "done" rows with no job id (the parent's back-filled pre-ledger metadata queries): an accepted exception, named in the chain and in
    every audit, counted in the 50 GB total, never a failure."""
    return [{"name": r["name"], "bytes_billed": r["bytes_billed"]} for r in rows if r["event"] == "done" and r["job_id"] is None and r["bytes_billed"]]


def ledger_facts(t, path):
    """What the ledger said about THIS trace's jobs at stamp time; the ledger keeps growing, so only these rows are compared later."""
    jobs = (t["source"].get("provenance") or {}).get("job_ids"); jobs = jobs if isinstance(jobs, list) else []
    if not path or not os.path.exists(path):
        return {"file": path and os.path.basename(path), "missing": True}
    rows, _ = read_ledger(path); by = {r["job_id"]: r for r in rows if r["job_id"]}
    pick = lambda r: r and {k: r[k] for k in FACT_FIELDS}
    return {"file": os.path.basename(path), "jobs": {_jid(j): pick(by.get(_jid(j))) for j in jobs},
            "at_stamp": {"sha256": R.file_sha(path), "rows": len(rows), "bytes_billed_total": sum(r["bytes_billed"] or 0 for r in rows),
                         "unattributed": unattributed(rows)}}


def open_launch_bytes(rows):
    """Upper bound of what queries launched but never closed out (a "planned" row, dry_only false, with no matching "done") could still bill: their caps."""
    launched, closed, cap = {}, {}, {}
    for r in rows:
        h = r["sql_sha256"]
        if r["event"] == "planned" and r["dry_only"] is False:
            launched[h] = launched.get(h, 0) + 1; cap[h] = r["cap"] or r["dry_run_bytes"] or 0
        elif r["event"] == "done":
            closed[h] = closed.get(h, 0) + 1
    return sum(max(0, n - closed.get(h, 0)) * cap[h] for h, n in launched.items())


def ledger_check(t, path):
    """Invariant d, from the trace and the ledger as they are now. -> problems (empty = passes)."""
    src = t["source"]; prov = src.get("provenance") or {}; probs = []
    origin = str((src.get("data") or {}).get("origin") or "")
    tables = re.findall(r"[A-Za-z][\w\-]*(?:[.:][\w\-$*]+)+", origin.replace("`", ""))
    off = [x for x in tables if not re.match(re.escape(PUBLIC) + r"[.:]", x)]
    if not tables or off:
        probs.append(f"dataset: data.origin {origin!r} is not under {PUBLIC}" + (f" ({', '.join(off)})" if off else ""))
    jobs = prov.get("job_ids")
    if not (isinstance(jobs, list) and jobs):
        probs.append("provenance.job_ids is empty: the trace cannot be tied to any ledger row")
    if not path or not os.path.exists(path):
        return probs + [f"ledger not found: {path}"]
    rows, bad = read_ledger(path); by = {r["job_id"]: r for r in rows if r["job_id"]}
    probs += [f"ledger line {i} is not a JSON object" for i in bad[:3]]
    for r in rows:
        if r["bytes_billed"] is not None and r["bytes_billed"] > PER_QUERY_CAP:
            probs.append(f"ledger job {r['job_id']}: bytes_billed {r['bytes_billed']} > {PER_QUERY_CAP} (10 GB per query)")
    total, open_b = sum(r["bytes_billed"] or 0 for r in rows), open_launch_bytes(rows)
    if total + open_b > LEDGER_CAP:
        probs.append(f"ledger total bytes_billed {total}" + (f" + {open_b} for launched queries with no done row" if open_b else "") + f" > {LEDGER_CAP} (50 GB)")
    mine = []
    for j in jobs if isinstance(jobs, list) else []:
        r = by.get(_jid(j))
        if r is None:
            probs.append(f"job {j}: not in the ledger")
        elif r["bytes_billed"] is None:
            probs.append(f"job {j}: ledger row has no bytes_billed (query never closed out)")
        else:
            mine.append(r)
    want = prov.get("query_sql_sha256"); want = [want] if isinstance(want, str) else list(want.values() if isinstance(want, dict) else want or [])
    miss = [w for w in want if w not in {r["sql_sha256"] for r in mine}]
    if miss and mine:
        probs.append(f"query_sql_sha256 {', '.join(m[:12] for m in miss)} is not the sql hash of any ledger row for this trace's jobs")
    claimed = _int(prov.get("bytes_billed"))
    if claimed is not None and mine and len(mine) == len(jobs) and claimed != sum(r["bytes_billed"] for r in mine):
        probs.append(f"provenance.bytes_billed {claimed} != {sum(r['bytes_billed'] for r in mine)} billed by those jobs in the ledger")
    return probs


# ---- the chain ----------------------------------------------------------------------------------------------------------

def trace_steps(trace_path, scene, build, validation, ledger_path=None):
    """-> steps (without chain fields). Deterministic: same files and build facts, same steps. scene = scene_facts(...)."""
    t = load_trace(trace_path); src = t["source"]; claims = trace_claims(t); tsha = R.file_sha(trace_path)
    ingest = {"op": "ingest", "kind": "x3d-trace", "agent": "ingest_trace.py",
              "trace": {"file": os.path.basename(trace_path), "sha256": tsha, "bytes": os.path.getsize(trace_path), "schema": t["schema"]},
              "scene": scene, "source": src, "claims": claims}
    if src.get("kind") == "bigquery":
        ingest["ledger"] = ledger_facts(t, ledger_path)
    gen = scene["generator"]
    xf = {"op": "transform", "kind": "trace-to-scene", "agent": os.path.basename(build["script"]), "trace_sha256": tsha,
          "script": {"path": build["script_rel"], "sha256": build.get("script_sha256") or R.file_sha(build["script"])},
          "blender": build.get("blender"), "exporter": build.get("exporter") or gen, "exporter_source": "declared" if build.get("exporter") else ("scene-meta" if gen else None),
          "params": build.get("params") or {}, "evidence": build.get("evidence") or {},
          "note": "blender, exporter and params are declared by the builder; the script hash, the evidence file hashes and the scene's generator meta are the witnessed parts"}
    ok = validation["xsd"]["valid"] and validation["semantic"]["errors"] == 0
    val = {"op": "validate", "validator": "x3d_mcp validate_x3d + validate_semantic", "validator_ref": validation["validator_ref"],
           "scene_file_sha256": scene["file_sha256"], "xsd": validation["xsd"], "semantic": validation["semantic"], "verdict": "valid" if ok else "invalid", "repo": validation.get("repo")}
    done = {"op": "summary", "agent": "ingest_trace.py", "kind": src.get("kind"), "synthetic": src["synthetic"], "trace_sha256": tsha, "scene_file_sha256": scene["file_sha256"],
            "verdict": val["verdict"], "claims": {**{k: len(claims[k]) for k in ("metrics", "stages", "flows", "entities")}, "channels": len(claims["series"]["channels"])},
            "ledger_jobs": len(ingest["ledger"].get("jobs") or {}) if "ledger" in ingest else None,
            "note": "redundant roll-up so the validate step has a successor (DESIGN.md section 3, limit 1)"}
    return [ingest, xf, val, done]


def _add(xml, step):
    """add_step plus a read-back. add_step injects the metas through re.sub, which reads a backslash in the step JSON (any newline, tab or
    backslash inside a string) as a replacement escape: it can corrupt the record and the chain still verifies. Refuse instead of stamping that."""
    try:
        out = P.add_step(xml, step); back = P.summary(out)[-1]
    except ValueError as e:
        raise ValueError(f"x3dprov.add_step cannot carry this {step.get('op')} step: {e} (a backslash or control character in a string)") from e
    if {k: v for k, v in back.items() if k not in R.CHAIN} != json.loads(P._dumps(step)):
        raise ValueError(f"x3dprov.add_step altered this {step.get('op')} step (a backslash or control character in a string); not stamping a corrupted record")
    return out


def stamp_trace(trace_path, scene_path, out_path, build, validation=None, ledger_path=None):
    """Write the stamped scene to out_path (exclusive create: never overwrites). -> the stamped xml."""
    raw = open(scene_path, "rb").read(); text = raw.decode("utf-8")
    scene = scene_facts(raw, os.path.basename(scene_path))
    steps = trace_steps(trace_path, scene, build, validation or validate_scene(text), ledger_path)
    xml = text
    for s in steps:
        xml = _add(xml, s)
    with open(out_path, "xb") as f:
        f.write(xml.encode("utf-8"))
    return xml


# ---- audit --------------------------------------------------------------------------------------------------------------

def leaf_diffs(rec, exp, path=""):
    """Dotted paths of the leaves that differ between two JSON values, with both values (a bool is never equal to 1)."""
    if isinstance(rec, dict) and isinstance(exp, dict):
        return [d for k in [*rec, *(k for k in exp if k not in rec)] for d in leaf_diffs(rec.get(k, ABSENT), exp.get(k, ABSENT), f"{path}.{k}" if path else str(k))]
    if isinstance(rec, list) and isinstance(exp, list) and len(rec) == len(exp):
        return [d for i, (a, b) in enumerate(zip(rec, exp)) for d in leaf_diffs(a, b, f"{path}[{i}]")]
    same = isinstance(rec, bool) == isinstance(exp, bool) and rec == exp
    return [] if same else [f"{path}: record {str(rec)[:70]} vs source {str(exp)[:70]}"]


def audit_trace(xml, trace_path, scene_path=None, ledger_path=None, root=None, validation=None, revalidate=True):
    """verify() plus invariants a to d, the rebuilt-from-sources diff of every step, and a list of what could not be checked.
    xml is the stamped scene; scene_path (optional) is the scene file to compare with, stamped or not. validation (a validate_scene() dict) is
    used instead of re-running x3d_mcp. status: verified | evidence-mismatch | violation (a or d failed) | any verify() failure status."""
    v = {k: [] for k in ("a", "b", "c", "d", "build", "validate", "summary")}; skipped, exceptions = [], []; chain = P.verify(xml)
    rec = P.summary(xml) if P.read_steps(xml) else []; root = root or default_root(trace_path)
    kind = None

    def result():
        probs = chain["problems"] + [f"[{k}] {m}" for k, ms in v.items() for m in ms]
        status = chain["status"] if not chain["ok"] else "violation" if v["a"] or v["d"] else "evidence-mismatch" if probs else "verified"
        checks = {k: ("FAIL" if v[k] else "ok") for k in "abcd"}
        if kind != "bigquery":
            checks["d"] = "n/a"
        return {"ok": chain["ok"] and not probs, "status": status, "chain": chain["status"], "steps": chain["steps"], "problems": probs, "checks": checks, "not_checked": skipped, "exceptions": exceptions}

    if [s.get("op") for s in rec] != OPS:
        v["summary"].append(f"the record is {[s.get('op') for s in rec]}, expected {OPS}"); return result()
    try:
        t = load_trace(trace_path)
    except (OSError, ValueError) as e:
        v["a" if "synthetic" in str(e) else "b"].append(f"trace file: {e}"); return result()
    src = t["source"]; kind = src.get("kind"); ts = src["synthetic"]
    # a: the same flag in the trace, in the chain (twice) and on the scene
    for where, val in (("the ingest step's source.synthetic", (rec[0].get("source") or {}).get("synthetic")), ("the summary step", rec[3].get("synthetic"))):
        if val is not ts:
            v["a"].append(f"the chain says synthetic={val!r} in {where}; the trace file says {ts!r}")
    raw = open(scene_path, "rb").read() if scene_path else xml.encode("utf-8"); text = raw.decode("utf-8")
    stamped = bool(P._META_RE.search(text))
    scene = scene_facts(raw, None, stamped_ok=True)
    if scene["says_synthetic"] != ts:
        v["a"].append("the scene " + ("never says SYNTHETIC" if ts else "says SYNTHETIC") + f" but the trace file says synthetic={ts}")
    if stamped:                                              # bytes of the pre-stamp scene are not recoverable from a stamped file
        scene.update(file_sha256=(rec[0].get("scene") or {}).get("file_sha256"), bytes=(rec[0].get("scene") or {}).get("bytes"))
        skipped.append("scene byte hash: the scene given is stamped, so only its content hash (and verify()) could be compared; pass the unstamped scene to compare bytes")
    # transform / validate inputs: the script is re-hashed when found; versions and params are only the builder's declaration; x3d_mcp is re-run when it is the same commit
    s = rec[1].get("script") or {}; script = os.path.join(root, s.get("path") or SCRIPT_REL)
    build = {"script": script, "script_rel": s.get("path"), "blender": rec[1].get("blender"), "params": rec[1].get("params"),
             "exporter": rec[1].get("exporter") if rec[1].get("exporter_source") == "declared" else None}
    build["evidence"] = {}
    for n, e in (rec[1].get("evidence") or {}).items():       # re-hashed where found, like the script
        try:
            build["evidence"].update(evidence_facts(root, {n: (e or {}).get("path") or ""}))
        except FileNotFoundError:
            build["evidence"][n] = e; skipped.append(f"evidence file {n} not found under {root}: its hash was not compared")
    if not os.path.isfile(script):
        build["script_sha256"] = s.get("sha256"); skipped.append(f"build script not found at {script}: its hash was not compared")
    skipped.append("blender version, exporter version and build params: declared by the builder, nothing on disk to compare")
    if validation:
        val = validation
    elif revalidate and rec[2].get("validator_ref") and (R.git_ref(X3D_MCP) or {}).get("sha") == rec[2]["validator_ref"]:
        val = validate_scene(text)
    else:
        val = _validation_from_record(rec[2]); skipped.append("x3d_mcp was not re-run (not the recorded commit, not found, or --no-revalidate): only the recorded verdict's consistency was checked")
    lp = ledger_path or os.path.join(root, LEDGER_REL)
    exp = trace_steps(trace_path, scene, build, val, lp); echoed = set()
    for i, (r, e) in enumerate(zip(rec, exp)):               # names of files are labels, not evidence; the ledger's at_stamp block is a point in time
        for blk, key in (("trace", "file"), ("scene", "file"), ("ledger", "file"), ("script", "path"), ("ledger", "at_stamp")):
            if isinstance(r.get(blk), dict) and isinstance(e.get(blk), dict) and key in r[blk]:
                e[blk][key] = r[blk][key]
        ds = [d for k in sorted((set(r) | set(e)) - R.CHAIN - R.IGNORE) for d in leaf_diffs(r.get(k, ABSENT), e.get(k, ABSENT), k) if k not in echoed]
        if i == 0:                                           # a changed file is reported once, by the ingest step; later steps only echo its hash
            echoed = {k for k, p in (("trace_sha256", "trace.sha256:"), ("scene_file_sha256", "scene.file_sha256:")) if any(d.startswith(p) for d in ds)}
        for d in ds[:8]:
            v[("c" if d.startswith("scene.") else "d" if d.startswith("ledger.") else "b") if i == 0 else ("build", "validate", "summary")[i - 1]].append(f"step {i + 1} ({OPS[i]}): {d}")
        if len(ds) > 8:
            v["b" if i == 0 else ("build", "validate", "summary")[i - 1]].append(f"step {i + 1} ({OPS[i]}): ... {len(ds) - 8} more leaves differ")
    gen, dec = (rec[0].get("scene") or {}).get("generator"), rec[1].get("exporter")      # a declared exporter version must agree with the scene's own generator meta
    num = lambda x: (re.search(r"\d+(?:\.\d+)+", x or "") or [None])[0]
    if rec[1].get("exporter_source") == "declared" and num(gen) and num(dec) and num(gen) != num(dec):
        v["build"].append(f"declared exporter {dec!r} but the scene's generator meta says {gen!r}")
    if kind == "bigquery":
        v["d"] += ledger_check(t, lp)
        if os.path.exists(lp):
            exceptions += [f"ledger row {u['name']!r}: {u['bytes_billed']} bytes billed with no job id or sql hash (accepted exception; counted in the 50 GB total)"
                           for u in unattributed(read_ledger(lp)[0])]
    return result()
