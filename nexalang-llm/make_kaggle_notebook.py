#!/usr/bin/env python3
"""Generate the Kaggle 10-hour notebook: time-boxed local-teacher generation,
a stronger 0.5B fine-tune, and BOTH the model and the verified dataset saved to
/kaggle/working as downloadable zips."""
import json, os

SRC = os.path.dirname(os.path.abspath(__file__))
FILES = ["common.py", "01_collect_seeds.py", "02_check_seeds.py", "03_generate.py",
         "04_build_dataset.py", "05_finetune.py", "06_eval.py", "Modelfile"]


def md(t):
    return {"cell_type": "markdown", "metadata": {}, "source": t}


def code(t):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": t}


cells = []

cells.append(md("""# NexaLang 0.5B — 10-hour Kaggle run (free, no API key)

Spends most of a Kaggle GPU session **generating verified NexaLang data** with a
local `Qwen2.5-Coder-7B` teacher (judged by your real `nexac`), then fine-tunes a
**0.5B** student hard on it. Outputs, saved to `/kaggle/working` for download:
- **`nexalang-model.zip`** — the ~400 MB q4 GGUF (+ LoRA adapter)
- **`nexalang-dataset.zip`** — the verified program corpus (`verified.jsonl`,
  fix examples, train/val splits, spec)

**How to run it for real (headless, up to 12 h):**
1. Settings → **Accelerator: GPU** (T4 x2 or P100), **Internet: On**.
2. **Save Version → Save & Run All (Commit)** — this runs the whole notebook in
   the background up to 12 h and keeps `/kaggle/working`. (Don't rely on the
   interactive window; it times out when idle.)
3. When it finishes, open the version → **Output** → download the two zips.

Honest note: a 0.5B won't "master" NexaLang like a frontier model, but a large
verified dataset + this training gets it genuinely good at common patterns. For
more, raise `EPOCHS`/data, or step the student up to the 1.5B base (bigger file)."""))

cells.append(md("## 1 · Build `nexac`, install deps"))
cells.append(code(
"""import os, shutil, subprocess
print("Kaggle" if os.path.exists("/kaggle") else "Colab/other")
!apt-get -qq update && apt-get -qq install -y build-essential pkg-config libcurl4-openssl-dev zip >/dev/null
if not shutil.which("cargo"):
    !curl -sSf https://sh.rustup.rs | sh -s -- -y -q
os.environ["PATH"] = os.path.expanduser("~/.cargo/bin") + ":" + os.environ["PATH"]
if not os.path.isdir("NexaOS"):
    !git clone --depth 1 https://github.com/B-less/NexaOS.git
print("building nexac (~2-4 min)...")
assert subprocess.run("cd NexaOS/nexalang && cargo build --release", shell=True).returncode == 0, "nexac build failed"
os.environ["PATH"] = os.path.abspath("NexaOS/nexalang/target/release") + ":" + os.environ["PATH"]
os.environ["NEXAC_BUILD"] = "nexac build {src} -o {out}"
os.environ["NEXAC_RUN"] = "{out}"
print(subprocess.run(["nexac", "--version"], capture_output=True, text=True).stdout.strip() or "nexac on PATH")"""))

cells.append(code(
"""!pip install -q datasets trl
!pip install -q unsloth
import torch
assert torch.cuda.is_available(), "No GPU! Settings -> Accelerator -> GPU."
print("GPU:", torch.cuda.get_device_name(0))"""))

cells.append(md("## 2 · Write the pipeline files"))
cells.append(code("""import os\nos.makedirs("nexalang-llm/data", exist_ok=True)\nprint("ready")"""))
for name in FILES:
    with open(os.path.join(SRC, name)) as f:
        cells.append(code(f"%%writefile nexalang-llm/{name}\n{f.read()}"))

cells.append(md("## 3 · Seeds, then ~6.5 h of data generation\nThe teacher drafts programs; `nexac` keeps only those that compile and run. More\nspec in context = higher yield, so we raise it here. `03` dedups and appends, so\nyou can re-commit to add even more data later."))
cells.append(code(
"""%cd nexalang-llm
!python 01_collect_seeds.py ../NexaOS/nexalang
!python 02_check_seeds.py"""))
cells.append(code(
"""import os
os.environ["TEACHER_SPEC_CHARS"] = "16000"   # feed the teacher more of the language
os.environ["TEACHER_MAXSEQ"] = "16384"
# Time-boxed: generate for ~6.5 h, leaving margin to train within Kaggle's 12 h.
# Lower this if you expect a very large dataset (training time grows with it).
!python 03_generate.py --max-minutes 390
!wc -l data/verified.jsonl"""))
cells.append(code("""!python 04_build_dataset.py"""))

cells.append(md("## 4 · Fine-tune the 0.5B hard"))
cells.append(code(
"""import os
os.environ["EPOCHS"] = "4"     # more passes over the data
os.environ["LORA_R"] = "32"    # higher-capacity adapter
!python 05_finetune.py"""))

cells.append(md("## 5 · Evaluate (tuned vs base)"))
cells.append(code(
"""!python 06_eval.py nexalang-lora
print("---- baseline ----")
!python 06_eval.py unsloth/Qwen2.5-Coder-0.5B-Instruct"""))

cells.append(md("## 6 · Save model + dataset (+ Ollama Modelfile) for download"))
cells.append(code(
"""import os, re, glob, shutil
# Put a ready-to-run Ollama Modelfile INSIDE nexalang-gguf/, FROM = the real .gguf.
g = sorted(glob.glob("nexalang-gguf/*.gguf"))
if g:
    name = os.path.basename(g[0])
    mf = open("Modelfile").read()                               # the template we wrote earlier
    mf = re.sub(r"(?m)^FROM .*$", "FROM ./" + name, mf, count=1)  # point at this .gguf, in-dir
    open("nexalang-gguf/Modelfile", "w").write(mf)
    print("Modelfile -> nexalang-gguf/ (FROM ./%s)" % name)

# The verified NexaLang corpus (the "database") ...
!zip -qr ../nexalang-dataset.zip data/verified.jsonl data/fixes.jsonl data/train.jsonl data/val_tasks.jsonl data/seeds.jsonl data/spec.txt 2>/dev/null
# ... and the model + Modelfile.
!zip -qr ../nexalang-model.zip nexalang-gguf nexalang-lora 2>/dev/null
if os.path.isdir("/kaggle/working"):
    for z in ["../nexalang-dataset.zip", "../nexalang-model.zip"]:
        if os.path.exists(z): shutil.copy(z, "/kaggle/working/")
    if os.path.isdir("nexalang-gguf"):
        shutil.copytree("nexalang-gguf", "/kaggle/working/nexalang-gguf", dirs_exist_ok=True)
    print("Saved to /kaggle/working (download from the version's Output tab):")
    print("  nexalang-model.zip   (~400 MB GGUF + Modelfile + adapter)")
    print("  nexalang-dataset.zip (verified NexaLang programs + train/val)")
else:
    try:
        from google.colab import files
        files.download("../nexalang-model.zip"); files.download("../nexalang-dataset.zip")
    except Exception:
        print("zips at ../nexalang-model.zip and ../nexalang-dataset.zip")
print("\\nRun locally: unzip nexalang-model.zip, then:")
print("  cd nexalang-gguf && ollama create nexalang -f Modelfile && ollama run nexalang")"""))

nb = {"cells": cells,
      "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                   "language_info": {"name": "python"}, "accelerator": "GPU"},
      "nbformat": 4, "nbformat_minor": 5}
out = os.path.join(SRC, "nexalang_kaggle_10h.ipynb")
with open(out, "w") as f:
    json.dump(nb, f, indent=1)
print("wrote", out, "with", len(cells), "cells")
