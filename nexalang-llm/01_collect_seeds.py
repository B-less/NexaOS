"""Collect seed programs and the language spec from your NexaLang repo.
Usage: python 01_collect_seeds.py /path/to/NexaOS/nexalang
"""
import json, pathlib, re, sys

root = pathlib.Path(sys.argv[1])
seeds, spec = [], []
for p in root.rglob("*.nx"):
    if "target" in p.parts:
        continue
    code = p.read_text(errors="ignore").strip()
    low = str(p).lower()
    kind = "should_fail" if any(w in low for w in ("reject", "fail", "invalid", "error", "bad")) else "program"
    if code:
        seeds.append({"source": str(p.relative_to(root)), "kind": kind, "code": code})
for p in root.rglob("*.md"):
    if "target" in p.parts:
        continue
    text = p.read_text(errors="ignore")
    spec.append(f"\n\n# FILE: {p.relative_to(root)}\n{text}")
    for m in re.findall(r"```(?:nx|nexa|nexalang)\s*\n(.*?)```", text, re.S):
        seeds.append({"source": f"{p.name} (doc snippet)", "kind": "snippet", "code": m.strip()})

out = pathlib.Path("data")
out.mkdir(exist_ok=True)
with open(out / "seeds.jsonl", "w") as f:
    for s in seeds:
        f.write(json.dumps(s) + "\n")
(out / "spec.txt").write_text("".join(spec)[:80000])
print(f"{len(seeds)} seeds, spec {sum(map(len, spec))} chars")
print("Check data/seeds.jsonl: files marked should_fail are guessed from file names.")
