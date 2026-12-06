"""Stamp a trace-pipeline run with an x3dprov chain, or audit a stamped scene against the files it came from (docs/TRACE-PROVENANCE.md).
Usage: python3 stamp_run.py TRACE SCENE [--ledger PATH] [--out PATH] [--build-script PATH] [--blender-version S] [--exporter-version S]
                            [--param K=V ...] [--evidence NAME=PATH ...] [--validator-json FILE] [--root DIR]
       python3 stamp_run.py audit STAMPED TRACE [--scene SCENE] [--ledger PATH] [--validator-json FILE] [--no-revalidate] [--root DIR]
The stamped scene goes to a new path (default <root>/out/<scene stem>.stamped.x3d; an existing file is never overwritten) and verify() + audit() are
printed. Exit 0: chain verified and audit clean; 1: audit failed; 2: refused (bad trace, no build script, existing output ...).
Run with a python that has lxml, e.g. x3d_mcp/.venv/bin/python (and the x3d_mcp checkout, X3D_MCP, for the validate step)."""
import sys, os, json, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import x3dprov as P
import ingest_trace as T

LABELS = {"a": "synthetic flag", "b": "trace numbers", "c": "scene file", "d": "bigquery ledger"}


def report(a, verify):
    print(f"verify: {verify['status']} ({verify['steps']} steps)")
    print(f"audit:  {a['status']}")
    for k, label in LABELS.items():
        print(f"  {k} {label:15s} {a['checks'][k]}")
    for p in a["problems"]:
        print("  !", p)
    for e in a["exceptions"]:
        print("  exception:", e)
    for n in a["not_checked"]:
        print("  not checked:", n)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    if argv[:1] == ["audit"]:
        ap.add_argument("cmd"); ap.add_argument("stamped"); ap.add_argument("trace"); ap.add_argument("--scene"); ap.add_argument("--no-revalidate", action="store_true")
    else:
        ap.add_argument("trace"); ap.add_argument("scene"); ap.add_argument("--out"); ap.add_argument("--build-script"); ap.add_argument("--blender-version")
        ap.add_argument("--exporter-version"); ap.add_argument("--param", action="append", default=[], metavar="K=V")
        ap.add_argument("--evidence", action="append", default=[], metavar="NAME=PATH", help="a file the builder left (build report, render check), path relative to the root: hashed, re-hashed by audit")
    ap.add_argument("--ledger"); ap.add_argument("--root", help="pipeline root (default: parent of traces/)"); ap.add_argument("--validator-json")
    a = ap.parse_args(argv)
    root = a.root or T.default_root(a.trace); vj = json.load(open(a.validator_json)) if a.validator_json else None
    try:
        if getattr(a, "cmd", None) == "audit":
            xml = open(a.stamped, "rb").read().decode("utf-8")
            r = T.audit_trace(xml, a.trace, a.scene, a.ledger, root, vj, not a.no_revalidate); report(r, P.verify(xml)); return 0 if r["ok"] else 1
        params = {k: _val(v) for k, _, v in (p.partition("=") for p in a.param)}
        build = T.resolve_build(root, a.scene, a.build_script, a.blender_version, a.exporter_version, params, dict(p.partition("=")[::2] for p in a.evidence))
        out = a.out or os.path.join(root, "out", os.path.splitext(os.path.basename(a.scene))[0] + ".stamped.x3d")
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        ledger = a.ledger or os.path.join(root, T.LEDGER_REL)
        xml = T.stamp_trace(a.trace, a.scene, out, build, vj, ledger)
    except (OSError, ValueError) as e:
        print(f"refused: {e}", file=sys.stderr); return 2
    v = P.verify(xml); r = T.audit_trace(xml, a.trace, a.scene, ledger, root, vj)
    steps = P.summary(xml); print(f"stamped: {out} ({len(xml.encode('utf-8'))} bytes)")
    print(f"scene sha256 {steps[0]['scene']['file_sha256']}  trace sha256 {steps[0]['trace']['sha256']}")
    print(f"source.kind {steps[0]['source']['kind']}, synthetic {steps[0]['source']['synthetic']}, validate: {steps[2]['verdict']} (x3d_mcp {steps[2]['validator_ref']})")
    report(r, v); return 0 if v["ok"] and r["ok"] else 1


def _val(s):
    try:
        return json.loads(s)
    except ValueError:
        return s


if __name__ == "__main__":
    sys.exit(main())
