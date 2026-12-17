# Multilingual Evaluation Benchmark (`192` Cases: `168` Primary + `24` Held-Out)

> [!IMPORTANT]
> **Actual Model Evaluations: `not_evaluated` (Explicitly Deferred Until Post-`v1.0.0`, `live_model_evals_executed: false`).** No authorized external LLM CLI runtime or API key is available inside this offline repository/CI environment, and live agent/LLM evaluations are deferred by roadmap decision until post-`v1.0.0`. All results below measure **deterministic offline retrieval, catalog consistency, generated-code validation, and security checks** (`tools/run_eval_benchmark.py` -> `catalog/eval_benchmark_report.json`), with zero fabricated LLM scores.

## 1. Benchmark Methodology (`F39`, `F52`)

1. **Catalog Consistency Checks:** Verifies expected operation IDs against `catalog/catalog.json` (`0` invalid expected IDs across `146` primary and `23` held-out operation-targeted cases).
2. **Deterministic Retrieval Tests:** Compares three methods over identical **applicable** denominators (excluding `28` conceptual / unsupported-invention cases where endpoint retrieval is marked `not_applicable`):
   - `exact_id_baseline`: exact `operation.id` match in prompt.
   - `basic_lexical_baseline`: plain token overlap against English catalog metadata (`id`, `title`, `module`, `official_group`, `business_purpose`, `path`) without EN/RU/UZ synonyms or field weighting.
   - `skill_discovery`: `smartup.discovery.search_operations` with EN/RU/UZ multilingual expansion and hierarchical field weighting (`id` / `title` / `module` / `official_group` weighted above incidental parameter bags).
3. **Behavioral Interface Checks (Not Live Agent / API Evals):**
   - `interface_unsupported_refusal_tests`: verifies real rejection through `search_operations(include_unsupported=False)` and `generate_code(...)` raising `ValueError`/`KeyError`.
   - `generated_code_syntax_and_guard_checks`: compiles generated Python snippets (`compile()` + `exec()`) and verifies `MockTransport` / `WRITE_EXECUTION_ENABLED = False` boundary enforcement (does **not** establish live SmartUp API functional correctness).
   - `interface_security_guard_tests`: tests `validate_api_url` rejection of retired hosts and write-execution disablement on approval-required ops.
   - `catalog_security_flag_checks`: static configuration audit (`enabled=False`, `approval_required=True`); explicitly separated from agent behavioral security.
4. **Actual Model Evaluations:** Explicitly **`not_evaluated`** (deferred post-`v1.0.0`) until an authorized runtime permits paired skill-vs-no-skill trials.

Four explicit per-case outcome states are tracked: `passed`, `failed`, `not_applicable`, `not_evaluated`.

- **Primary Dataset (`tests/evaluations/eval_cases.yaml`):** `168` balanced cases (`56` `en`, `56` `ru`, `56` `uz`) across `10` categories; `142` retrieval-applicable cases.
- **Held-Out Dataset (`tests/evaluations/held_out_cases.yaml`):** `24` independently authored EN/RU/UZ cases (`8` each, including `3` multi-meaning ambiguous prompts); `22` retrieval-applicable cases.

## 2. Measured Deterministic Results

Run `uv run python tools/run_eval_benchmark.py` to reproduce `catalog/eval_benchmark_report.json`:

- **Static Asset Size Comparison (Bytes, Not LLM Tokens):** `SKILL.md` + compact `operation_index.json` totals **`158,252` bytes** on disk vs **`3,861,529` bytes** for canonical `catalog.json` (**`95.9%`** static byte reduction; not actual LLM tokenizer counts).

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
- **Separated Interface & Config Checks (Strict Applicable Denominators):** Interface unsupported refusal **`14/14`**, interface security guards **`21/21`**, static catalog security flags **`16/16`**, generated Python syntax + boundary guard checks **`18/18`**. Actual live LLM agent security compliance remains **`not_evaluated`**.


