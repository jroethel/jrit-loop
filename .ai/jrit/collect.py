#!/usr/bin/env python3
"""Chain kit collector: reads every merge card source over the run's lineage.

`items` prints the judgment items, after-the-run items, and tracker writes as
JSON; `card` prints the merge card's item block within its budget. Stdlib only,
run from the run worktree.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True  # no __pycache__ in .ai/jrit/ or the template kit
import plan_lint
import plan_tool

MARKER = "NEEDS " + "HUMAN CONFIRMATION"
HEADINGS = [
    ("human", "Human-shaped tasks (no check ran; confirm each yourself):"),
    ("default", "Defaults taken (on this branch and in the run handoffs):"),
    ("checkpoint", "Unplaced checkpoints:"),
    ("parked", "Parked:"),
    ("advisory", "Review advisories:"),
    ("fix", "Landed-code fixes:"),
    ("moved", "Moved checks:"),
    ("journal", "Batch-review journal (BATCH and DEFAULT entries):"),
]
AFTER_HEADING = "After the run (choice 1 posts each on its issue):"
PARKED_RE = re.compile(r"^##\s+(Parking lot|Parked)\s*$")


def cap(text, c):
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= c else text[:c - 3] + "..."


def git(*args):
    r = subprocess.run(["git"] + list(args), capture_output=True)
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def common_dir():
    return os.path.abspath(git("rev-parse", "--git-common-dir").strip())


def git_path(name):
    p = git("rev-parse", "--git-path", name).strip()
    return p if os.path.isabs(p) else os.path.join(os.getcwd(), p)


def lineage(issue):
    path = os.path.join(common_dir(), "jrit-lineage-I%s" % issue)
    if os.path.isfile(path):
        return [l.strip() for l in read(path).splitlines() if l.strip()]
    rid = os.environ.get("CEZ_RUN_ID")
    return [rid] if rid else []


def watch_value():
    """The last WATCH_GITHUB_CI= value in kit.conf, quotes stripped, else ''."""
    value = ""
    path = os.path.join(".ai", "jrit", "kit.conf")
    if os.path.isfile(path):
        for line in read(path).splitlines():
            m = re.match(r"^WATCH_GITHUB_CI=(.*)$", line)
            if m:
                value = m.group(1).strip().strip("'\"")
    return value


def human_items(text):
    lines, inside, tasks = plan_lint.analyze(text)
    ids = plan_lint.human_ids(lines, inside)
    out = []
    for t in tasks:
        if t["id"] in ids:
            why = " (human: %s)" % t["shape_why"] if t["shape_why"] else " (human)"
            out.append("Task %s: %s%s; check: %s" % (
                t["id"], t["title"], why, t["command"] or "none"))
    return out


def diff_defaults(mb):
    diff = git("-c", "core.quotePath=false", "diff", "-U0", "--no-ext-diff", "-M",
               mb, "HEAD", "--", ".", ":!.ai", ":!docs/loop")
    out, path, hunk, n = [], None, False, 0
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            path, hunk = None, False
        elif not hunk and line.startswith("+++ "):
            path = None if line == "+++ /dev/null" else line[6:].rstrip("\t")
        elif line.startswith("@@ "):
            n, hunk = int(line.split(" ")[2][1:].split(",")[0]), True
        elif hunk and line.startswith("+"):
            if path and MARKER in line:
                out.append("%s:%d: %s" % (path, n, line[1:]))
            n += 1
    return out


def handoff_defaults(ids, root):
    out = []
    for rid in ids:
        path = os.path.join(root, ".ai", "cezar", "runs", rid + ".handoff.md")
        if not os.path.isfile(path):
            continue
        for i, line in enumerate(read(path).splitlines(), 1):
            if MARKER in line:
                out.append("handoff %s:%d: %s" % (rid[:8], i, line))
    return out


def parked(text):
    """The section verbatim, heading through its last non-blank line, or ''."""
    lines = text.split("\n")
    inside = plan_lint.fence_map(lines)
    for i, line in enumerate(lines):
        if inside[i] or not PARKED_RE.match(line):
            continue
        end = len(lines)
        for j in range(i + 1, len(lines)):
            h = plan_lint.HEADING_RE.match(lines[j])
            if not inside[j] and h and len(h.group(1)) <= 2:
                end = j
                break
        body = "\n".join(lines[i:end]).rstrip()
        return body if "\n".join(lines[i + 1:end]).strip() else ""
    return ""


def advisories(ids):
    """(distinct advisory lines, first read error or None)."""
    base, proj = os.environ.get("CEZ_API_URL"), os.environ.get("CEZ_PROJECT_ID")
    if not ids:
        return [], None
    if not base or not proj:
        return [], "CEZ_API_URL or CEZ_PROJECT_ID is not set"
    found, err = [], None
    for rid in ids:
        url = "%s/api/v1/p/%s/runs/%s" % (base.rstrip("/"), proj, rid)
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                data = json.loads(r.read().decode("utf-8"))
            # a run that never reached review (the chain root) has no review output
            review = ((data.get("graphState") or {}).get("outputs") or {}).get("review") or {}
            output = review.get("output") or ""
        except Exception as e:  # unreachable, missing, or malformed record
            err = err or "cannot read run %s: %s" % (rid[:8], e)
            continue
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("Advisory: "):
                a = line[len("Advisory: "):].strip()
                if a and a not in found:
                    found.append(a)
    return found[:10], err


def fixes(mb):
    out = []
    for sha in git("rev-list", "--reverse", "--no-merges", mb + "..HEAD").split():
        body = git("log", "-1", "--format=%B", sha)
        tr = subprocess.run(["git", "interpret-trailers", "--parse"], input=body,
                            capture_output=True, encoding="utf-8", errors="replace").stdout
        vals = {}
        for line in tr.splitlines():
            k, _, v = line.partition(":")
            vals.setdefault(k.strip().lower(), v.strip())
        if not (vals.get("landed-fix") and vals.get("failing-test")):
            continue
        files = []
        for line in git("show", "--numstat", "--format=", "--no-renames", sha).splitlines():
            a, d, path = (line.split("\t", 2) + ["", ""])[:3]
            files.append("%s +%s -%s" % (path, int(a) if a.isdigit() else 0,
                                         int(d) if d.isdigit() else 0))
        out.append("%s %s (%s; failing test %s; %s)" % (
            sha[:12], git("log", "-1", "--format=%s", sha).strip(),
            vals["landed-fix"], vals["failing-test"], ", ".join(files)))
    return out


def moved():
    path = git_path("jrit-chain-moved")
    out = []
    if os.path.isfile(path):
        for line in read(path).splitlines():
            parts = line.split()
            if len(parts) == 2:
                out.append("Task %s: check moved; passes at its own commit %s" % tuple(parts))
    return out


def journal(mb):
    rv = plan_tool.pointer_home("reviews-home", "docs/reviews/")
    out = []
    for p in git("diff", "--name-only", "--diff-filter=A", "--no-renames", mb, "HEAD", "--", rv).splitlines():
        if not p.endswith("-batch-review.md") or not os.path.isfile(p):
            continue
        for para in re.split(r"\n\s*\n", read(p)):
            if re.search(r"\b(BATCH|DEFAULT)\b", para):
                out.append(para)
    return out


def collect(plan, issue, base):
    text = read(plan)
    close = plan_tool.close_list(text, issue)
    ids = lineage(issue)
    root8 = ids[0][:8] if ids else "none"
    root = os.path.dirname(common_dir())
    mb = git("merge-base", base, "HEAD").strip()
    advs, err = advisories(ids)
    park = parked(text)
    judgment = []

    def add(kind, items, c):
        judgment.extend({"kind": kind, "text": cap(i, c)} for i in items)

    add("human", human_items(text), 300)
    add("default", diff_defaults(mb) + handoff_defaults(ids, root), 160)
    add("checkpoint", [c["text"] for c in plan_lint.checkpoints(text) if not c["place"]], 300)
    add("parked", [park.split("\n", 1)[1].strip()] if park else [], 600)
    add("advisory", advs, 200)
    add("unread", ["advisories unread: " + err] if err else [], 1000)
    add("fix", fixes(mb), 300)
    add("moved", moved(), 160)
    add("journal", journal(mb), 200)

    after = [{"id": a["id"], "issue": int(a["issue"] or issue), "text": a["text"]}
             for a in plan_lint.after_run(text)]
    counts = {}

    def write(kind, target, body):
        counts[kind] = counts.get(kind, 0) + 1
        key = "<!-- jrit-write %s %s %d -->" % (root8, kind, counts[kind])
        return {"kind": kind, "target": int(target), "key": key,
                "body": body + "\n\n" + key if body else ""}

    writes = [write("receipt", n, "") for n in close]
    if park:
        writes.append(write("parking", issue, park))
    for a in advs:
        writes.append(write("advisory", issue, "%s\n\nFollow-up of #%s: a review advisory "
                            "carried over by chain run %s." % (a, issue, root8)))
    for a in after:
        writes.append(write("after", a["issue"], "%s: %s\n\nAn after-the-run item of chain "
                            "run %s on #%s." % (a["id"], a["text"], root8, issue)))
    return {"lineage": ids, "close": close, "watch": watch_value() == "yes",
            "judgment": judgment, "after": after, "writes": writes}


def writes_line(d):
    if not d["watch"]:
        return ("Choice 1 will skip the tracker writes: GitHub CI is not watched "
                "here (WATCH_GITHUB_CI=%s)" % (watch_value() or "unset in .ai/jrit/kit.conf"))
    line = "Choice 1 will: close " + ", ".join("#%d" % n for n in d["close"])
    targets = []
    for w in d["writes"]:
        if w["kind"] in ("parking", "after") and w["target"] not in targets:
            targets.append(w["target"])
    if targets:
        line += "; comment on " + ", ".join("#%d" % t for t in targets)
    k = sum(1 for w in d["writes"] if w["kind"] == "advisory")
    if k:
        line += "; open %d follow-up issue%s" % (k, "" if k == 1 else "s")
    return line


def card(d, issue, room):
    shown = {kind: [x["text"] for x in d["judgment"] if x["kind"] == kind] for kind, _ in HEADINGS}
    shown["advisory"] += [x["text"] for x in d["judgment"] if x["kind"] == "unread"]
    lines, k = [], 0
    for kind, heading in HEADINGS:
        lines.append(heading)
        for t in shown[kind]:
            k += 1
            lines.append("[J%d] %s" % (k, t))
        if not shown[kind]:
            lines.append("none")
    lines.append(AFTER_HEADING)
    for i, a in enumerate(d["after"], 1):
        lines.append("[A%d] %s" % (i, cap("%s on #%d: %s" % (a["id"], a["issue"], a["text"]), 200)))
    if not d["after"]:
        lines.append("none")
    last, cut = writes_line(d), 0

    def block():
        extra = ["%d more items: full list in the record comment on #%s" % (cut, issue)] if cut else []
        return lines + extra + [last]

    while len("\n".join(block())) > room:
        idx = max((i for i, l in enumerate(lines) if re.match(r"^\[[JA]\d+\] ", l)), default=None)
        if idx is None:
            break
        del lines[idx]
        cut += 1
    return "\n".join(block())


def main(argv):
    ap = argparse.ArgumentParser(description="Collect the merge card's sources.")
    ap.add_argument("verb", choices=["items", "card"])
    ap.add_argument("--plan", required=True)
    ap.add_argument("--issue", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--room", type=int, default=3300)
    a = ap.parse_args(argv)
    try:
        d = collect(a.plan, a.issue, a.base)
    except ValueError as e:
        print("plan gate: %s" % e)
        return 1
    print(json.dumps(d) if a.verb == "items" else card(d, a.issue, a.room))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
