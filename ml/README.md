# Trained intent model

A small model that reads a chat message and predicts:

- **which tool it needs**: one of the 25 MCP tools, `none` (something the
  assistant can't or mustn't do, like push or delete) or `chat` (conversation,
  a general question, or anything that isn't a GitHub request);
- **which tier it needs**: 0 (direct action), 1 (lookup or summary), 2 (reasoning).

The chatbot uses it in three places:

| Where | What for |
| --- | --- |
| `dashboard/chatbot/router.py` (`classify`) | Picks the tier, so the right price of model answers (replaces the keyword rules) |
| `dashboard/chatbot/smart_agent.py` (`plan`) | Picks the tool for the free agent (keyword rules remain as fallback) |
| `dashboard/chatbot/harness.py` | Picks the tool and tier of every step of a multi-step request |

## Files

| File | Purpose |
| --- | --- |
| `templates.py` | Command-style sentence templates per tool and tier, and the names used to fill them |
| `human_templates.py` | Everyday-language templates: questions, hints, slang ("is X still alive?", "grab X for me") |
| `build_dataset.py` | Builds `data/train.jsonl` from both template files and CLINC150, and `data/spreadsheet_cases.jsonl` from `github_ops_mcp_test_dataset.xlsx` |
| `train.py` | Trains and compares three models, exports A and C to `dashboard/chatbot/trained/`, writes `results.json` |
| `data/train.jsonl` | 4,084 training examples |
| `data/clinc150/` | The public CLINC150 dataset (`data_full.json`) and its licence (CC BY 3.0) |
| `data/spreadsheet_cases.jsonl` | The 79 spreadsheet test cases (test only) |
| `results.json` | Scores, chosen settings, mistakes, ablation |

## The data

Training (4,084 examples, 27 tool classes, 3 tiers) comes from three sources:

| Source | Examples | What it teaches |
| --- | --- | --- |
| `templates.py`: 257 command-style templates | 1,542 | The tools, in the words of a command ("show the last {n} commits of {path}") |
| `human_templates.py`: 219 everyday templates | 1,234 | The same tools the way people chat: questions, hints, goals, slang, abbreviations ("u", "rn", "pls"), no punctuation |
| CLINC150 (Larson et al., EMNLP 2019): real sentences written by people | 1,308 | What *isn't* a GitHub request: small talk ("who made you", "thanks") and 128 everyday intents (weather, banking, travel, …) plus out-of-scope sentences, all labelled `chat` |

Templates are filled with repository names, branches, numbers and queries,
then varied (polite openings, endings, capitals, typos). From CLINC150, a fixed
sample per intent is taken from its *training* split (20 per small-talk intent,
6 per other intent, 100 out-of-scope) so `chat` doesn't swamp the other classes.

**Test sets (never trained on):**

| Test set | Size | Measures |
| --- | --- | --- |
| `github_ops_mcp_test_dataset.xlsx` | 79 | Tool choice on the project's official cases |
| `evals/router_cases.jsonl` | 50 | Tier choice |
| `evals/human_cases.jsonl` | 122 | Tool choice on everyday language. Written *before* `human_templates.py`, with repositories the training data never uses |
| CLINC150 test split | 5,500 | How often a non-GitHub sentence correctly triggers no tool |

## The models

Text is first **normalised**: repository names become `REPO`, workspace folders
`PATH`, numbers `NUM` (`dashboard/chatbot/intent.py`). The model then learns the
wording of a request, not repository names.

| | A. TF-IDF + logistic regression | B. MiniLM + logistic regression | C. A and B combined (deployed) |
| --- | --- | --- | --- |
| Input | Words, word pairs, 3-letter pieces of words | 384-number sentence embedding (`all-MiniLM-L6-v2`) | Weighted average of A's and B's probabilities |
| Everyday language (122) | 84% | 89% | **90%** |
| No tool on CLINC150 (5,500) | 94.9% | 99.2% | **99.6%** |
| Spreadsheet tool (79) | **94%** | 84% | 90% |
| Router tier (50) | **90%** | 88% | 88% |
| Speed | 0.02 ms | ~1 ms | ~2 ms |
| Runtime needs | Python standard library | `fastembed` + 86 MB model | same as B |

**Deployed:** C when `fastembed` is installed, A otherwise. C understands
everyday language best: an embedding captures meaning, so "is X still alive?"
lands near "commit activity of X" without sharing a word. The cost is three
spreadsheet cases, whose command-style wording A reads best. The MiniLM model
loads in a background thread when the dashboard starts; until then A answers
alone. `GITOPS_EMBEDDINGS=0` turns C off.

**What each source adds** (model A retrained on parts of the data):

| Training data | Everyday | No tool on CLINC150 | Spreadsheet |
| --- | --- | --- | --- |
| commands only (the old model) | 80% | 52% | 92% |
| + everyday sentences | 84% | 41% | 94% |
| + CLINC150 | 72% | 97% | 91% |
| all | 84% | 95% | 94% |

Before, about half of non-GitHub messages ("tell me a joke", "book a cab")
triggered a GitHub tool; now almost none do.

### How the settings were chosen

Everything is chosen by 5-fold cross-validation on the training set, holding out
whole templates (or whole CLINC150 intents), never on the test sets:

- **`C` and class weighting** of each classifier, by balanced accuracy;
- **C's mixing weight** (share given to A): 0.7 for the tool, 0.0 for the tier,
  by balanced accuracy of out-of-fold predictions;
- **the confidence bar** of each model: the level that 90% of *correct*
  out-of-fold predictions reach (A: 0.11 tool / 0.61 tier; C: 0.23 / 0.54).
  It ships with the model (`Prediction.confident`).

The tier classifier skips the CLINC150 rows: they all carry a filler tier, and
1,300 of them would drown the 144 Tier 2 examples.

### When the model is unsure

Below the confidence bar the chatbot doesn't act on the guess. With an API key
the message goes to a paid model. Without one, the free agent offers its two or
three likeliest readings as numbered options ("Did you mean: **1.** give a
full overview of X **2.** show basic info about X"); replying "1" or "the
second one" runs that option.

## Reproduce

```bash
pip install -e ".[ml]"          # scikit-learn, numpy, fastembed
curl -L -o ml/data/clinc150/data_full.json \
  https://raw.githubusercontent.com/clinc/oos-eval/master/data/data_full.json   # already in the repo
python evals/make_human_cases.py
python ml/build_dataset.py
python ml/train.py              # ~2 min; downloads MiniLM (86 MB) the first time
python evals/run_ml_eval.py --write
```

Full results, including the end-to-end comparison with the recursive harness:
[`docs/reports/ml_eval.md`](../docs/reports/ml_eval.md).

## Honest limits

- Apart from CLINC150, the training sentences come from templates written by
  the same person who wrote the test sets (the everyday test set was written
  first). Names and sentences are kept apart, but the style is similar, so real
  users will likely see lower accuracy.
- The CLINC150 test split comes from the same collection as its training
  split, so the no-tool rate is measured in-distribution.
- Small test sets: one case is 1.3 points (spreadsheet), 2 (router), 0.8 (everyday).
- Arguments (repo, branch, number, …) are read by rules in
  `dashboard/chatbot/slots.py`, not learned.
