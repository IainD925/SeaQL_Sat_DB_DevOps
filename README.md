# Database DevOps Safety Harness

This repository contains a practical demo used in the presentation:

**Database DevOps Safety Harness: Automating Data Quality Gates with Great Expectations and Soda**

Goal: demonstrate data quality checks as first-class deployment tests for Azure SQL Database deployments in Azure DevOps.

## Why this demo exists

Database releases can pass migration steps and still fail in production because of data quality issues. This harness demonstrates how to catch those problems during CI/CD by combining:

- Schema/data setup scripts
- Intentional failure scenarios
- Azure DevOps pipeline gates
- Data contract checks (Great Expectations and Soda)

## What is in this repo

- `sql/00_reset_demo.sql`: Rebuilds a known baseline schema (`customers`, `orders`).
- `sql/01_seed_data.sql`: Inserts valid baseline reference and transactional data.
- `sql/break_schema.sql`: Introduces schema drift by renaming `orders.order_total`.
- `sql/break_duplicates.sql`: Introduces a duplicate logical key (`order_id`).
- `sql/break_reference.sql`: Introduces referential and business-rule failures.
- `azure-pipelines.yml`: Multi-stage Azure DevOps pipeline using direct Azure Key Vault secret retrieval (`AzureKeyVault@2`) and Azure SQL AAD access tokens for reset/seed, defect injection, and DQ contract gates.
- `requirements.txt`: Python dependencies for Soda and Great Expectations.
- `quality/soda/configuration.yml`: Soda SQL Server datasource configuration using an Azure SQL access token.
- `quality/soda/checks/baseline.yml`: Full Soda contract suite for the green-path baseline run.
- `quality/soda/checks/schema.yml`: Soda schema drift check suite.
- `quality/soda/checks/duplicates.yml`: Soda duplicate key check suite.
- `quality/soda/checks/reference.yml`: Soda referential integrity check suite.
- `quality/soda/checks/orders_contract.yml`: Soda implementation of the `orders_contract` data contract (slide example).
- `quality/ge/ge_validate_orders.py`: Great Expectations gate with scenario-specific checks and JSON report output.
- `docs/log_review.txt`: Log capture template for recording pipeline run evidence.
- `docs/improvements/presentation-review.md`: Working notes and slide review actions.

## Demo scenarios

The pipeline supports four scenarios via `demoScenario`:

- `baseline`: No intentional breakage (expected green run).
- `schema`: Schema drift scenario (isolated schema check failure).
- `duplicates`: Duplicate key scenario (isolated uniqueness failure).
- `reference`: Orphan reference plus date/total defect row (isolated referential failure in gate output).

This lets you do a side-by-side "good deployment" versus "blocked deployment" walkthrough.

## Pipeline flow

The pipeline is organized into three stages:

1. `ResetAndSeed`
2. `IntroduceIssue` (skipped for baseline)
3. `DQ_Gates`

In `DQ_Gates`, both tools run and publish evidence artifacts. The build is failed at the end if either contract gate reports a non-zero exit code.

For presentation clarity, the gate logic is scenario-aware so each non-baseline run fails primarily on one targeted rule.

## Prerequisites

Before running the demo pipeline you need:

- An **Azure SQL Database** reachable from Azure DevOps hosted agents.
- An **Azure DevOps service connection** (`sc-azure-data-contracts-demo` by default).
- An **Azure Key Vault** (`kv-db-devops-harness-uks` by default) containing `SQL-HOST` and `DB-NAME` secrets.
- The service principal behind the service connection created as a **contained database user** with appropriate permissions.

The pipeline uses Entra ID token authentication — no SQL passwords are stored. It acquires a short-lived Azure SQL access token at runtime via Azure CLI and uses that token for SQL script execution, Soda scans, and Great Expectations checks.

> **Full setup walkthrough:** See [SETUP.md](SETUP.md) for step-by-step instructions covering Azure SQL, Entra ID, Key Vault, service connection, and database user configuration.

## Validation assets and evidence

The `DQ_Gates` stage installs dependencies from `requirements.txt`, runs both validation toolchains, and publishes `artifacts` as `dq-evidence`.

Expected evidence includes:

- `artifacts/soda_scan.log`
- `artifacts/soda_summary.txt`
- `artifacts/great_expectations_results.json`
- `artifacts/great_expectations_summary.txt`
- `artifacts/soda_exit_code.txt`
- `artifacts/gx_exit_code.txt`
- `artifacts/pipeline_diagnostics.txt`

## Running the demo

1. Release with `demoScenario=baseline` to show a passing deployment and gate run.
2. Release with `demoScenario=schema` to show schema drift detection.
3. Release with `demoScenario=duplicates` to show uniqueness failure.
4. Release with `demoScenario=reference` to show referential and business-rule failure.
5. Open published artifact `dq-evidence` and pipeline logs to compare Soda vs Great Expectations outputs.

## How this maps to Data Contracts and DevOps

This demo illustrates:

- Contract tests for data shape and business rules.
- Schema version/drift checks alongside deployment scripts.
- Build-breaking quality gates for promotion control.
- Shareable evidence via pipeline artifacts and logs.

## Audience outcomes

- DBAs: Add low-friction quality safety nets around current deployment workflows.
- Data engineers: Shift data quality left into release automation.
- DevOps engineers: Extend standard build-test-release patterns to include data contracts.