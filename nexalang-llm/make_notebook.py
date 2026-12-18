#!/usr/bin/env python3
"""Generate a self-contained Colab/Kaggle notebook for the NexaLang pipeline.
Local-teacher version: no API key. Embeds the hardened pipeline files via
%%writefile so the notebook is the only thing you upload."""
import json, os

SRC = os.path.dirname(os.path.abspath(__file__))  # this folder holds the pipeline
FILES = ["common.py", "01_collect_seeds.py", "02_check_seeds.py", "03_generate.py",
         "04_build_dataset.py", "05_finetune.py", "06_eval.py"]


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text}


def code(text):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": text}


cells = []

cells.append(md("""# NexaLang model — full pipeline on Colab / Kaggle (no API key)

Teaches a small (~0.5B) model to write NexaLang, verifying every program with your
real `nexac` compiler. **Fully free:** a local open "teacher" model
(`Qwen2.5-Coder-7B`) drafts the programs on the same GPU — no Anthropic/OpenAI key,
no account, no cost. Classic distillation: free 7B teacher → your 0.5B student.

**Before you start**
- **Colab:** Runtime → Change runtime type → **T4 GPU**.
- **Kaggle:** Settings → **Accelerator: GPU** (T4 x2 or P100), **and Internet: On**
  (needed for apt, git clone, pip and the model downloads).

Run top to bottom. The teacher download (~5 GB) and generation take a while; the
fine-tune needs the GPU. Generated programs are compiled and run — fine here
because the VM is disposable and `common.py` caps CPU/memory/files per run."""))

cells.append(md("## 1 · System setup — build `nexac`, install deps"))
cells.append(code(
"""import os, shutil, subprocess
IS_KAGGLE = os.path.exists("/kaggle")
print("Platform:", "Kaggle" if IS_KAGGLE else "Colab/other")

# nexac emits C and compiles it; libcurl is for NexaLang's `network` module.
!apt-get -qq update && apt-get -qq install -y build-essential pkg-config libcurl4-openssl-dev zip >/dev/null
print("apt deps ready")

# Rust toolchain (for building nexac)
if not shutil.which("cargo"):
    !curl -sSf https://sh.rustup.rs | sh -s -- -y -q
os.environ["PATH"] = os.path.expanduser("~/.cargo/bin") + ":" + os.environ["PATH"]

# Clone NexaOS (public) and build the compiler
if not os.path.isdir("NexaOS"):
    !git clone --depth 1 https://github.com/B-less/NexaOS.git
print("Building nexac (first time ~2-4 min)...")
r = subprocess.run("cd NexaOS/nexalang && cargo build --release", shell=True)
assert r.returncode == 0, "nexac build failed"

nexac_dir = os.path.abspath("NexaOS/nexalang/target/release")
os.environ["PATH"] = nexac_dir + ":" + os.environ["PATH"]
os.environ["NEXAC_BUILD"] = "nexac build {src} -o {out}"
os.environ["NEXAC_RUN"] = "{out}"
print(subprocess.run(["nexac", "--version"], capture_output=True, text=True).stdout.strip() or "nexac on PATH")"""))

cells.append(code(
"""# Python deps. unsloth provides BOTH the teacher (generation) and the student
# (fine-tune) -- no API client needed. Pulls torch/transformers; a few minutes.
!pip install -q datasets trl
!pip install -q unsloth
import torch
print("deps ready | CUDA:", torch.cuda.is_available(),
      torch.cuda.get_device_name(0) if torch.cuda.is_available() else "-- set a GPU runtime!")"""))

cells.append(md("## 2 · Write the pipeline files (hardened, local-teacher)"))
cells.append(code("""import os\nos.makedirs("nexalang-llm/data", exist_ok=True)\nprint("nexalang-llm/ ready")"""))
for name in FILES:
    with open(os.path.join(SRC, name)) as f:
        body = f.read()
    cells.append(code(f"%%writefile nexalang-llm/{name}\n{body}"))

cells.append(md("""## 3 · Seeds → generate (local teacher) → dataset
Step 3 loads the 7B teacher, has it draft programs, and keeps only those your
`nexac` compiles and runs. Start small to confirm the chain, then raise
`--rounds` until `data/verified.jsonl` has ~1000-2000 lines. On a smaller GPU set
`TEACHER_MODEL=unsloth/Qwen2.5-Coder-3B-Instruct` first."""))
cells.append(code(
"""%cd nexalang-llm
!python 01_collect_seeds.py ../NexaOS/nexalang
!python 02_check_seeds.py"""))
cells.append(code(
"""# Local-teacher generation (no key). First call downloads the 7B (~5 GB).
# --rounds x --per-round = programs attempted. Raise once it's working.
!python 03_generate.py --rounds 40 --per-round 5
!wc -l data/verified.jsonl"""))
cells.append(code("""!python 04_build_dataset.py"""))

cells.append(md("## 4 · Fine-tune the 0.5B student (needs the GPU)"))
cells.append(code(
"""import torch
assert torch.cuda.is_available(), "No GPU! Set a GPU runtime (Colab: T4; Kaggle: Accelerator GPU)."
print("GPU:", torch.cuda.get_device_name(0))
!python 05_finetune.py"""))

cells.append(md("## 5 · Evaluate — tuned vs base"))
cells.append(code(
"""!python 06_eval.py nexalang-lora
print("---- baseline for comparison ----")
!python 06_eval.py unsloth/Qwen2.5-Coder-0.5B-Instruct"""))

cells.append(md("## 6 · Download the model (~400 MB GGUF)"))
cells.append(code(
"""import os, shutil
!zip -qr ../nexalang-model.zip nexalang-gguf nexalang-lora
try:
    from google.colab import files
    files.download("../nexalang-model.zip")
except Exception:
    if os.path.exists("/kaggle/working"):
        shutil.copytree("nexalang-gguf", "/kaggle/working/nexalang-gguf", dirs_exist_ok=True)
        print("Kaggle: copied nexalang-gguf -> /kaggle/working (grab it from the Output panel)")
    else:
        print("Model saved at ../nexalang-model.zip")"""))

nb = {"cells": cells,
      "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                   "language_info": {"name": "python"}, "accelerator": "GPU"},
      "nbformat": 4, "nbformat_minor": 5}

out = os.path.join(SRC, "nexalang_colab_kaggle.ipynb")
with open(out, "w") as f:
    json.dump(nb, f, indent=1)
print("wrote", out, "with", len(cells), "cells")
