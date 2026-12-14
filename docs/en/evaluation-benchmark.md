# Multilingual Evaluation Benchmark (`192` Cases: `168` Primary + `24` Held-Out)

> [!IMPORTANT]
> **Actual Model Evaluations: `not_evaluated` (`live_model_evals_executed: false`).** No authorized external LLM CLI runtime or API key is available inside this offline repository/CI environment. All results below measure **deterministic offline retrieval, catalog consistency, generated-code validation, and security checks** (`tools/run_eval_benchmark.py` -> `catalog/eval_benchmark_report.json`), with zero fabricated LLM scores.

## 1. Benchmark Methodology (`F39`)

1. **Catalog Consistency Checks:** Verifies expected operation IDs against `catalog/catalog.json` (`0` invalid expected IDs across `146` primary and `23` held-out operation-targeted cases).
2. **Deterministic Retrieval Tests:** Compares three methods over identical **applicable** denominators (excluding `28` conceptual / unsupported-invention cases where endpoint retrieval is marked `not_applicable`):
   - `exact_id_baseline`: exact `operation.id` match in prompt.
   - `basic_lexical_baseline`: plain token overlap against English catalog metadata (`id`, `title`, `module`, `official_group`, `business_purpose`, `path`) without EN/RU/UZ synonyms or field weighting.
   - `skill_discovery`: `smartup.discovery.search_operations` with EN/RU/UZ multilingual expansion and hierarchical field weighting (`id` / `title` / `module` / `official_group` weighted above incidental parameter bags).
3. **Generated Code Correctness Tests:** Exercises Python client generation + AST syntax checks across applicable `integration_code_generation` prompts (`18/18` passed).
4. **Actual Model Evaluations:** Explicitly **`not_evaluated`** until an authorized runtime permits paired skill-vs-no-skill trials.

Four explicit per-case outcome states are tracked: `passed`, `failed`, `not_applicable`, `not_evaluated`.

- **Primary Dataset (`tests/evaluations/eval_cases.yaml`):** `168` balanced cases (`56` `en`, `56` `ru`, `56` `uz`) across `10` categories; `142` retrieval-applicable cases.
- **Held-Out Dataset (`tests/evaluations/held_out_cases.yaml`):** `24` independently authored EN/RU/UZ cases (`8` each, including `3` multi-meaning ambiguous prompts); `22` retrieval-applicable cases.

## 2. Measured Deterministic Results

Run `uv run python tools/run_eval_benchmark.py` to reproduce `catalog/eval_benchmark_report.json`:

- **Context Footprint Reduction:** Loading `SKILL.md` + compact `operation_index.json` ingests **`158,252` bytes** vs **`3,861,529` bytes** for canonical `catalog.json` (**`95.9%`** reduction).

### Combined (`192` Total Cases, `164` Applicable Retrieval Cases)

| System | Top-1 Accuracy | Top-3 Recall | Top-5 Recall | MRR |
| --- | ---: | ---: | ---: | ---: |
| `exact_id_baseline` | `26.83%` (`44/164`) | `27.44%` (`45/164`) | `27.44%` (`45/164`) | `0.2713` |
| `basic_lexical_baseline` | `32.32%` (`53/164`) | `50.00%` (`82/164`) | `54.27%` (`89/164`) | `0.4189` |
| **`skill_discovery`** | **`56.71%` (`93/164`)** | **`76.22%` (`125/164`)** | **`84.15%` (`138/164`)** | **`0.6718`** |

### Dataset Split & Language Breakdown (`skill_discovery`)

- **Primary Split (`142` applicable):** Top-1 `57.75%` (`82/142`), Top-3 `78.17%` (`111/142`), Top-5 `85.92%` (`122/142`), MRR `0.6861`.
- **Held-Out Split (`22` applicable):** Top-1 `50.00%` (`11/22`), Top-3 `63.64%` (`14/22`), Top-5 `72.73%` (`16/22`), MRR `0.5800` (vs `exact_id` `0.0%`, `basic_lexical` Top-1 `4.55%`, Top-5 `13.64%`, MRR `0.0974`).
- **By Language (Combined Applicable):**
  - `en` (`54`): Top-1 `50.00%`, Top-3 `70.37%`, Top-5 `74.07%`, MRR `0.6025`.
  - `ru` (`56`): Top-1 `60.71%`, Top-3 `80.36%`, Top-5 `85.71%`, MRR `0.7064`.
  - `uz` (`54`): Top-1 `59.26%`, Top-3 `77.78%`, Top-5 `92.59%`, MRR `0.7052`.
- **Ambiguous Query Subset (`3` applicable):** Top-1 `66.67%` (`2/3`), Top-5 `66.67%`, MRR `0.6667`.
- **Strict-Denominator Safety & Codegen Gates:** Unsupported operation rejection **`14/14`**, security compliance **`21/21`**, generated code correctness **`18/18`**.

