"""Run your own seed programs through nexac to confirm the compiler settings work
before generating anything. Usage: python 02_check_seeds.py"""
import json
from common import verify

ok = bad = 0
for line in open("data/seeds.jsonl"):
    s = json.loads(line)
    if s["kind"] != "program":
        continue
    r = verify(s["code"])
    ok += r["status"] == "ok"
    bad += r["status"] != "ok"
    if r["status"] != "ok":
        print(s["source"], r["status"], r["error"][:200].replace("\n", " "))
print(f"compiled and ran: {ok}, failed: {bad}")
print("If nearly everything fails, fix NEXAC_BUILD / NEXAC_RUN first.")
