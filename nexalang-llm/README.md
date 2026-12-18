# NexaLang model pipeline

Goal: fine-tune a small open code model so it writes correct NexaLang, using your
compiler (`nexac`) to keep only code that really works.

## Steps
0. Build nexac (`cd nexalang && cargo build --release`) and put it on PATH.
   Check NEXALANG.md for the real build/run commands and set, for example:
   export NEXAC_BUILD="nexac build {src} -o {out}"   (adjust to match your CLI)
   export NEXAC_RUN="{out}"
1. python 01_collect_seeds.py /path/to/NexaOS/nexalang
2. python 02_check_seeds.py          # proves the compiler settings work
3. export ANTHROPIC_API_KEY=...      # then:
   python 03_generate.py --rounds 60 --per-round 5
   Repeat until data/verified.jsonl has 500 to 3000 lines.
4. python 04_build_dataset.py
5. Upload data/train.jsonl and 05_finetune.py to Google Colab (T4 GPU), run it.
6. python 06_eval.py nexalang-lora   and again with the base model to compare pass rates.
7. Run it locally: ollama create nexalang -f Modelfile  (use the GGUF from nexalang-gguf/)

## Notes
- Generated programs are executed. Run steps 2 and 3 in a container or VM.
- Programs only count if they compile, run cleanly and match the expected output.
- Failed attempts that were later fixed become "fix this error" training examples.
- NexaLang is changing (0.4 to 0.6). Delete data/ and rerun when the language changes.
- The model is only as good as the dataset: check some data/verified.jsonl entries by hand.
