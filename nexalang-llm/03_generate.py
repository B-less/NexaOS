"""Generate NexaLang training programs with a LOCAL open "teacher" model on the
GPU (distillation) -- no API key, no account, no cost. nexac is the judge: a
program is kept only if it compiles and runs cleanly, and its real output is
recorded as the expected output. Failed-then-fixed attempts become "fix this
error" examples.

Runs on the same free Colab/Kaggle GPU as the fine-tune. The teacher loads in
4-bit; this script is its own process, so the GPU is freed again when it exits
(before 05_finetune.py loads the small student).

Usage: python 03_generate.py --rounds 40 --per-round 5
Env knobs:
  TEACHER_MODEL       default unsloth/Qwen2.5-Coder-7B-Instruct
                      (use ...-3B-Instruct on a smaller GPU)
  TEACHER_MAXSEQ      context length (default 8192)
  TEACHER_SPEC_CHARS  spec excerpt fed to the teacher (default 8000)
"""
import argparse
import hashlib
import json
import os
import random
import re
import time

import torch
from unsloth import FastLanguageModel
from transformers.utils import logging as hf_logging

from common import verify, extract_code

# Quiet the per-call "max_new_tokens vs max_length" notice (harmless: we set
# max_new_tokens on purpose and it takes precedence). Otherwise it floods the log.
hf_logging.set_verbosity_error()

TEACHER = os.environ.get("TEACHER_MODEL", "unsloth/Qwen2.5-Coder-7B-Instruct")
MAXSEQ = int(os.environ.get("TEACHER_MAXSEQ", "8192"))
SPEC_CHARS = int(os.environ.get("TEACHER_SPEC_CHARS", "8000"))

TOPICS = ["integer arithmetic and loops", "lists and bounds checks", "enums and exhaustive match",
          "optional ?T values", "error handling with !T and ?", "modules and pub", "string handling",
          "recursion", "sorting and searching", "the json standard module", "the files standard module",
          "the time standard module", "small data-processing programs", "state machines",
          "struct-like data and functions", "printing formatted output"]

ap = argparse.ArgumentParser()
ap.add_argument("--rounds", type=int, default=40)
ap.add_argument("--per-round", type=int, default=5)
ap.add_argument("--max-minutes", type=float, default=0.0,
                help="generate for this many minutes instead of a fixed count (0 = use rounds)")
args = ap.parse_args()

spec = open("data/spec.txt").read()[:SPEC_CHARS]
seeds = [json.loads(l) for l in open("data/seeds.jsonl")]
seeds = [s for s in seeds if s["kind"] in ("program", "snippet")]
if not seeds:
    raise SystemExit("no seed programs -- run 01_collect_seeds.py first")

print(f"loading teacher {TEACHER} (4-bit, ctx {MAXSEQ}); first run downloads a few GB...")
model, tok = FastLanguageModel.from_pretrained(TEACHER, max_seq_length=MAXSEQ, load_in_4bit=True)
FastLanguageModel.for_inference(model)
model.generation_config.max_length = None  # we drive length with max_new_tokens


def ask(prompt, max_new=1600, temperature=0.7):
    msgs = [{"role": "user", "content": prompt}]
    ids = tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt")
    if ids.shape[1] > MAXSEQ - max_new:          # keep room to generate
        ids = ids[:, -(MAXSEQ - max_new):]
    ids = ids.to(model.device)
    with torch.no_grad():
        out = model.generate(input_ids=ids, max_new_tokens=max_new, do_sample=True,
                             temperature=temperature, top_p=0.95, pad_token_id=tok.eos_token_id)
    return tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True)


def gen_prompt(topic, examples):
    ex = "\n\n".join(f"```nx\n{e['code'][:1000]}\n```" for e in examples)
    return f"""You write ONE small NexaLang program. Use ONLY features shown in this spec and examples.

SPEC (excerpt):
{spec}

EXAMPLE NexaLang PROGRAMS:
{ex}

Write one complete, compilable NexaLang program about: {topic}.
It must print deterministic output (no input, no randomness, no clock, no files).
Reply with exactly: a line "TASK: <one sentence>", then the program in one ```nx code block."""


def fix_prompt(task, code, err):
    return (f"Using NexaLang (same spec as before).\nThe program below fails.\nTask: {task}\n\n"
            f"```nx\n{code}\n```\n\nError:\n{err}\n\nReturn ONLY the corrected program in one ```nx block.")


def parse(raw):
    m = re.search(r"TASK:\s*(.+)", raw)
    task = m.group(1).strip() if m else None
    return task, extract_code(raw)


# Dedup across runs too: 03 appends, so remember what's already verified.
seen = set()
if os.path.exists("data/verified.jsonl"):
    for l in open("data/verified.jsonl"):
        try:
            seen.add(hashlib.md5(json.loads(l)["code"].encode()).hexdigest())
        except Exception:
            pass
print(f"starting with {len(seen)} programs already verified")

n_ok, n_fix, i = 0, 0, 0
total = args.rounds * args.per_round
budget = args.max_minutes * 60
start = time.time()
with open("data/verified.jsonl", "a") as vf, open("data/fixes.jsonl", "a") as ff:
    while (time.time() - start < budget) if budget > 0 else (i < total):
        i += 1
        topic = random.choice(TOPICS)
        try:
            # vary temperature a little for more diverse programs
            task, code = parse(ask(gen_prompt(topic, random.sample(seeds, min(3, len(seeds)))),
                                   temperature=random.uniform(0.5, 0.9)))
        except Exception as e:
            print(f"[{i}] gen error: {e}")
            continue
        if not code:
            continue
        if not task:
            task = f"Write a NexaLang program about {topic}."
        # nexac is the judge: keep it if it compiles and runs cleanly (expected=None),
        # and record what it actually printed as the expected output.
        failures, r = [], None
        for _ in range(3):
            r = verify(code)
            if r["status"] == "ok":
                break
            failures.append({"code": code, "error": r["error"]})
            try:
                code = extract_code(ask(fix_prompt(task, code, r["error"]), temperature=0.4))
            except Exception:
                break
        if not r or r["status"] != "ok":
            continue
        h = hashlib.md5(code.encode()).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        vf.write(json.dumps({"task": task, "code": code, "expected": r["stdout"]}) + "\n")
        vf.flush()
        n_ok += 1
        for f in failures:
            ff.write(json.dumps({"task": task, "broken": f["code"], "error": f["error"], "fixed": code}) + "\n")
            ff.flush()
            n_fix += 1
        if n_ok == 1 or n_ok % 10 == 0:
            mins = (time.time() - start) / 60
            print(f"[{i} tries, {mins:.0f} min] new_verified={n_ok} total={len(seen)} fix_examples={n_fix}")

mins = (time.time() - start) / 60
print(f"done in {mins:.0f} min: tries={i}, new_verified={n_ok}, "
      f"total_verified={len(seen)}, fix_examples={n_fix}")
