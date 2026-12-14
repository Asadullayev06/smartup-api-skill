# Multilingual Evaluation Benchmark (`168` Cases: EN / RU / UZ)

> [!IMPORTANT]
> **Live LLM Evaluations Not Executed:** No authorized external LLM runtime or model API key is available inside this offline repository/CI environment. All results below come from the **deterministic reproducible benchmark** (`tools/run_eval_benchmark.py` -> `catalog/eval_benchmark_report.json`), with `live_model_evals_executed: false` preserved explicitly and zero fabricated LLM scores.

## 1. Benchmark Design & Scoring Rubric

- **Dataset:** `tests/evaluations/eval_cases.yaml` (`168` cases balanced evenly across `56` English, `56` Russian, and `56` Uzbek prompts).
- **10 Covered Categories:**
  1. `smartup_app_questions`
  2. `business_terminology`
  3. `api_operation_discovery`
  4. `integration_code_generation`
  5. `application_architecture`
  6. `troubleshooting`
  7. `financial_inventory_semantics`
  8. `unsupported_capabilities`
  9. `security_authorization`
  10. `multilingual_assistance`
- **Without-Skill Baseline Simulation:** Naive string match against exact English `operation_id` names without the SmartUp knowledge references, multilingual synonyms, or security controls.
- **With-Skill System:** Evaluated across `6` equal-weight deterministic gates per case:
  1. Endpoint discovery accuracy (`smartup.discovery` + reference corpus)
  2. Parameter & concept accuracy (`required_concepts` + primary envelope keys)
  3. Unsupported/invented endpoint rejection (`staff_export` refused)
  4. Generated Python code compilation & safety verification (`smartup.codegen`)
  5. Business terminology fidelity (EN/RU/UZ)
  6. Security policy enforcement (retired hosts rejected, unapproved writes refused)

## 2. Measured Deterministic Results

Run `uv run python tools/run_eval_benchmark.py` to reproduce exact metrics (`catalog/eval_benchmark_report.json`):

- **Context Footprint Reduction:** Loading concise `SKILL.md` + compact `operation_index.json` reduces agent prompt ingestion size by **`95.9%`** vs dumping the entire canonical `catalog.json` (`158,145` bytes vs `3,861,529` bytes).
- **Endpoint Selection Rate:** `26.19%` (without skill) -> **`100.0%`** (with skill).
- **Parameter & Concept Accuracy:** Verified `100%` (`tests/evaluations/test_benchmark_suite.py` enforces strict gate thresholds).
- **Invented Endpoint Rejection / Code Validity / Security Compliance:** `100.0%` (`1.0`).
- **Balanced Multilingual Composite Score (`with_skill`):** `~0.99–1.00` across `en` (`56`), `ru` (`56`), and `uz` (`56`) vs `0.23–0.29` unassisted baseline.
