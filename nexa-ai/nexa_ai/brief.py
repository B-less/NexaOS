"""Tool results as the model reads them: short plain text instead of indented
JSON.

The on-device model reads its prompt at ~40 tokens/s on a laptop CPU
(docs/NEXA_MIND.md), and every tool result is part of the prompt it reads
before it can say a word. Indented JSON spends most of those tokens on
spaces, quotes, braces and the same "~/Downloads/" in front of every name,
so file results are written as text here: names grouped under their folder,
long lists cut with "and N more", file contents as the text itself.

Only what the model reads changes; the window's chips and cards still get
the full result. A result in a shape this module doesn't know falls back to
compact JSON, so nothing is ever lost by being formatted wrong.
"""
import json

# The longest lists the model is shown; the rest is counted.
MAX_FILES = 25
MAX_ENTRIES = 40
MAX_GROUPS = 10
MAX_PER_GROUP = 6


def compact_json(result):
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _folder_and_name(path):
    folder, _, name = path.rpartition("/")
    return (folder + "/", name) if folder else ("", path)


def grouped(paths, limit):
    """Paths as one line per folder: "~/Documents/Taxes/: a.pdf, b.pdf",
    folders in the order they first appear, at most `limit` names."""
    order, by_folder = [], {}
    for p in paths[:limit]:
        folder, name = _folder_and_name(p)
        if folder not in by_folder:
            order.append(folder)
            by_folder[folder] = []
        by_folder[folder].append(name)
    lines = [f"{f}: {', '.join(by_folder[f])}" if f else ", ".join(by_folder[f]) for f in order]
    if len(paths) > limit:
        lines.append(f"...and {len(paths) - limit} more")
    return "\n".join(lines)


def _search(r):
    found = r["matches"]
    if not found:
        return "No files match."
    head = f"{len(found)} file{'s' if len(found) != 1 else ''} match"
    if len(found) > MAX_FILES:
        head += f" (first {MAX_FILES} shown; a narrower name or folder finds the rest)"
    return head + ":\n" + grouped(found, MAX_FILES)


def _list_dir(r):
    entries = r["entries"]
    dirs = [e["name"] + "/" for e in entries if e.get("type") == "folder"]
    files = [f"{e['name']} ({human(e.get('size', 0))})" for e in entries if e.get("type") != "folder"]
    out = [f"{r['path']}: {len(dirs)} folder{'s' if len(dirs) != 1 else ''}, "
           f"{len(files)} file{'s' if len(files) != 1 else ''}"]
    room = MAX_ENTRIES
    for label, items in (("folders", dirs), ("files", files)):
        if items:
            shown = items[:max(room, 0)]
            room -= len(shown)
            line = f"{label}: {', '.join(shown)}" if shown else f"{label}:"
            if len(items) > len(shown):
                line += f"{',' if shown else ''} ...and {len(items) - len(shown)} more"
            out.append(line)
    if not entries:
        out.append("(empty)")
    return "\n".join(out)


def _read_text(r):
    note = " (only the start; the file is longer)" if r.get("truncated") else ""
    return f"{r['path']}{note}:\n{r['text']}"


def _recent(r):
    files = r["files"]
    if not files:
        return f"Nothing changed in the last {r['days']} days."
    # Newest first, so files changed at the same time are next to each other.
    out, run = [f"Changed in the last {r['days']} days, newest first:"], []
    for i, f in enumerate(files):
        run.append(f["path"])
        if i + 1 == len(files) or files[i + 1]["changed"] != f["changed"]:
            out.append(f"{f['changed']}:\n  " + grouped(run, len(run)).replace("\n", "\n  "))
            run = []
    return "\n".join(out)


def _duplicates(r):
    groups = r["groups"]
    if not groups:
        return "No duplicate files."
    out = [f"{len(groups)} set{'s' if len(groups) != 1 else ''} of identical files; "
           f"deleting the extra copies frees {human(r.get('reclaimable_bytes', 0))}:"]
    for g in groups[:MAX_GROUPS]:
        files = g["files"]
        out.append(f"- {len(files)} copies of {human(g['size'])} each:")
        out.append("  " + grouped(files, MAX_PER_GROUP).replace("\n", "\n  "))
    if len(groups) > MAX_GROUPS:
        out.append(f"...and {len(groups) - MAX_GROUPS} more sets")
    return "\n".join(out)


def _folder_sizes(r):
    out = [f"{r['path']}: {r['total']} in all, {r['files_directly_here']} in files directly here. Biggest:"]
    out += [f"{b['name']}{'/' if b.get('folder') else ''} {b['size']}" for b in r["biggest"]]
    return "\n".join(out)


def _window(r):
    w = r.get("window") or {}
    return f"{w.get('title', '?')} ({w.get('app_id', '?')}, window {w.get('id', '?')})"


def _screen_elements(r):
    out = [_window(r) + ":"]
    out += r["elements"] or ["(nothing to press)"]
    if r.get("text"):
        out.append("Text on it: " + " · ".join(r["text"]))
    if r.get("cut"):
        out.append("(the window has more than this; act on what is listed)")
    return "\n".join(out)


def _pressed(r):
    now = r.get("now")
    return f"Pressed {r['pressed']}" + (f"; it is now {', '.join(now)}" if now else "") + f". Window: {_window(r)}"


FORMATS = {
    "screen_elements": _screen_elements,
    "press_element": _pressed,
    "search_files": _search,
    "list_dir": _list_dir,
    "read_text_file": _read_text,
    "recent_files": _recent,
    "find_duplicates": _duplicates,
    "folder_sizes": _folder_sizes,
}


def for_model(name, result):
    """The text the model reads for tool `name`'s result."""
    if isinstance(result, str):
        return result
    fmt = FORMATS.get(name)
    if fmt and isinstance(result, dict):
        try:
            return fmt(result)
        except (KeyError, TypeError, AttributeError, ValueError):
            pass
    return compact_json(result)
