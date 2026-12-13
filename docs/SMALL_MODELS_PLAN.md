# Small models for small jobs (plan, 2026-12-13)

Instead of one big model that does everything, NexaOS uses several small
models, each trained or chosen for one job. A router in front decides
which one a request needs. The big language model only writes text.

## Why

- **Memory.** A model big enough to do everything well is a 7B-class model:
  4.7 GB and about 4× slower than the 1.5B on the reference HP (i5-8365U,
  8 GB). Small models that load only when needed use about 5 MB for most
  requests.
- **Speed.** A tiny classifier answers in microseconds; a language model
  first has to read its whole prompt (~40 tokens/s on the HP).
- **Accuracy.** A small model trained for one job beats a general model
  of the same size at that job. Measured: the general 1.5B finished a
  two-step Settings task but with a stray press, and turned "turn down the
  volume" into "set the volume to 50 %" (docs/MICROBRAIN.md).

## The models

| Job | Model | Size | Loaded |
|---|---|---|---|
| **Router:** a plain command, or a job for a model? | `nexa-intent` (exists, in MicroBrain) plus the `route` rules | ~2 MB | always |
| Spot risky actions in any wording | `nexa-guard` (built, same kind as `nexa-intent`) | ~0.5 MB | in MicroBrain |
| Plan app tasks: given the goal and the window's buttons, choose the next step | Qwen2.5-0.5B trained for this one job | ~0.4 GB | on demand |
| Find things on screen | UGround-V1-2B (built) | 2.3 GB | on demand |
| Search files and notes by meaning | nomic-embed-text v1.5 | 0.14 GB | on demand |
| Hearing / voice | Whisper base.en / Kokoro-82M (built) | 0.08 / 0.33 GB | on demand |
| Write answers, summaries, emails | the 1.5B chat model (built) | 1.1 GB | only for writing |

## How a request flows

- **"Turn on dark mode", "turn down the volume":** the router, about
  60 ms, no language model.
- **"In Settings, turn off glass windows and make the accent blue":**
  1. the router passes it to the planner
  2. the planner reads the window's buttons (nexa-screen) and presses
     them, one step at a time
  3. a fixed sentence reports what was done
  The chat model never loads.
- **"Click Sign in on this page":** the planner, plus UGround for where.
- **"Summarise this PDF", "write an email to Kofi":** the writer.

## Memory on the reference HP (8 GB)

- Always loaded: the router and the risk classifier, about 5 MB together.
- An app task by sight (the planner plus UGround): about 3.5 GB, the
  heaviest case.
- nexa-mindd loads each model only when it fits. It reads free memory and
  memory pressure (from nexa-kerneld) and unloads the model used longest
  ago first.

## Training the planner without labelling by hand

The headless test (`scripts/test-nexa-screen.sh`) already opens Settings
and reads every control with its name and state. A script can generate
thousands of tasks with their correct steps from that:
- "turn off X" → press the page X is on → press X
- "set Y to Z" → choose Z in Y

Then:
- Train Qwen2.5-0.5B on them on a cloud GPU (a free Kaggle or Colab
  T4 is enough for 0.5B).
- Keep some apps out of training, so the test measures the planner on
  apps it has never seen.

## Order of work (each step only if it measures better)

1. **Router in front of Nexa AI: done 2026-12-13.**
   - MicroBrain's `route` command and Nexa AI's quick path; it also
     works with no language model installed.
   - 72 % / 57 % of the hand-written command sets are taken at once,
     with no wrong command.
   - 64 ms instead of 6.5-39 s through the 1.5B model.
   - Tests: `tests/route.tsv` (53 everyday requests, each "do it now" or
     "send to the model"), `common/tests/test_ai_router.py`.
2. **Model scheduler in nexa-mindd.**
   - Each role has a memory cost; load only what fits and unload the
     model used longest ago.
   - Profiles for 4 / 8 / 16 GB.
   - Chat and vision already run as separate servers; this generalises
     that.
3. **Training data and the planner.** It must finish more tasks than the
   1.5B, faster, on apps it hasn't seen.
4. **Risk classifier: done 2026-12-13.**
   - `nexa-guard` (Rust, ~0.5 MB, the same fastText design as
     `nexa-intent`, no word tagger): a short phrase — a request, or the
     label of a button Nexa AI would press — becomes safe, or a kind of
     risk (delete, money, message, security, system).
   - It is built into MicroBrain (`{"cmd": "guard", "text": ...}`), and
     Nexa AI asks the user when the model OR the word list in
     `tools.risky` says risky, so it only ever adds caution; if MicroBrain
     is off, the word list decides alone.
   - On hand-written sets it never trains on: 100 % of risky wordings the
     word list would miss ("get rid of", "move to bin", "place the
     order") caught, 0 ordinary actions flagged.
   - Tests: `tools/nexa-guard/tests/{risky,safe}.tsv`, `cargo test -p
     nexa-guard`, and the model-vs-word-list checks in
     `common/tests/test_ai_screen.py`.
5. **Embeddings** for file search and Nexa AI's "find my file".
6. **Later:** a smaller screen-finding model, if a 1B one is accurate
   enough.

## Costs

- More downloads to manage (Settings > Assistant lists each one).
- Context can get lost when one model hands over to the next; each
  handover passes plain, short text.
- Each model needs its own test set.
- Step 3 is the real work: the data generator and the training.
- The 0.5B planner's speed (roughly 3× faster than the 1.5B) is a guess
  until measured on the HP.
