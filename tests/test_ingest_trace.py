"""Tests for src/ingest_trace.py + src/stamp_run.py: fixtures are tiny and built here; every honesty invariant (a to d) has a test that breaks it.
The validator result is injected (VAL) so the suite does not depend on a checkout; the real-validator and real-data tests skip when absent.
Run: x3d_mcp/.venv/bin/python -m pytest tests/ -q      (x3dprov needs lxml)"""
import os, sys, json, copy
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import x3dprov as P
import ingest_trace as T
import stamp_run as S

GB = 10 ** 9
W = os.path.expanduser("~/Projects/x3d/work/trace-pipeline")
VAL = {"validator_ref": "fa0b389", "repo": None, "xsd": {"valid": True, "schema_version": "4.0", "n_errors": 0, "errors": []},
       "semantic": {"errors": 0, "error_codes": [], "warnings": 0, "report_sha256": "0" * 64}}
SCENE = '''<?xml version="1.0" encoding="UTF-8"?>
<X3D version="4.0" profile="Interchange">
  <head>
    <meta name="generator" content="X3D Blender I/O v2.6.1" />
  </head>
  <Scene>
    <WorldInfo title="%s"/>
    <Transform DEF="A"><Shape><Box size="1 1 1"/></Shape></Transform>
  </Scene>
</X3D>
'''
H1, H2 = "a1" * 32, "b2" * 32
OMIT = {"count": 2, "rule": "titles matching a keyword regex are not shown as labelled entities", "regex": "shoot|attack|massacre"}


def trace(kind="kafka-sim", synthetic=True, **src):
    return {"schema": "x3d-trace/1", "time": {"unit": "s", "duration": 30.0},
            "source": {"kind": kind, "synthetic": synthetic, "title": "run (SYNTHETIC)" if synthetic else "run", "run_id": "r1", "created_utc": "2026-10-18T00:00:00Z",
                       "engine": {"name": "sim", "version": "1"}, "data": {"origin": "kafka_sim.py", "rows_or_bytes_read": 27803}, "provenance": {"seed": 2026}, **src},
            "stages": [{"id": "P0", "kind": "producer", "layer": 0, "start_s": 0.0, "end_s": 30.0, "parallelism": 1, "metrics": {"records_out": 5574}},
                       {"id": "K00", "kind": "partition", "layer": 1, "start_s": 0.0, "end_s": 30.0, "parallelism": 1, "metrics": {"records_in": 194, "skew_ratio": 1.5}}],
            "flows": [{"from": "P0", "to": "K00", "records": 194, "bytes": 42680, "start_s": 0.0, "end_s": 30.0}],
            "series": {"t": [0.0, 0.25, 0.5], "channels": {"rate:K00": [1.0, 7.0, 3.0], "lag:C0": [0, 2791, 5]}},
            "entities": [{"id": "e1", "label": "hot key", "value": 123, "rank": 1, "stage": "K00", "series": {"t": [0, 1], "v": [1, 2]}}],
            "metrics": {"messages": 27803, "peak_lag_messages": 2791, "partition_gini": 0.588}, "notes": ["SYNTHETIC: generated"]}


def bq_trace(**over):
    t = trace("bigquery", False, data={"origin": "bigquery-public-data.wikipedia.pageviews_2024", "rows_or_bytes_read": 3 * GB, "omitted_by_rule": OMIT},
              provenance={"query_sql_sha256": {"q1": H1, "q2": H2}, "job_ids": ["bquxjob_1", "bquxjob_2"], "bytes_processed": 3 * GB, "bytes_billed": 3 * GB})
    t["source"].update(over)
    return t


def bq_ledger(*extra):
    """The parent's event log (ledger/bq-ledger.jsonl): per query a dry-run plan, a launch plan and a done row, after one back-filled metadata row."""
    ev = [{"event": "done", "name": "pre-ledger", "job_id": "(metadata queries; job ids not recorded)", "sql_sha256": None, "dry_run_bytes": 20971520, "bytes_billed": 20971520}]
    for name, h, job, billed in (("q1", H1, "bquxjob_1", GB), ("q2", H2, "bquxjob_2", 2 * GB)):
        plan = {"event": "planned", "name": name, "sql_sha256": h, "dry_run_bytes": billed, "cap_bytes": 10 * GB}
        ev += [{**plan, "dry_only": True}, {**plan, "dry_only": False},
               {"event": "done", "name": name, "job_id": job, "sql_sha256": h, "dry_run_bytes": billed, "bytes_processed": billed, "bytes_billed": billed}]
    return [*ev, *extra]


def done(rows, job, **kw):
    return [{**r, **kw} if r.get("job_id") == job else r for r in rows]


def without(rows, job):
    return [r for r in rows if r.get("job_id") != job]


class Run:
    """A throwaway pipeline root: traces/, scenes/, scripts/scene/, ledger/, out/."""
    def __init__(self, tmp, t, label="SYNTHETIC kafka run", ledger=None):
        self.root = str(tmp / "root")
        for d in ("traces", "scenes", "scripts/scene", "ledger", "out"):
            os.makedirs(os.path.join(self.root, d))
        self.trace, self.scene = self.root + "/traces/r.trace.json", self.root + "/scenes/r.x3d"
        self.ledger, self.script = self.root + "/ledger/bq-ledger.jsonl", self.root + "/scripts/scene/trace_to_scene.py"
        self.write_trace(t); open(self.scene, "w").write(SCENE % label); open(self.script, "w").write("# builds the scene\n"); self.write_ledger(ledger)
        self.n = 0

    def write_trace(self, t):
        json.dump(t, open(self.trace, "w"))

    def edit_trace(self, fn):
        t = json.load(open(self.trace)); fn(t); self.write_trace(t)

    def write_ledger(self, rows):
        if rows is not None:
            open(self.ledger, "w").write("\n".join(json.dumps(r) for r in rows) + "\n")

    def build(self, **kw):
        return T.resolve_build(self.root, self.scene, **{"blender": "5.1.0", "params": {"layout": "left-to-right"}, **kw})

    def stamp(self, val=VAL, **kw):
        self.n += 1; out = f"{self.root}/out/s{self.n}.x3d"
        return T.stamp_trace(self.trace, self.scene, out, self.build(**kw), val, self.ledger)

    def audit(self, xml, **kw):
        return T.audit_trace(xml, self.trace, kw.pop("scene", self.scene), self.ledger, self.root, kw.pop("val", VAL), **kw)

    def forge(self, mutate):
        """A chain that verifies but lies: steps built from the real files, edited by mutate BEFORE the chain is made."""
        steps = T.trace_steps(self.trace, T.scene_facts(open(self.scene, "rb").read(), "r.x3d"), self.build(), VAL, self.ledger); mutate(steps)
        xml = open(self.scene, encoding="utf-8").read()
        for s in steps:
            xml = P.add_step(xml, s)
        assert P.verify(xml)["status"] == "verified"
        return xml


@pytest.fixture
def run(tmp_path):
    return Run(tmp_path, trace())


@pytest.fixture
def bq(tmp_path):
    return Run(tmp_path, bq_trace(), label="Wikipedia pageviews", ledger=bq_ledger())


def has(a, *needles):
    return any(all(n in p for n in needles) for p in a["problems"])


# ---- the chain ----------------------------------------------------------------------------------------------------------

def test_chain_has_four_steps_verifies_audits_clean_and_is_deterministic(run):
    xml = run.stamp(); steps = P.summary(xml)
    assert [s["op"] for s in steps] == T.OPS and P.verify(xml) == {"ok": True, "status": "verified", "steps": 4, "problems": []}
    a = run.audit(xml)
    assert a["ok"] and a["status"] == "verified" and a["checks"] == {"a": "ok", "b": "ok", "c": "ok", "d": "n/a"} and a["exceptions"] == []
    assert xml == run.stamp()                                                     # same files, same bytes
    ing, xf, val, done = steps
    assert ing["trace"]["sha256"] == T.R.file_sha(run.trace) and ing["scene"]["file_sha256"] == T.R.file_sha(run.scene) and ing["scene"]["generator"] == "X3D Blender I/O v2.6.1"
    assert ing["source"]["kind"] == "kafka-sim" and ing["source"]["engine"] == {"name": "sim", "version": "1"} and ing["source"]["data"]["origin"] == "kafka_sim.py"
    assert xf["script"] == {"path": "scripts/scene/trace_to_scene.py", "sha256": T.R.file_sha(run.script)} and xf["blender"] == "5.1.0"
    assert xf["exporter"] == "X3D Blender I/O v2.6.1" and xf["exporter_source"] == "scene-meta" and xf["params"] == {"layout": "left-to-right"}
    assert val["verdict"] == "valid" and val["scene_file_sha256"] == ing["scene"]["file_sha256"] and done["verdict"] == "valid"


def test_stamped_scene_keeps_the_scene_and_is_never_overwritten(run):
    xml = run.stamp(); text = open(run.scene).read()
    assert P.content_hash(xml) == P.content_hash(text) and "</Scene>" in xml and xml.index("x3dprov.step.4") < xml.index("</head>")
    out = run.root + "/out/s1.x3d"
    with pytest.raises(FileExistsError):
        T.stamp_trace(run.trace, run.scene, out, run.build(), VAL, run.ledger)
    assert open(out, "rb").read().decode("utf-8") == xml


def test_scene_that_is_already_stamped_or_has_no_head_is_refused(run):
    xml = run.stamp(); stamped = run.root + "/scenes/stamped.x3d"; open(stamped, "w").write(xml)
    with pytest.raises(ValueError, match="already carries"):
        T.stamp_trace(run.trace, stamped, run.root + "/out/x.x3d", run.build(), VAL, run.ledger)
    open(run.scene, "w").write("<X3D><Scene/></X3D>")
    with pytest.raises(ValueError, match="no <head>"):
        run.stamp()


def test_build_facts_come_from_flags_over_sidecar_and_a_missing_script_is_refused(run):
    json.dump({"blender": "5.0.0", "exporter": "X3D Blender I/O v2.6.1", "params": {"a": 1, "b": 2}}, open(run.root + "/scenes/r.build.json", "w"))
    xf = P.summary(run.stamp(blender="5.1.2", params={"b": 3}))[1]
    assert (xf["blender"], xf["exporter_source"], xf["params"]) == ("5.1.2", "declared", {"a": 1, "b": 3})
    os.remove(run.script)
    with pytest.raises(FileNotFoundError, match="build script"):
        run.build()


def test_evidence_files_are_hashed_and_an_edit_or_a_missing_file_is_named(run):
    rep = run.root + "/out/r.build.json"; open(rep, "w").write('{"step": 1}')
    xml = run.stamp(evidence={"build_report": "out/r.build.json"}); ev = P.summary(xml)[1]["evidence"]
    assert ev == {"build_report": {"path": "out/r.build.json", "sha256": T.R.file_sha(rep), "bytes": 11}} and run.audit(xml)["ok"]
    open(rep, "w").write('{"step": 2}')
    assert has(run.audit(xml), "[build]", "evidence.build_report.sha256")
    os.remove(rep)
    a = run.audit(xml)
    assert a["ok"] and any("evidence file build_report not found" in n for n in a["not_checked"])     # cannot compare what is gone, and says so
    with pytest.raises(FileNotFoundError, match="evidence file"):
        run.build(evidence={"x": "nope.json"})


# ---- a: the synthetic flag ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("flag", [True, False])
def test_synthetic_flag_is_carried_verbatim(tmp_path, flag):
    r = Run(tmp_path, trace("spark", flag), label="SYNTHETIC" if flag else "real"); steps = P.summary(r.stamp())
    assert steps[0]["source"]["synthetic"] is flag and steps[3]["synthetic"] is flag and r.audit(r.stamp())["ok"]


@pytest.mark.parametrize("src", [{"synthetic": None}, {"synthetic": "false"}, {"synthetic": 0}, {"kind": "kafka-sim", "synthetic": False}])
def test_ingest_refuses_a_missing_or_dishonest_flag(run, src):
    def edit(t):
        t["source"].update(src)
        if src["synthetic"] is None:
            del t["source"]["synthetic"]
    run.edit_trace(edit)
    with pytest.raises(ValueError, match="synthetic"):
        run.stamp()


def test_chain_saying_not_synthetic_for_a_synthetic_trace_fails_audit(run):
    xml = run.forge(lambda s: s[0]["source"].__setitem__("synthetic", False))     # verifies: the chain is intact, the claim is a lie
    a = run.audit(xml)
    assert a["status"] == "violation" and a["checks"]["a"] == "FAIL" and has(a, "[a]", "synthetic=False", "ingest step", "True")


def test_chain_saying_synthetic_for_a_real_trace_fails_audit(tmp_path):
    r = Run(tmp_path, trace("spark", False), label="real")
    a = r.audit(r.forge(lambda s: s[0]["source"].__setitem__("synthetic", True)))
    assert a["status"] == "violation" and has(a, "[a]", "synthetic=True", "False")


def test_summary_that_disagrees_with_ingest_fails_audit(run):
    a = run.audit(run.forge(lambda s: s[3].__setitem__("synthetic", False)))
    assert a["checks"]["a"] == "FAIL" and has(a, "[a]", "the summary step")


def test_trace_flipped_after_stamping_fails_audit(tmp_path):
    r = Run(tmp_path, trace("spark", True)); xml = r.stamp(); r.edit_trace(lambda t: t["source"].__setitem__("synthetic", False))
    a = r.audit(xml)
    assert a["status"] == "violation" and has(a, "[a]", "synthetic=True") and has(a, "source.synthetic")
    r.edit_trace(lambda t: t["source"].pop("synthetic"))
    assert has(r.audit(xml), "[a]", "trace file", "required")


def test_scene_label_must_agree_with_the_flag_and_the_chains_own_meta_does_not_count(tmp_path):
    r = Run(tmp_path, trace(), label="a gossip run")                               # synthetic trace, scene never says SYNTHETIC (the title in the chain's meta does)
    a = r.audit(r.stamp())
    assert a["status"] == "violation" and has(a, "[a]", "never says SYNTHETIC") and "SYNTHETIC" in open(r.root + "/out/s1.x3d").read()
    r2 = Run(tmp_path / "x", trace("spark", False), label="SYNTHETIC banner on a real run")
    assert has(r2.audit(r2.stamp()), "[a]", "says SYNTHETIC but the trace file says synthetic=False")
    r3 = Run(tmp_path / "y", trace("spark", False), label="REAL DATA, NOT SYNTHETIC")                  # a negation is not a claim of synthetic data
    assert r3.audit(r3.stamp())["ok"]
    r4 = Run(tmp_path / "z", trace("spark", True), label="NOT SYNTHETIC")                              # and does not label a synthetic run either
    assert has(r4.audit(r4.stamp()), "[a]", "never says SYNTHETIC")


# ---- b: the numbers still equal the trace file --------------------------------------------------------------------------

@pytest.mark.parametrize("name,edit", [
    ("claims.metrics.peak_lag_messages", lambda t: t["metrics"].__setitem__("peak_lag_messages", 2792)),
    ("claims.stages.K00.metrics.skew_ratio", lambda t: t["stages"][1]["metrics"].__setitem__("skew_ratio", 2.5)),
    ("claims.flows.P0>K00.records", lambda t: t["flows"][0].__setitem__("records", 195)),
    ("claims.entities.e1.value", lambda t: t["entities"][0].__setitem__("value", 124)),
    ("claims.series.channels.lag:C0", lambda t: t["series"]["channels"]["lag:C0"].__setitem__(1, 2800)),
    ("claims.time.duration", lambda t: t["time"].__setitem__("duration", 31.0)),
    ("source.provenance.seed", lambda t: t["source"]["provenance"].__setitem__("seed", 7)),
    ("source.engine.version", lambda t: t["source"]["engine"].__setitem__("version", "2")),
])
def test_one_number_edited_in_the_trace_is_named_by_audit(run, name, edit):
    xml = run.stamp(); assert run.audit(xml)["ok"]
    run.edit_trace(edit)
    a = run.audit(xml)
    assert a["status"] == "evidence-mismatch" and a["checks"]["b"] == "FAIL" and has(a, name) and has(a, "trace.sha256")
    assert not has(a, "[build]") and not has(a, "[summary]")                      # the changed file is reported once, not echoed by every later step
    assert P.verify(xml)["status"] == "verified"                                  # the chain cannot see a file it does not carry


def test_repeated_flow_keys_stay_distinct_and_audit_names_the_second(run):
    run.edit_trace(lambda t: t["flows"].append({**t["flows"][0], "records": 7})); xml = run.stamp()
    assert list(P.summary(xml)[0]["claims"]["flows"]) == ["P0>K00", "P0>K00#2"]
    run.edit_trace(lambda t: t["flows"][1].__setitem__("records", 8))
    assert has(run.audit(xml), "claims.flows.P0>K00#2.records", "record 7 vs source 8")


def test_a_number_edited_inside_the_record_breaks_the_chain_at_the_next_step(run):
    t = run.stamp(); steps = dict(P.read_steps(t))
    bad = t.replace(P._attr(steps[1]), P._attr(steps[1].replace("2791", "2792")), 1)
    v = P.verify(bad)
    assert v["status"] == "broken-chain" and any("step 2" in p for p in v["problems"])


# ---- c: the scene on disk -----------------------------------------------------------------------------------------------

def test_scene_content_edit_is_stale_and_audit_names_the_content_hash(run):
    xml = run.stamp(); edited = xml.replace('size="1 1 1"', 'size="9 9 9"')
    assert P.verify(edited)["status"] == "stale"
    a = run.audit(edited, scene=None)                                             # only the stamped file is at hand
    assert a["status"] == "stale" and a["checks"]["c"] == "FAIL" and has(a, "[c]", "scene.content_sha256")


def test_original_scene_changed_on_disk_fails_audit_even_for_a_comment(run):
    xml = run.stamp(); text = open(run.scene).read(); open(run.scene, "w").write(text.replace("<Scene>", "<Scene><!-- touched -->"))
    a = run.audit(xml)
    assert P.verify(xml)["ok"] and a["status"] == "evidence-mismatch" and a["checks"]["c"] == "FAIL" and has(a, "scene.file_sha256") and not has(a, "scene.content_sha256")


def test_audit_against_the_stamped_file_itself_says_what_it_could_not_compare(run):
    xml = run.stamp(); stamped = run.root + "/out/s1.x3d"
    a = run.audit(xml, scene=stamped)
    assert a["ok"] and any("scene byte hash" in n for n in a["not_checked"])
    a2 = run.audit(xml, scene=None)
    assert a2["ok"] and any("scene byte hash" in n for n in a2["not_checked"])


# ---- d: BigQuery caps and the ledger ------------------------------------------------------------------------------------

def test_bigquery_chain_records_the_jobs_and_audits_clean(bq):
    xml = bq.stamp(); steps = P.summary(xml); a = bq.audit(xml)
    assert a["ok"] and a["checks"] == {"a": "ok", "b": "ok", "c": "ok", "d": "ok"}
    assert steps[0]["source"]["provenance"]["job_ids"] == ["bquxjob_1", "bquxjob_2"] and steps[0]["source"]["synthetic"] is False
    assert steps[0]["ledger"]["jobs"]["bquxjob_2"] == {"name": "q2", "sql_sha256": H2, "dry_run_bytes": 2 * GB, "cap": None, "bytes_billed": 2 * GB}
    assert steps[0]["ledger"]["at_stamp"]["bytes_billed_total"] == 3 * GB + 20971520 and steps[3]["ledger_jobs"] == 2
    assert steps[0]["ledger"]["at_stamp"]["unattributed"] == [{"name": "pre-ledger", "bytes_billed": 20971520}]      # the back-filled row: named, counted, not a failure
    assert a["exceptions"] == ["ledger row 'pre-ledger': 20971520 bytes billed with no job id or sql hash (accepted exception; counted in the 50 GB total)"]


def test_the_omission_rule_is_in_the_chain_and_an_edit_of_it_is_named(bq):
    xml = bq.stamp(); assert P.summary(xml)[0]["source"]["data"]["omitted_by_rule"] == OMIT
    bq.edit_trace(lambda t: t["source"]["data"]["omitted_by_rule"].__setitem__("count", 0))
    a = bq.audit(xml)
    assert a["checks"]["b"] == "FAIL" and has(a, "source.data.omitted_by_rule.count", "record 2 vs source 0")


def _t(fn):
    return lambda r: r.edit_trace(fn)


def _l(fn):
    return lambda r: r.write_ledger(fn(bq_ledger()))


big_done = {"event": "done", "name": "other", "job_id": "other", "sql_sha256": "c3" * 32, "bytes_billed": 48 * GB}
big_launch = {"event": "planned", "name": "stuck", "sql_sha256": "e5" * 32, "dry_run_bytes": GB, "cap_bytes": 48 * GB, "dry_only": False}
CASES = [
    ("job not in ledger", _l(lambda rows: without(rows, "bquxjob_2")), "job bquxjob_2: not in the ledger"),
    ("per-query cap, this run", _l(lambda rows: done(rows, "bquxjob_1", bytes_billed=10 * GB + 1)), "(10 GB per query)"),
    ("per-query cap, any query", _l(lambda rows: [*rows, {**big_done, "bytes_billed": 11 * GB}]), "ledger job other: bytes_billed 11000000000"),
    ("ledger total", _l(lambda rows: [*rows, big_done]), "(50 GB)"),
    ("launched, never closed out, counts at its cap", _l(lambda rows: [*rows, big_launch]), "launched queries with no done row"),
    ("dataset", _t(lambda t: t["source"]["data"].__setitem__("origin", "my-project.wiki.views")), "is not under bigquery-public-data"),
    ("one table outside", _t(lambda t: t["source"]["data"].__setitem__("origin", "bigquery-public-data.wikipedia.a, my-project.wiki.b")), "my-project.wiki.b"),
    ("no ledger", lambda r: os.remove(r.ledger), "ledger not found"),
    ("done without bytes", _l(lambda rows: done(rows, "bquxjob_2", bytes_billed=None)), "never closed out"),
    ("claimed bytes", _t(lambda t: t["source"]["provenance"].__setitem__("bytes_billed", 1)), "provenance.bytes_billed 1 != "),
    ("sql hash", _t(lambda t: t["source"]["provenance"].__setitem__("query_sql_sha256", {"q1": H1, "q2": "d4" * 32})), "is not the sql hash"),
    ("no job ids", _t(lambda t: t["source"]["provenance"].__setitem__("job_ids", [])), "job_ids is empty"),
]


@pytest.mark.parametrize("name,break_it,needle", CASES, ids=[c[0] for c in CASES])
def test_each_bigquery_rule_fails_audit_on_its_own(bq, name, break_it, needle):
    break_it(bq)                                                                  # the stamp records what it finds; the audit judges
    a = bq.audit(bq.stamp())
    assert a["status"] == "violation" and a["checks"]["d"] == "FAIL" and has(a, "[d]", needle) and a["checks"]["a"] == "ok"


def test_dry_runs_are_free_and_a_closed_launch_is_not_open(bq):
    huge_dry = {"event": "planned", "name": "blocked", "sql_sha256": "f6" * 32, "dry_run_bytes": 90 * GB, "cap_bytes": 99 * GB, "dry_only": True}
    bq.write_ledger(bq_ledger(huge_dry))                                          # a query that was only dry-run and refused: bills nothing
    a = bq.audit(bq.stamp())
    assert a["ok"] and T.open_launch_bytes(T.read_ledger(bq.ledger)[0]) == 0


def test_ledger_may_grow_after_stamping_but_a_rewritten_row_of_this_run_fails(bq):
    xml = bq.stamp()
    later = [{"event": "planned", "name": "later", "sql_sha256": "c3" * 32, "dry_run_bytes": GB, "cap_bytes": GB, "dry_only": False},
             {"event": "done", "name": "later", "job_id": "later", "sql_sha256": "c3" * 32, "bytes_billed": 5 * GB}]
    bq.write_ledger(bq_ledger(*later))
    assert bq.audit(xml)["ok"]                                                    # a later, unrelated query within the caps
    bq.write_ledger(done(bq_ledger(), "bquxjob_1", bytes_billed=1))
    a = bq.audit(xml)
    assert has(a, "ledger.jobs.bquxjob_1.bytes_billed", "record 1000000000 vs source 1") and a["checks"]["d"] == "FAIL"


def test_job_ids_match_with_or_without_project_and_location_prefix(bq):
    bq.edit_trace(lambda t: t["source"]["provenance"].__setitem__("job_ids", ["p:US.bquxjob_1", "bquxjob_2"]))
    assert bq.audit(bq.stamp())["ok"]


def test_the_ledger_check_only_runs_for_bigquery_traces(run):
    assert run.audit(run.stamp())["checks"]["d"] == "n/a" and "ledger" not in P.summary(run.stamp())[0]


# ---- transform and validate ---------------------------------------------------------------------------------------------

def test_build_script_edited_after_stamping_is_named(run):
    xml = run.stamp(); open(run.script, "a").write("# changed\n")
    a = run.audit(xml)
    assert a["checks"]["b"] == "ok" and has(a, "[build]", "script.sha256")
    os.remove(run.script)
    assert any("build script not found" in n for n in run.audit(xml)["not_checked"]) and run.audit(xml)["ok"]


def test_declared_exporter_must_agree_with_the_scenes_own_generator_meta(run):
    a = run.audit(run.stamp(exporter="X3D Blender I/O v2.9.0"))
    assert has(a, "[build]", "declared exporter")
    assert run.audit(run.stamp(exporter="v2.6.1"))["ok"]


def test_an_invalid_scene_is_recorded_as_invalid_and_still_audits_clean(run):
    bad = {**VAL, "xsd": {**VAL["xsd"], "valid": False, "n_errors": 1, "errors": ["Line 9: Element 'Foo'"]}}
    xml = run.stamp(val=bad); steps = P.summary(xml)
    assert steps[2]["verdict"] == "invalid" and steps[3]["verdict"] == "invalid" and run.audit(xml, val=bad)["ok"]    # the record is honest; the verdict is for the reader


def test_verdict_forged_or_validator_result_changed_is_caught(run):
    bad = {**VAL, "xsd": {**VAL["xsd"], "valid": False, "n_errors": 1, "errors": ["x"]}}
    xml = run.forge(lambda s: (s[2].__setitem__("xsd", bad["xsd"]), s[2].__setitem__("verdict", "valid")))   # invalid XSD result, 'valid' verdict
    assert has(run.audit(xml, val=None, revalidate=False), "[validate]", "verdict")       # no re-run: the recorded result must still explain the recorded verdict
    assert has(run.audit(run.stamp(), val=bad), "[validate]", "xsd.valid")


def test_x3d_mcp_is_not_re_run_for_another_commit(run, monkeypatch):
    xml = run.stamp(); monkeypatch.setattr(T.R, "git_ref", lambda *a, **k: {"sha": "0000000"})
    monkeypatch.setattr(T, "validate_scene", lambda *a, **k: pytest.fail("re-ran a different x3d_mcp commit"))
    a = run.audit(xml, val=None)
    assert a["ok"] and any("x3d_mcp was not re-run" in n for n in a["not_checked"])


# ---- the add_step backslash hazard --------------------------------------------------------------------------------------

@pytest.mark.parametrize("title", ["a\\b", "x\\dy", "two\nlines", "tab\there"])
def test_strings_add_step_would_mangle_are_refused_or_carried_intact_never_silently_changed(run, title):
    run.edit_trace(lambda t: t["source"].__setitem__("title", title))
    try:
        xml = run.stamp()
    except ValueError as e:
        assert "add_step" in str(e)                                                # x3dprov.add_step reads backslashes in re.sub's replacement as escapes
    else:
        assert P.summary(xml)[0]["source"]["title"] == title                       # if core ever fixes that, the title must arrive intact


# ---- CLI ----------------------------------------------------------------------------------------------------------------

def test_cli_stamp_then_audit_and_exit_codes(run, capsys, tmp_path):
    vj = str(tmp_path / "v.json"); json.dump(VAL, open(vj, "w")); out = str(tmp_path / "stamped.x3d")
    argv = [run.trace, run.scene, "--out", out, "--validator-json", vj, "--blender-version", "5.1.0", "--param", "n=3", "--param", "mode=fast", "--evidence", "builder=scripts/scene/trace_to_scene.py"]
    assert S.main(argv) == 0
    text = capsys.readouterr().out
    assert "verify: verified (4 steps)" in text and "audit:  verified" in text and "d bigquery ledger n/a" in text and "synthetic True" in text
    assert P.summary(open(out).read())[1]["params"] == {"n": 3, "mode": "fast"} and P.summary(open(out).read())[1]["evidence"]["builder"]["path"] == "scripts/scene/trace_to_scene.py"
    assert S.main(argv) == 2 and "refused" in capsys.readouterr().err                # never overwrites
    assert S.main(["audit", out, run.trace, "--scene", run.scene, "--validator-json", vj]) == 0
    run.edit_trace(lambda t: t["metrics"].__setitem__("messages", 1))
    assert S.main(["audit", out, run.trace, "--scene", run.scene, "--validator-json", vj]) == 1 and "claims.metrics.messages" in capsys.readouterr().out


def test_cli_default_output_lands_in_root_out_and_a_ledger_violation_exits_1(bq, capsys, tmp_path):
    vj = str(tmp_path / "v.json"); json.dump(VAL, open(vj, "w")); bq.write_ledger(bq_ledger()[:1])
    assert S.main([bq.trace, bq.scene, "--validator-json", vj, "--ledger", bq.ledger]) == 1
    assert os.path.exists(bq.root + "/out/r.stamped.x3d") and "[d] job bquxjob_2: not in the ledger" in capsys.readouterr().out


# ---- real validator + real local data (skipped where absent) ------------------------------------------------------------

@pytest.mark.skipif(not os.path.isdir(T.X3D_MCP + "/src/validation"), reason="x3d_mcp checkout not present")
def test_real_validator_records_xsd_and_semantic_results_and_audit_reruns_it(run):
    xml = run.stamp(val=None); v = P.summary(xml)[2]
    assert v["xsd"]["valid"] and v["semantic"]["errors"] == 0 and v["verdict"] == "valid" and len(v["validator_ref"]) == 7
    assert run.audit(xml, val=None)["ok"] and not any("x3d_mcp was not re-run" in n for n in run.audit(xml, val=None)["not_checked"])
    open(run.scene, "w").write(SCENE.replace("<Box", "<Foo") % "SYNTHETIC")
    bad = P.summary(run.stamp(val=None))[2]
    assert bad["verdict"] == "invalid" and not bad["xsd"]["valid"] and bad["xsd"]["errors"]


@pytest.mark.skipif(not (os.path.exists(W + "/traces/kafka-gossip.trace.json") and os.path.exists(W + "/scenes/kafka-gossip.x3d") and os.path.exists(W + "/scripts/scene/trace_to_scene.py")),
                    reason="local kafka-gossip trace, scene and build script not all present")
def test_real_kafka_gossip_run(tmp_path):
    trace_p, scene_p = W + "/traces/kafka-gossip.trace.json", W + "/scenes/kafka-gossip.x3d"
    build = T.resolve_build(W, scene_p); xml = T.stamp_trace(trace_p, scene_p, str(tmp_path / "k.x3d"), build, VAL if not os.path.isdir(T.X3D_MCP) else None)
    a = T.audit_trace(xml, trace_p, scene_p, None, W, None)
    assert P.verify(xml)["ok"] and a["ok"] and P.summary(xml)[0]["source"]["synthetic"] is True and len(xml) < 1_000_000
