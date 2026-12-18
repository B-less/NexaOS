"""Turn verified programs into train/validation files. Usage: python 04_build_dataset.py"""
import hashlib, json, os
from common import SYSTEM

def block(code): return f"```nx\n{code}\n```"
def is_val(task): return int(hashlib.md5(task.encode()).hexdigest(), 16) % 10 == 0

train, val = [], []
for l in open("data/verified.jsonl"):
    v = json.loads(l)
    if is_val(v["task"]):
        val.append({"task": v["task"], "expected": v["expected"]})
    else:
        train.append([{"role": "system", "content": SYSTEM}, {"role": "user", "content": v["task"]},
                      {"role": "assistant", "content": block(v["code"])}])
if os.path.exists("data/fixes.jsonl"):
    for l in open("data/fixes.jsonl"):
        f = json.loads(l)
        if is_val(f["task"]):
            continue
        u = (f"This NexaLang program fails.\n\nTask: {f['task']}\n\n{block(f['broken'])}\n\n"
             f"Compiler or runtime message:\n{f['error']}\n\nReturn the corrected program.")
        train.append([{"role": "system", "content": SYSTEM}, {"role": "user", "content": u},
                      {"role": "assistant", "content": block(f["fixed"])}])
with open("data/train.jsonl", "w") as f:
    for m in train: f.write(json.dumps({"messages": m}) + "\n")
with open("data/val_tasks.jsonl", "w") as f:
    for v in val: f.write(json.dumps(v) + "\n")
print(f"train examples: {len(train)}, held-out eval tasks: {len(val)}")
if len(train) < 300:
    print("Tip: aim for 500+ verified examples. Run 03_generate.py for more rounds.")
