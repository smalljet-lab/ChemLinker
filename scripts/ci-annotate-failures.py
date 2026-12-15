"""Turn the failures of a pytest JUnit XML file into GitHub Actions annotations.

Usage: python scripts/ci-annotate-failures.py pytest-results.xml

GitHub shows at most ten error annotations per step, so the failures are put
into a few annotations of several lines each. They appear on the run's page
and in the checks API, without opening the log.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET

LINES_PER_FAILURE = 6
FAILURES_PER_ANNOTATION = 8
MAX_ANNOTATIONS = 10


def _escape(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")


def main(path: str) -> int:
    failures: list[str] = []
    for case in ET.parse(path).getroot().iter("testcase"):
        for kind in ("failure", "error"):
            node = case.find(kind)
            if node is None:
                continue
            name = f"{case.get('classname', '')}::{case.get('name', '')}"
            detail = (node.get("message") or "").strip().splitlines()
            body = [line for line in (node.text or "").splitlines() if line.strip()]
            excerpt = (detail[:2] + body[-LINES_PER_FAILURE:])[:LINES_PER_FAILURE + 2]
            failures.append("\n".join([f"{kind.upper()} {name}", *("  " + l for l in excerpt)]))
    print(f"{len(failures)} failed test(s)")
    for start in range(0, len(failures), FAILURES_PER_ANNOTATION):
        if start // FAILURES_PER_ANNOTATION >= MAX_ANNOTATIONS:
            break
        chunk = failures[start:start + FAILURES_PER_ANNOTATION]
        title = f"pytest failures {start + 1}-{start + len(chunk)} of {len(failures)}"
        print(f"::error title={title}::{_escape(chr(10).join(chunk))}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
