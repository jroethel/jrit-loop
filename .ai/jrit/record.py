#!/usr/bin/env python3
"""Chain kit record: writes or edits the one record comment on the run's issue.

`python3 .ai/jrit/record.py <end node>` (cwd = the run worktree) prints the record text and posts it; it
does nothing at `planned` and `handed-off`, and always exits 0. Stdlib only; every gh call is time-limited.
"""
import json
import os
import re
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True  # no __pycache__ in .ai/jrit/ or the template kit
SKIP_ENDS = ("planned", "handed-off")
SUCCESS_ENDS = ("ok", "merged-only")
SECTION_STARTS = ("Done:", "Landed:", "Stopped:", "Restart:", "Earlier lineage", "```")


def git(*args):
    r = subprocess.run(["git"] + list(args), capture_output=True)
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def git_path(name):
    p = git("rev-parse", "--git-path", name)
    return p if os.path.isabs(p) else os.path.join(os.getcwd(), p)


def first(text):
    return (text.strip().splitlines() or [""])[0]


def run_record():
    """The run's cockpit record, {} when unreadable."""
    url = "%s/api/v1/p/%s/runs/%s" % (os.environ.get("CEZ_API_URL", ""), os.environ.get("CEZ_PROJECT_ID", ""),
                                      os.environ.get("CEZ_RUN_ID", ""))
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return {}


def jrit_core(root):
    env = os.environ.get("JRIT_CORE_ROOT")
    if env:
        return env
    if os.path.isfile(os.path.join(root, "scripts", "chain-restart.sh")):
        return root
    return os.path.join(os.path.dirname(root), "jrit-core")


def items(issue, base):
    """(collect.py items as a dict or None, the reason it is unreadable)."""
    def run(*cmd):
        r = subprocess.run(["python3"] + list(cmd), capture_output=True)
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")

    rc, out = run(os.path.join(HERE, "plan_tool.py"), "find-plan", "--base", base)
    if rc:
        return None, first(out)
    rc, out = run(os.path.join(HERE, "collect.py"), "items", "--plan", out.strip(), "--issue", issue, "--base", base)
    try:
        return json.loads(out), ""
    except ValueError:
        return None, first(out) or "collect.py gave no output"


def carried(old):
    """The Skipped and Still ahead lines of an older comment, `none` left out."""
    keep, on = [], False
    for line in old.splitlines():
        if line.startswith("Earlier lineage") or line.startswith("```"):
            break
        if line in ("Skipped:", "Still ahead:"):
            on = True
        elif line.startswith(SECTION_STARTS):
            on = False
        elif on and line.strip() and line != "none" and not line.startswith("none ("):
            keep.append(line)
    return keep


def earlier(old):
    """The Earlier lineage blocks an older comment already carries, kept verbatim."""
    old = old.split("\n```jrit-record-data")[0].splitlines()
    return next((old[k:] for k, line in enumerate(old) if line.startswith("Earlier lineage")), [])


def gh(args, stdin=None):
    r = subprocess.run(["gh"] + args, input=stdin, capture_output=True, text=True,
                       timeout=int(os.environ.get("JRIT_GH_TIMEOUT_S", "20")))
    if r.returncode:
        raise RuntimeError(first(r.stderr) or "gh exited %d" % r.returncode)
    return r.stdout


def comments_of(issue):
    # ponytail: first 100 comments only; page when an issue outgrows that
    return json.loads(gh(["api", "repos/{owner}/{repo}/issues/%s/comments?per_page=100" % issue]) or "[]")


def post(issue, mine, text):
    """Edits the comment carrying the record marker in place, else creates it."""
    if mine:
        gh(["api", "-X", "PATCH", "repos/{owner}/{repo}/issues/comments/%s" % mine["id"], "-f", "body=" + text])
    else:
        gh(["issue", "comment", issue, "--body-file", "-"], stdin=text)


def main(argv):
    end = argv[0] if argv else ""
    if not end or end in SKIP_ENDS:
        return 0
    issue = read(git_path("jrit-chain-issue")).strip()
    if not issue:
        print("record: no jrit-chain-issue; nothing recorded", file=sys.stderr)
        return 0
    base = read(git_path("jrit-chain-base")).strip()
    B = base[len("origin/"):] if base.startswith("origin/") else base
    common = os.path.abspath(git("rev-parse", "--git-common-dir"))
    ids = [l.strip() for l in read(os.path.join(common, "jrit-lineage-I%s" % issue)).splitlines() if l.strip()]
    run_id = os.environ.get("CEZ_RUN_ID", "")
    root = ids[0] if ids else run_id
    root8 = root[:8] or "none"
    rec = run_record()
    error = rec.get("error") or ""
    log = read(os.path.join(common, "jrit-writes-%s.log" % root8)).splitlines()
    pushed = read(git_path("jrit-chain-pushed")).strip()
    sha = pushed
    if not sha and end == "merged-only":
        sha = git("rev-parse", "--verify", "-q", "jrit/squash-I%s" % issue)
    d, why = items(issue, base)
    success = end in SUCCESS_ENDS
    state = ("waiting at the merge card" if end == "merge-card"
             else "ended %s (%s)" % (end, "success" if success else "failed"))

    lines = ["<!-- jrit-record issue=%s lineage=%s end=%s -->" % (issue, root, end),
             "Chain record for #%s: %s" % (issue, state),
             "Run %s (%s); lineage %s, %d runs." % (run_id[:8], rec.get("workflow") or "unknown", root8, len(ids) or 1)]
    done = [l for l in log if l.startswith("write: ")]
    lines += ["Done:"] + (done or ["none"])
    reason = ""
    if log and log[0].startswith("writes: skipped: "):
        reason = log[0][len("writes: skipped: "):]
    elif end == "merged-only":
        reason = "choice 3 (Merge only): nothing was pushed"
    elif not success and end != "merge-card" and not done:
        reason = "the tracker writes: the run ended before them"
    lines.append("Skipped:")
    lines += ["- " + reason] if reason else ["none"]
    if reason and sha:
        lines.append("Later: bash .ai/jrit/stage-writes.sh later %s" % issue)
    lines.append("Still ahead:")
    ahead = []
    if d:
        ahead = ["[J%d] %s" % (k, j["text"]) for k, j in enumerate(d["judgment"], 1)]
        ahead += ["[A%d] %s on #%s: %s" % (k, a["id"], a["issue"], a["text"]) for k, a in enumerate(d["after"], 1)]
    lines += ahead or (["none"] if d else ["none (%s)" % why])
    if not success and end != "merge-card":
        parts = []
        if pushed:
            parts.append("pushed %s to %s" % (pushed[:12], B))
        unit = git("rev-parse", "--verify", "-q", "refs/jrit/I%s/unit-head" % issue)
        if unit:
            parts.append("units through %s" % unit[:12])
        lines.append("Landed: " + ("; ".join(parts) or "nothing"))
        lines.append("Stopped: " + (error or "ended at %s" % end))
        lines.append("Restart: bash %s/scripts/chain-restart.sh %s %s"
                     % (jrit_core(os.path.dirname(common)), os.environ.get("CEZ_PROJECT_ID", ""), run_id))
    mine, old, problem = None, "", ""
    try:
        prefix = "<!-- jrit-record issue=%s " % issue
        mine = next((c for c in comments_of(issue) if c.get("body", "").startswith(prefix)), None)
        old = mine["body"] if mine else ""
    except Exception as e:
        problem = first(str(e)) or type(e).__name__
    m = re.match(r"<!-- jrit-record issue=\S+ lineage=(\S+) ", old)
    if m and m.group(1) != root:
        lines.append("Earlier lineage %s:" % m.group(1)[:8])
        lines += carried(old)
    lines += earlier(old)
    lines += ["```jrit-record-data",
              json.dumps({"sha": sha, "base": B, "root": root, "writes": d["writes"] if d else []}),
              "```"]
    text = "\n".join(lines)
    if not problem:
        try:
            post(issue, mine, text)
        except Exception as e:
            problem = first(str(e)) or type(e).__name__
    if problem:
        print("record: not posted: %s" % problem, file=sys.stderr)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
