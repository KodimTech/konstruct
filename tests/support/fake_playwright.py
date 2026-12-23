#!/usr/bin/env python3
"""`playwright test` without a browser: a test ends as its body says, and its error is the page it saw."""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

BROWSED = Path(__file__).resolve().parents[4] / "browsed"  # the tests read here what ran, and whether alone
out, url, args = Path(os.environ["QA_OUT"]), os.environ["QA_URL"], sys.argv
listing, alone, specs = "--list" in args, "--workers" in args, []
page = "" if listing else urllib.request.urlopen(url).read().decode()


def result(title, body):
    fails = "fails" in body or "crowded" in body and not alone
    video = out / "raw" / title.split(":")[0] / "video.webm"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"0123456789")
    return {"status": "failed" if fails else "skipped" if "skips" in body else "passed", "duration": 1000,
            "annotations": [] if "stranger" in body else [{"type": "url", "description": url}],
            "attachments": [{"name": "video", "path": str(video)}],
            **({"error": {"message": "\x1b[31m" + page}} if fails else {})}


for line, code in enumerate((out / "checks.js").read_text().split("\n"), 1):
    code = re.sub(r"/\*.*?\*/|^\s*//.*", "", code)  # as Playwright, which sees no test nor tag there
    if not (m := re.search(r"test\('(.+?)'(.*)", code)):
        continue
    (title, body), column = m.groups(), m.start() + 5
    if edited := re.search(("lists" if listing else "runs") + " and edits (.+)", body):
        Path(edited[1]).write_text("edited")
    results = []
    if not listing:
        if f"checks.js:{line}:{column}" not in args or "vanishes" in body:
            continue
        with BROWSED.open("a") as f:
            f.write(title.split(":")[0] + (" alone" if alone else "") + "\n")
        results = [result(title, body)]
    specs.append({"title": title, "tags": re.findall(r"'@(\w+)'", body), "file": "checks.js", "line": line, "column": column,
                  "tests": [{"results": results}]})
(out / "report.json").write_text(json.dumps({"suites": [{"specs": [], "suites": [{"specs": specs}]}], "errors": []}))
