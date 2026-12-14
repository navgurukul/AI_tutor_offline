"""Render a standup brief from its JSON into Markdown (for chat) and HTML (the visual board).

Usage: python3 -I render_brief.py .claude/team-lead/briefs/YYYY-MM-DD.json
Writes YYYY-MM-DD.md and YYYY-MM-DD.html beside it. Fails if any issue or PR reference lacks a title.
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parent.parent / "brief-template.html"
REPO = "https://github.com/navgurukul/AI_tutor_offline/"
problems: list[str] = []
TITLES: dict[int, str] = {}
# Free-text fields: a bare #N in them gets its short title added, so no number appears alone.
FREE = {"headline", "said", "action", "check", "first_note", "main_note", "review_note", "note", "why", "what", "state", "status", "text", "waiting_on"}
BARE = re.compile(r"#(\d+)(?!\d| \()")


def check_refs(node, where="brief"):
    """Every dict with an 'n' is an issue or PR reference and must carry kind and a title."""
    if isinstance(node, dict):
        if "n" in node:
            if not str(node.get("title", "")).strip():
                problems.append(f"{where}: #{node['n']} has no title")
            if node.get("kind") not in ("issue", "pr"):
                problems.append(f"{where}: #{node['n']} needs kind 'issue' or 'pr'")
        for k, v in node.items():
            check_refs(v, f"{where}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            check_refs(v, f"{where}[{i}]")


def collect_titles(node):
    if isinstance(node, dict):
        if "n" in node and node.get("title"):
            TITLES.setdefault(int(node["n"]), node.get("short") or node["title"])
        for v in node.values():
            collect_titles(v)
    elif isinstance(node, list):
        for v in node:
            collect_titles(v)


def expand(text, where):
    def sub(m):
        n = int(m.group(1))
        if n not in TITLES:
            problems.append(f"{where}: '#{n}' in text has no title; add it to extra_refs")
            return m.group(0)
        return f"#{n} ({TITLES[n]})"
    return BARE.sub(sub, text)


def expand_free(node, where="brief"):
    """Expand bare numbers in free text, in place. Flags are lists of free text too."""
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, str) and k in FREE:
                node[k] = expand(v, f"{where}.{k}")
            elif k == "flags" and isinstance(v, list):
                node[k] = [expand(x, f"{where}.flags") for x in v]
            else:
                expand_free(v, f"{where}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            expand_free(v, f"{where}[{i}]")


def ref(r, link=True):
    if not r:
        return "—"
    text = r.get("short") or r["title"]
    num = f"[#{r['n']}]({REPO}{'pull' if r['kind'] == 'pr' else 'issues'}/{r['n']})" if link else f"#{r['n']}"
    return f"{num} {text}"


def refs(rs):
    return "<br>".join(ref(r) for r in rs or []) or "—"


def cell(s):
    return str(s if s not in (None, "") else "—").replace("|", "\\|").replace("\n", " ")


def table(heads, rows):
    if not rows:
        return "Nothing.\n"
    out = ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)]
    out += ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows]
    return "\n".join(out) + "\n"


def with_note(r, note):
    if not r:
        return note or "—"
    return ref(r) + (f" ({note})" if note else "")


def markdown(d):
    day = date.fromisoformat(d["date"])
    s = d.get("since_summary", {})
    lines = [f"# Standup, {day:%A %-d %B %Y}", "", f"**{d.get('headline', '')}**", ""]
    figs = " · ".join(f"{f['label']}: **{f['value']}**" for f in d.get("figures", []))
    if figs:
        lines += [figs, ""]
    for key, label in (("merged", "Merged"), ("new", "New")):
        if s.get(key):
            lines.append(f"{label} since {d['since']}: " + "; ".join(ref(r, False) for r in s[key]) + ".")
    lines.append("")
    if d.get("wrap"):
        lines += ["## End of day", ""]
        lines.append(table(["", "What happened", "About"], [[{"risk": "🔴", "stale": "🟠", "done": "✅"}.get(w.get("level"), "⚪"), w["text"], refs(w.get("refs"))] for w in d["wrap"]]))
    lines += ["## Needs you, Mayur", ""]
    lines.append(table(["", "What", "About", "Why"], [
        [i + 1, f"**{n['what']}**", refs(n.get("refs")), n.get("why")] for i, n in enumerate(d.get("needs_you", []))]))
    lines += ["## Waiting for your OK", ""]
    lines.append(table(["", "Action", "On"], [[a["id"], a["text"], ref(a.get("ref"))] for a in d.get("actions", [])]))
    lines += ["## Who does what today", ""]
    lines.append(table(["Who", "Fix first", "Main task", "Review", "Note"], [
        [f"**{p['name']}**", with_note(p.get("first"), p.get("first_note")), with_note(p.get("main"), p.get("main_note")),
         with_note(p.get("review"), p.get("review_note")), p.get("note")] for p in d.get("people", [])]))
    stage = {"changes": "Waiting on the author", "review": "Waiting on a review", "approved": "Ready to merge", "draft": "Draft"}
    lines += ["## Your Claude agents today", ""]
    lines.append(table(["Issue", "Command", "Why", "Check"], [
        [ref(a.get("ref")), f"`{a['command']}`", a.get("why"), a.get("check")] for a in d.get("agents", [])]))
    if d.get("slack"):
        lines += ["## From Slack yesterday", ""]
        lines.append(table(["Who", "Said", "About", "What to do"], [
            [x["who"], x["said"], refs(x.get("refs")), x.get("action")] for x in d["slack"]]))
    lines += ["## Pull requests", ""]
    lines.append(table(["PR", "Author", "Stage", "Waiting on", "Lines", "Closes", "Flags"], [
        [ref(p), p["author"], stage.get(p["stage"], p["stage"]), p.get("waiting_on"), p.get("lines"),
         "; ".join(ref(r, False) for r in p.get("closes", [])) or "none", "; ".join(p.get("flags", []))] for p in d.get("prs", [])]))
    lines += ["## Watch", ""]
    lines.append(table(["", "What", "About"], [[{"risk": "🔴", "info": "⚪"}.get(w.get("level"), "🟠"), w["what"], refs(w.get("refs"))] for w in d.get("watch", [])]))
    if d.get("deploys"):
        lines += ["## Deploys to confirm", ""]
        lines.append(table(["Step", "From", "Status"], [[x["what"], refs(x.get("refs")), x.get("status")] for x in d["deploys"]]))
    if d.get("branches"):
        lines += ["## Branches to ask about", ""]
        lines.append(table(["Branch", "Owner", "State"], [[f"`{b['name']}`", b.get("owner"), b.get("state")] for b in d["branches"]]))
    return "\n".join(lines)


def main():
    src = Path(sys.argv[1])
    d = json.loads(src.read_text())
    check_refs(d)
    collect_titles(d)
    expand_free(d)
    if problems:
        sys.exit("Fix these before rendering:\n" + "\n".join(problems))
    src.with_suffix(".md").write_text(markdown(d))
    data = json.dumps(d, ensure_ascii=False).replace("</", "<\\/")
    src.with_suffix(".html").write_text(TEMPLATE.read_text().replace("/*DATA*/", data))
    print(f"wrote {src.with_suffix('.md')} and {src.with_suffix('.html')}")


if __name__ == "__main__":
    main()
