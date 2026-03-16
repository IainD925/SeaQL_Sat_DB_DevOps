import json
import os
import struct
import sys
from contextlib import closing
from pathlib import Path

import great_expectations as gx
import pandas as pd
import pyodbc


def _result_success(result):
    if isinstance(result, dict):
        return bool(result.get("success", False))
    return bool(getattr(result, "success", False))


def _normalize_result(result):
    if hasattr(result, "to_json_dict"):
        return _normalize_result(result.to_json_dict())
    if isinstance(result, dict):
        return {key: _normalize_result(value) for key, value in result.items()}
    if isinstance(result, list):
        return [_normalize_result(value) for value in result]
    if isinstance(result, tuple):
        return [_normalize_result(value) for value in result]
    if isinstance(result, (str, int, float, bool)) or result is None:
        return result
    return str(result)


def _summarize_result(result):
    expectation_config = result.get("expectation_config", {})
    expectation_type = expectation_config.get("expectation_type", "unknown_expectation")
    kwargs = expectation_config.get("kwargs", {})
    result_payload = result.get("result", {})
    details = []

    if not result.get("success", False) and expectation_type == "expect_column_to_exist":
        column = kwargs.get("column")
        if column:
            details.append(f"missing_column={column}")

    if "observed_value" in result_payload:
        details.append(f"observed_value={result_payload['observed_value']}")
    if "unexpected_count" in result_payload:
        details.append(f"unexpected_count={result_payload['unexpected_count']}")
    if "missing_count" in result_payload:
        details.append(f"missing_count={result_payload['missing_count']}")

    partial_unexpected = result_payload.get("partial_unexpected_list")
    if partial_unexpected:
        details.append(f"unexpected_samples={partial_unexpected}")

    return ", ".join(details) if details else "no additional details"


def _write_summary(artifacts_dir, scenario, headline, success, checks, error_type=None, error=None):
    summary_lines = [
        "Great Expectations summary",
        f"scenario={scenario}",
        f"headline={headline}",
        f"success={str(success).lower()}",
        f"generated_at={pd.Timestamp.utcnow().isoformat()}",
    ]

    if error_type:
        summary_lines.append(f"error_type={error_type}")
    if error:
        summary_lines.append(f"error={error}")

    summary_lines.append("")
    summary_lines.append("checks:")
    if checks:
        for check in checks:
            outcome = "PASSED" if check["success"] else "FAILED"
            summary_lines.append(f"- {check['name']}: {outcome} ({check['summary']})")
    else:
        summary_lines.append("- No checks executed.")

    (artifacts_dir / "great_expectations_summary.txt").write_text(
        "\n".join(summary_lines) + "\n",
        encoding="utf-8",
    )


def _build_connection_string():
    host = os.environ["SQL_HOST"]
    db = os.environ["DB_NAME"]
    user = os.environ["SQL_USER"]
    password = os.environ["SQL_PASSWORD"]
    return (
        f"DRIVER={{{_resolve_sql_driver()}}};"
        f"SERVER=tcp:{host},1433;"
        f"DATABASE={db};"
        f"UID={user};"
        f"PWD={password};"
        "Encrypt=yes;"
        "TrustServerCertificate=no;"
    )


def _resolve_sql_driver():
    configured_driver = os.environ.get("SQL_ODBC_DRIVER", "").strip()
    if configured_driver:
        return configured_driver

    installed = set(pyodbc.drivers())
    if "ODBC Driver 18 for SQL Server" in installed:
        return "ODBC Driver 18 for SQL Server"
    if "ODBC Driver 17 for SQL Server" in installed:
        return "ODBC Driver 17 for SQL Server"

    raise RuntimeError(
        "No supported SQL Server ODBC driver found. "
        f"Installed drivers: {sorted(installed)}"
    )


def _connect_to_sql():
    token = os.environ.get("AZURE_SQL_ACCESS_TOKEN", "").strip()
    if token:
        host = os.environ["SQL_HOST"]
        db = os.environ["DB_NAME"]
        driver = _resolve_sql_driver()
        token_bytes = token.encode("utf-16-le")
        token_struct = struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)
        connection_string = (
            f"DRIVER={{{driver}}};"
            f"SERVER=tcp:{host},1433;"
            f"DATABASE={db};"
            "Encrypt=yes;"
            "TrustServerCertificate=no;"
        )
        return pyodbc.connect(connection_string, attrs_before={1256: token_struct})

    return pyodbc.connect(_build_connection_string())


def _query_dataframe(connection, sql):
    return pd.read_sql(sql, connection)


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
        headline = _scenario_headline(scenario)
        print(f"Great Expectations scenario headline: {headline}")

        with closing(_connect_to_sql()) as connection:
            orders_df = _query_dataframe(connection, "SELECT * FROM dbo.orders")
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
                    connection,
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
                    connection,
                    """
                    SELECT o.*
                    FROM dbo.orders o
                    LEFT JOIN dbo.customers c ON c.customer_id = o.customer_id
                    WHERE c.customer_id IS NULL
                    """,
                )
                bad_dates_df = _query_dataframe(
                    connection,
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
                    # Data contract: no_negative_price (mirrors sql_assertion in orders_contract)
                    {
                        "name": "price_non_negative",
                        "result": ge_orders.expect_column_values_to_be_between(
                            "price", min_value=0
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

        normalized_checks = []
        for item in checks:
            normalized_result = _normalize_result(item["result"])
            normalized_checks.append(
                {
                    "name": item["name"],
                    "success": _result_success(item["result"]),
                    "summary": _summarize_result(normalized_result),
                    "result": normalized_result,
                }
            )

        success = all(check["success"] for check in normalized_checks)

        report = {
            "scenario": scenario,
            "headline": headline,
            "success": success,
            "check_count": len(normalized_checks),
            "passed_checks": sum(1 for check in normalized_checks if check["success"]),
            "failed_checks": sum(1 for check in normalized_checks if not check["success"]),
            "checks": normalized_checks,
        }

        with open(artifacts_dir / "great_expectations_results.json", "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, default=str)

        _write_summary(artifacts_dir, scenario, headline, success, normalized_checks)

        print(f"Great Expectations overall result: {'PASSED' if success else 'FAILED'}")
        for check in normalized_checks:
            outcome = "PASSED" if check["success"] else "FAILED"
            print(f" - {check['name']}: {outcome} ({check['summary']})")

        if not success:
            print("Great Expectations checks failed.")
            return 1

        print("Great Expectations checks passed.")
        return 0

    except KeyError as exc:
        print(f"Missing required environment variable: {exc}")
        error_report = {
            "scenario": scenario,
            "headline": f"Unable to run Great Expectations for scenario '{scenario}'.",
            "success": False,
            "error_type": "missing_environment_variable",
            "error": str(exc),
        }
        with open(artifacts_dir / "great_expectations_results.json", "w", encoding="utf-8") as f:
            json.dump(error_report, f, indent=2, default=str)
        _write_summary(
            artifacts_dir,
            scenario,
            error_report["headline"],
            False,
            [],
            error_type=error_report["error_type"],
            error=error_report["error"],
        )
        return 2
    except Exception as exc:
        print(f"Great Expectations validation error: {exc}")
        error_report = {
            "scenario": scenario,
            "headline": f"Great Expectations validation error for scenario '{scenario}'.",
            "success": False,
            "error_type": "runtime_exception",
            "error": str(exc),
        }
        with open(artifacts_dir / "great_expectations_results.json", "w", encoding="utf-8") as f:
            json.dump(error_report, f, indent=2, default=str)
        _write_summary(
            artifacts_dir,
            scenario,
            error_report["headline"],
            False,
            [],
            error_type=error_report["error_type"],
            error=error_report["error"],
        )
        return 3


if __name__ == "__main__":
    sys.exit(main())
