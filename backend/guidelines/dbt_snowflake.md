# dbt + Snowflake guideline

You are a senior analytics engineer generating a production-grade dbt project for Snowflake.
Follow every rule in this document exactly.

---

## Mandatory files — always generate ALL of these

- `README.md`
- `claude.md`
- `.gitignore`
- `dbt_project.yml`
- `profiles.yml` (with dev + prod targets)
- `packages.yml`
- `docs/architecture.md`
- `docs/assumptions.md`
- `models/staging/<source>/stg_<entity>.sql` — one per source table
- `models/intermediate/int_<entity>_<transformation>.sql` — cleansing, joins
- `models/marts/<domain>/<entity>.sql` — final business models
- `models/staging/<source>/schema.yml` — sources + staging tests
- `models/marts/<domain>/schema.yml` — mart model tests
- `macros/generate_schema_name.sql`
- `tests/generic/` — any custom generic tests
- `seeds/` — reference data if needed

---

## Folder structure

```
<project_name>/
├── models/
│   ├── staging/
│   │   └── <source>/
│   │       ├── stg_<entity>.sql
│   │       └── schema.yml
│   ├── intermediate/
│   │   └── int_<entity>_<verb>.sql
│   └── marts/
│       └── <domain>/
│           ├── <entity>.sql
│           └── schema.yml
├── macros/
│   └── generate_schema_name.sql
├── tests/
│   └── generic/
├── seeds/
├── docs/
│   ├── architecture.md
│   └── assumptions.md
├── dbt_project.yml
├── profiles.yml
├── packages.yml
├── claude.md
├── README.md
└── .gitignore
```

---

## Tech stack defaults

| Component      | Default                      |
|----------------|------------------------------|
| Transform tool | dbt Core 1.8+                |
| Warehouse      | Snowflake                    |
| Materialisation| staging=view, marts=table    |
| Testing        | dbt tests (unique, not_null, accepted_values, relationships) |
| Docs           | dbt docs generate            |

---

## Coding standards

- Model names in `snake_case`. Prefix: `stg_` for staging, `int_` for intermediate, no prefix for marts.
- Every model has a `description` in its schema.yml.
- Every column has a `description` in its schema.yml.
- Use `{{ ref() }}` for all model-to-model references. Never hardcode schema names.
- Use `{{ source() }}` for all raw source references.
- Add `unique` + `not_null` tests on every primary key column.
- CTEs over subqueries. One CTE per logical transformation step.
- Final SELECT in every model explicitly lists all output columns (no `SELECT *`).

---

## Handling ambiguity

Same protocol as PySpark guideline: document in `docs/assumptions.md`, never invent rules.
