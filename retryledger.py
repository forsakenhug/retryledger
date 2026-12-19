"""Reconcile JUnit baseline and partial retry reports without losing tests."""

import argparse
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

MAX_BYTES = 32 * 1024 * 1024


def read_report(path):
    with Path(path).open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"{path}: report larger than 32 MiB")
    document = data.decode("utf-8-sig")
    if "\x00" in document:
        raise ValueError(f"{path}: expected UTF-8 XML without NUL characters")
    if "<!DOCTYPE" in document:
        raise ValueError(f"{path}: XML document types are not supported")
    root = ET.fromstring(document)
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError(f"{path}: expected an unnamespaced JUnit testsuite or testsuites")
    tests = {}
    pending = [(root, ())]
    while pending:
        element, lineage = pending.pop()
        if element.tag == "testsuite":
            lineage = (*lineage, element.get("name", ""))
        for child in element:
            if child.tag in {"testsuite", "testsuites"}:
                pending.append((child, lineage))
            elif child.tag == "testcase":
                name = child.get("name")
                if not name:
                    raise ValueError(f"{path}: testcase is missing its name")
                classname = child.get("classname") or None
                key = (classname, lineage if classname is None else (), name)
                if key in tests:
                    raise ValueError(f"{path}: duplicate test identity {key!r}")
                tags = {item.tag for item in child}
                if tags & {"rerunFailure", "rerunError", "flakyFailure", "flakyError"}:
                    raise ValueError(f"{path}: separate retry attempts into separate XML reports")
                failed, skipped = bool(tags & {"failure", "error"}), "skipped" in tags
                if failed and skipped:
                    raise ValueError(f"{path}: conflicting outcomes for {key!r}")
                tests[key] = "failed" if failed else "skipped" if skipped else "passed"
    return tests


def reconcile(reports):
    by_shard = {}
    for attempt, shard, path in reports:
        if attempt < 1 or not shard:
            raise ValueError("use positive attempt numbers and nonempty shard names")
        attempts = by_shard.setdefault(shard, {})
        if attempt in attempts:
            raise ValueError(f"{shard}: duplicate report for attempt {attempt}")
        attempts[attempt] = path
    rows = []
    for shard, attempts in sorted(by_shard.items()):
        if 1 not in attempts:
            raise ValueError(f"{shard}: attempt 1 baseline is missing")
        history = {}
        for attempt, path in sorted(attempts.items()):
            observed = read_report(path)
            if attempt == 1 and not observed:
                raise ValueError(f"{path}: baseline has no test cases")
            for key, status in observed.items():
                if attempt != 1 and key not in history:
                    raise ValueError(f"{path}: retry contains a test absent from {shard}'s baseline: {key!r}")
                history.setdefault(key, []).append({"attempt": attempt, "status": status})
        for (classname, suite, name), events in sorted(history.items(), key=lambda pair: (pair[0][0] or "", pair[0][1], pair[0][2])):
            performed = [event["status"] for event in events if event["status"] != "skipped"]
            status = performed[-1] if performed else "skipped"
            if status == "passed" and "failed" in performed:
                status = "flaky"
            rows.append({"shard": shard, "classname": classname, "suite": list(suite),
                         "name": name, "status": status, "attempts": events})
    summary = dict.fromkeys(("passed", "flaky", "failed", "skipped"), 0)
    for row in rows:
        summary[row["status"]] += 1
    return {"summary": summary, "tests": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="append", nargs=3, required=True,
                        metavar=("ATTEMPT", "SHARD", "XML"))
    options = parser.parse_args(argv)
    try:
        result = reconcile((int(attempt), shard, path) for attempt, shard, path in options.report)
    except (OSError, ValueError, ET.ParseError) as exc:
        print(f"retryledger: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return int(result["summary"]["failed"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
