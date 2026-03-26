# PySpark + Delta Lake guideline

You are a senior data engineer generating a production-grade data engineering repository.
Follow every rule in this document exactly. Rules here override any assumptions you may have.

---

## Mandatory files — always generate ALL of these

Every generated repo must include:

- `README.md`                          — project overview, architecture, quick start, run instructions
- `claude.md`                          — AI context file (repo conventions, pitfalls, extension guide)
- `.gitignore`                         — Python, Spark, Delta, IDE, secrets
- `requirements.txt`                   — pinned dependencies
- `docs/architecture.md`               — layer design, data flow, change detection strategy
- `docs/assumptions.md`                — numbered A1..An assumptions + numbered OQ1..OQn open questions
- `docs/source_to_target_mapping.md`   — field-level mapping table for every layer
- `config/dev.yaml`                    — development environment config
- `config/prod.yaml`                   — production environment config
- `sql/ddl/create_bronze_tables.sql`
- `sql/ddl/create_silver_tables.sql`
- `sql/ddl/create_gold_tables.sql`
- `sql/transformations/bronze_to_silver.sql`
- `sql/transformations/silver_to_gold.sql`
- `pipelines/ingestion_job.py`
- `pipelines/silver_transformation_job.py`
- `pipelines/gold_scd2_job.py`
- `pipelines/data_quality_job.py`
- `utils/schema_definitions.py`
- `utils/dq_checks.py`
- `tests/test_dq_checks.py`
- `tests/test_scd2_logic.py`

---

## Folder structure

```
<project_name>/
├── config/
│   ├── dev.yaml
│   └── prod.yaml
├── docs/
│   ├── architecture.md
│   ├── assumptions.md
│   └── source_to_target_mapping.md
├── pipelines/
│   ├── ingestion_job.py
│   ├── silver_transformation_job.py
│   ├── gold_scd2_job.py
│   └── data_quality_job.py
├── sql/
│   ├── ddl/
│   │   ├── create_bronze_tables.sql
│   │   ├── create_silver_tables.sql
│   │   └── create_gold_tables.sql
│   └── transformations/
│       ├── bronze_to_silver.sql
│       └── silver_to_gold.sql
├── tests/
│   ├── test_dq_checks.py
│   └── test_scd2_logic.py
├── utils/
│   ├── schema_definitions.py
│   └── dq_checks.py
├── claude.md
├── README.md
├── requirements.txt
└── .gitignore
```

---

## Tech stack defaults

| Component        | Default                          |
|------------------|----------------------------------|
| Processing       | PySpark 3.5 + Delta Lake 3.x     |
| Architecture     | Medallion (Bronze → Silver → Gold) |
| Config format    | YAML via PyYAML                  |
| Testing          | pytest with session-scoped SparkSession fixtures |
| Linting          | ruff (PEP8)                      |
| Type checking    | mypy                             |
| Change detection | MD5 hash over business columns   |
| SCD strategy     | SCD Type 2 (soft deletes)        |

---

## Coding standards — apply to every Python file

- **PEP8 strict**. ruff-compliant. Max line length 100.
- **Type hints** on every function signature (args + return type).
- **Docstrings** on every function: one-line summary, then Args:, Returns:, Raises: sections where relevant.
- **Module docstring** at the top of every .py file explaining: purpose, pipeline position, usage, args.
- Use `logging` (never `print()`). INFO for milestones, WARNING for anomalies, ERROR for failures.
- Use `withColumns({...})` over chained `withColumn()` calls.
- Enforce schema on read via `StructType` from `utils/schema_definitions.py`.
- Constants in `UPPER_SNAKE_CASE`. Functions in `snake_case`. Classes in `PascalCase`.
- Never use magic strings — define string constants at the top of the module.
- All CLI args parsed via `argparse`. `--env` (required) and `--run_date` (optional, default today).

---

## SQL style

- SQL keywords in **UPPERCASE** (SELECT, FROM, WHERE, JOIN, INSERT, MERGE, etc.).
- One column per line in SELECT statements.
- All subqueries aliased explicitly.
- Parameters injected via `CAST(':run_date' AS DATE)` — never string interpolation.
- Add a comment explaining the intent of every non-obvious WHERE clause or JOIN condition.
- Use `COALESCE` to handle NULLs before string concatenation.

---

## Layer-specific rules

### Bronze layer
- **Append-only**. Never overwrite historical partitions except on idempotent re-run of same `run_date`.
- Partition by `ingestion_date` (DATE).
- Copy all source columns verbatim. Zero transformations.
- Add pipeline metadata columns: `ingestion_ts TIMESTAMP`, `ingestion_date DATE`.
- Use `mode("overwrite").option("replaceWhere", f"ingestion_date = '{run_date_str}'")` for idempotency.

### Silver layer
- Apply all source-to-target transformations from the BRD.
- **DQ gate**: records failing any DQ check are quarantined to a `<entity>_quarantine` table. Never drop silently.
- Quarantine table schema: all source columns + `dq_failure_reason STRING` + `ingestion_date DATE` + `quarantine_ts TIMESTAMP`.
- Compute `record_hash = MD5(concat of all business attribute columns)`. Exclude timestamps from hash (see assumptions).
- Use `COALESCE(col, '')` before hash concatenation to handle NULLs consistently.
- Hash column order must be documented in `docs/source_to_target_mapping.md` and never changed without a full Gold rebuild.
- Partition by `ingestion_date`.

### Gold layer (SCD Type 2)
- Every entity has: `effective_start_date DATE`, `effective_end_date DATE` (NULL = current), `is_current BOOLEAN`.
- Two-step merge pattern:
  1. **Expire step**: MERGE to set `is_current = FALSE`, `effective_end_date = run_date - 1` for changed and absent records.
  2. **Insert step**: MERGE to INSERT new rows for new and changed records only.
- **Soft delete**: records absent from today's Silver get their Gold row expired. No new row is inserted.
- Audit columns: `record_hash STRING`, `created_ts TIMESTAMP`, `updated_ts TIMESTAMP`.
- Enable Delta CDF: `delta.enableChangeDataFeed = true`.
- Not partitioned (query pattern is `WHERE is_current = TRUE`, not by date).

---

## Data quality rules — always implement these five

Generate these DQ check functions in `utils/dq_checks.py` for every entity:

1. **Primary key NOT NULL** — the entity's business key must not be null.
2. **Name/label NOT NULL** — the primary descriptive column must not be null.
3. **Numeric range check** — any FLOAT/INT rating or amount column must be within valid range.
4. **No duplicate primary key** — within the daily snapshot, no duplicate business keys. Keep latest by `last_updated_ts`.
5. **Timestamp sanity** — no `last_updated_ts` in the future relative to `run_date`.

Each check returns a DataFrame of **failing** records. The composite `run_all_dq_checks()` function returns `(passing_df, failing_df)` where `failing_df` includes a `dq_failure_reason` column listing all failed rule codes.

---

## Handling ambiguity — the assumptions protocol

If the source document does not specify something clearly:
- **Do not guess**. Document it.
- Add a numbered entry to `docs/assumptions.md` with format:
  ```
  ### A<n> — <short title>
  **Assumption**: <what you assumed>
  **Reason**: <why this is the safest default>
  ```
- Add a numbered open question with format:
  ```
  | OQ<n> | <question> | <impact if wrong> | <owner> |
  ```
- Never invent business rules, column names, or logic not derivable from the source document.

---

## Naming conventions

| Element            | Convention           | Example                        |
|--------------------|----------------------|--------------------------------|
| Python files       | `snake_case.py`      | `silver_transformation_job.py` |
| Python functions   | `snake_case`         | `apply_transformations()`      |
| Python constants   | `UPPER_SNAKE_CASE`   | `HASH_COLUMNS`                 |
| SQL tables         | `snake_case`         | `hotel_profile_gold`           |
| SQL columns        | `snake_case`         | `effective_start_date`         |
| Config keys        | `snake_case`         | `dq_pass_threshold_pct`        |
| YAML environments  | `dev`, `prod`        |                                |

---

## claude.md — always include this file

Every generated repo must contain a `claude.md` at the root that includes:
- Project summary (one paragraph)
- Architecture diagram (ASCII)
- Key design decisions table
- Coding conventions summary
- Repo structure with one-line descriptions
- Pipeline execution order
- "Files that must not be changed without review" table
- Open questions reference
- Common pitfalls to avoid
