"""Measure how often the model writes code that compiles and prints the right output.
Usage: python 06_eval.py nexalang-lora          (your tuned model)
       python 06_eval.py unsloth/Qwen2.5-Coder-1.5B-Instruct   (baseline to compare)
"""
import json, sys
from unsloth import FastLanguageModel
from common import SYSTEM, verify, extract_code

model, tok = FastLanguageModel.from_pretrained(sys.argv[1], max_seq_length=2048, load_in_4bit=True)
FastLanguageModel.for_inference(model)
tasks = [json.loads(l) for l in open("data/val_tasks.jsonl")]
passed = 0
for t in tasks:
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": t["task"]}]
    ids = tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt").to("cuda")
    out = model.generate(input_ids=ids, max_new_tokens=700, temperature=0.2, do_sample=True)
    code = extract_code(tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True))
    r = verify(code, t["expected"])
    passed += r["status"] == "ok"
    print(r["status"], "|", t["task"][:70])
print(f"\nPASS RATE: {passed}/{len(tasks)} = {passed/max(1,len(tasks)):.0%}")
