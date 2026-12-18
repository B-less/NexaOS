"""LoRA fine-tune a SMALL NexaLang model (~0.5B base -> ~400 MB q4 GGUF),
tuned to squeeze the most out of 0.5B: the student is loaded in 16-bit (it's
tiny, so no need for 4-bit QLoRA -> better quality), with a higher LoRA rank and
more epochs. The real lever is still DATA: run 03_generate.py long enough that
data/verified.jsonl has ~1000-3000 lines before training.

REQUIRES A CUDA GPU (Colab T4 / Kaggle T4-P100). You RUN the finished GGUF on CPU.

Env knobs:
  LORA_R      LoRA rank (default 32; try 64 with lots of data)
  EPOCHS      training epochs (default 3; 4-5 if underfitting, 2 if it memorises)
  STUDENT     base model (default unsloth/Qwen2.5-Coder-0.5B-Instruct)
  LOAD_4BIT   "1" to force 4-bit if VRAM is tight (default 16-bit)

Usage: python 05_finetune.py
"""
import os
from unsloth import FastLanguageModel
from datasets import load_dataset
from trl import SFTTrainer, SFTConfig

STUDENT = os.environ.get("STUDENT", "unsloth/Qwen2.5-Coder-0.5B-Instruct")
LORA_R = int(os.environ.get("LORA_R", "32"))
EPOCHS = float(os.environ.get("EPOCHS", "3"))
LOAD_4BIT = os.environ.get("LOAD_4BIT", "0") == "1"

# 0.5B is tiny: load it in 16-bit (not 4-bit) for a better fit; it still trains
# easily on a T4. Set LOAD_4BIT=1 only if you hit out-of-memory.
model, tok = FastLanguageModel.from_pretrained(STUDENT, max_seq_length=2048, load_in_4bit=LOAD_4BIT)
model = FastLanguageModel.get_peft_model(
    model, r=LORA_R, lora_alpha=LORA_R * 2, lora_dropout=0.0, use_gradient_checkpointing="unsloth",
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])

ds = load_dataset("json", data_files="data/train.jsonl")["train"]
print(f"training on {len(ds)} examples | base={STUDENT} | r={LORA_R} | epochs={EPOCHS}")
ds = ds.map(lambda ex: {"text": tok.apply_chat_template(ex["messages"], tokenize=False)})

trainer = SFTTrainer(model=model, tokenizer=tok, train_dataset=ds, args=SFTConfig(
    dataset_text_field="text", max_seq_length=2048,
    per_device_train_batch_size=4, gradient_accumulation_steps=4,   # effective batch 16
    num_train_epochs=EPOCHS, learning_rate=2e-4, warmup_ratio=0.05,
    lr_scheduler_type="cosine", logging_steps=20, output_dir="outputs",
    optim="adamw_8bit", weight_decay=0.01, seed=42, save_strategy="no"))
trainer.train()

model.save_pretrained("nexalang-lora"); tok.save_pretrained("nexalang-lora")
# ~400 MB q4_k_m GGUF for llama.cpp / Ollama / Unsloth Studio -- runs on CPU.
model.save_pretrained_gguf("nexalang-gguf", tok, quantization_method="q4_k_m")
print("saved: nexalang-lora/ (adapter) and nexalang-gguf/ (~400 MB GGUF)")
