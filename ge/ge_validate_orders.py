import json
import os
import struct
import sys
from urllib.parse import quote_plus
from pathlib import Path

import great_expectations as gx
import pandas as pd
import pyodbc
from sqlalchemy import create_engine
from sqlalchemy.engine import URL


def _result_success(result):
    if isinstance(result, dict):
        return bool(result.get("success", False))
    return bool(getattr(result, "success", False))


def _build_connection_string():
    host = os.environ["SQL_HOST"]
    db = os.environ["DB_NAME"]
    user = os.environ["SQL_USER"]
    password = os.environ["SQL_PASSWORD"]
    return (
        "mssql+pyodbc://"
        f"{user}:{password}@{host}/{db}"
        "?driver=ODBC+Driver+18+for+SQL+Server"
        "&Encrypt=yes"
        "&TrustServerCertificate=no"
    )


def _build_engine():
    token = os.environ.get("AZURE_SQL_ACCESS_TOKEN", "").strip()
    if token:
        host = os.environ["SQL_HOST"]
        db = os.environ["DB_NAME"]
        configured_driver = os.environ.get("SQL_ODBC_DRIVER", "").strip()
        if configured_driver:
            driver = configured_driver
        else:
            installed = set(pyodbc.drivers())
            if "ODBC Driver 18 for SQL Server" in installed:
                driver = "ODBC Driver 18 for SQL Server"
            elif "ODBC Driver 17 for SQL Server" in installed:
                driver = "ODBC Driver 17 for SQL Server"
            else:
                raise RuntimeError(
                    "No supported SQL Server ODBC driver found. "
                    f"Installed drivers: {sorted(installed)}"
                )
        token_bytes = token.encode("utf-16-le")
        token_struct = struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)

        odbc_conn_str = (
            f"DRIVER={{{driver}}};"
            f"SERVER=tcp:{host},1433;"
            f"DATABASE={db};"
            "Encrypt=yes;"
            "TrustServerCertificate=no;"
        )
        url = f"mssql+pyodbc:///?odbc_connect={quote_plus(odbc_conn_str)}"
        return create_engine(url, connect_args={"attrs_before": {1256: token_struct}})

    return create_engine(_build_connection_string())


def _query_dataframe(engine, sql):
    with engine.connect() as conn:
        return pd.read_sql(sql, conn)


def _scenario_headline(scenario):
    headlines = {
        "baseline": "EXPECTED PASS: Baseline contract checks should all pass.",
        "schema": "EXPECTED FAILURE: Schema drift detected (missing required column order_total).",
        "duplicates": "EXPECTED FAILURE: Duplicate logical key detected (order_id must be unique).",
        "reference": "EXPECTED FAILURE: Broken reference detected (orders without matching customers).",
    }
    return headlines[scenario]


def main():
    artifacts_dir = Path("artifacts")
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    scenario = os.environ.get("DEMO_SCENARIO", "baseline").strip().lower()

    valid_scenarios = {"baseline", "schema", "duplicates", "reference"}
    if scenario not in valid_scenarios:
        print(f"Invalid DEMO_SCENARIO '{scenario}'. Expected one of: {sorted(valid_scenarios)}")
        return 2

    try:
        engine = _build_engine()
        headline = _scenario_headline(scenario)
        print(f"Great Expectations scenario headline: {headline}")

        orders_df = _query_dataframe(engine, "SELECT * FROM dbo.orders")
        ge_orders = gx.from_pandas(orders_df)
        checks = []

        if scenario == "schema":
            checks.append(
                {
                    "name": "order_total_column_exists",
                    "result": ge_orders.expect_column_to_exist("order_total"),
                }
            )
        elif scenario == "duplicates":
            checks.append(
                {
                    "name": "order_id_unique",
                    "result": ge_orders.expect_column_values_to_be_unique("order_id"),
                }
            )
        elif scenario == "reference":
            orphans_df = _query_dataframe(
                engine,
                """
                SELECT o.*
                FROM dbo.orders o
                LEFT JOIN dbo.customers c ON c.customer_id = o.customer_id
                WHERE c.customer_id IS NULL
                """,
            )
            ge_orphans = gx.from_pandas(orphans_df)
            checks.append(
                {
                    "name": "no_orphan_customers",
                    "result": ge_orphans.expect_table_row_count_to_equal(0),
                }
            )
        else:
            orphans_df = _query_dataframe(
                engine,
                """
                SELECT o.*
                FROM dbo.orders o
                LEFT JOIN dbo.customers c ON c.customer_id = o.customer_id
                WHERE c.customer_id IS NULL
                """,
            )
            bad_dates_df = _query_dataframe(
                engine,
                """
                SELECT *
                FROM dbo.orders
                WHERE ship_date < order_date
                """,
            )
            ge_orphans = gx.from_pandas(orphans_df)
            ge_bad_dates = gx.from_pandas(bad_dates_df)

            checks = [
                {
                    "name": "order_total_column_exists",
                    "result": ge_orders.expect_column_to_exist("order_total"),
                },
                {
                    "name": "order_id_not_null",
                    "result": ge_orders.expect_column_values_to_not_be_null("order_id"),
                },
                {
                    "name": "order_id_unique",
                    "result": ge_orders.expect_column_values_to_be_unique("order_id"),
                },
                {
                    "name": "order_total_non_negative",
                    "result": ge_orders.expect_column_values_to_be_between(
                        "order_total", min_value=0
                    ),
                },
                {
                    "name": "ship_date_not_before_order_date",
                    "result": ge_bad_dates.expect_table_row_count_to_equal(0),
                },
                {
                    "name": "no_orphan_customers",
                    "result": ge_orphans.expect_table_row_count_to_equal(0),
                },
            ]

        success = all(_result_success(item["result"]) for item in checks)

        report = {
            "scenario": scenario,
            "headline": headline,
            "success": success,
            "checks": [
                {
                    "name": item["name"],
                    "success": _result_success(item["result"]),
                    "result": item["result"],
                }
                for item in checks
            ],
        }

        with open(artifacts_dir / "great_expectations_results.json", "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, default=str)

        if not success:
            print("Great Expectations checks failed.")
            return 1

        print("Great Expectations checks passed.")
        return 0

    except KeyError as exc:
        print(f"Missing required environment variable: {exc}")
        error_report = {
            "scenario": scenario,
            "success": False,
            "error_type": "missing_environment_variable",
            "error": str(exc),
        }
        with open(artifacts_dir / "great_expectations_results.json", "w", encoding="utf-8") as f:
            json.dump(error_report, f, indent=2, default=str)
        return 2
    except Exception as exc:
        print(f"Great Expectations validation error: {exc}")
        error_report = {
            "scenario": scenario,
            "success": False,
            "error_type": "runtime_exception",
            "error": str(exc),
        }
        with open(artifacts_dir / "great_expectations_results.json", "w", encoding="utf-8") as f:
            json.dump(error_report, f, indent=2, default=str)
        return 3


if __name__ == "__main__":
    sys.exit(main())
