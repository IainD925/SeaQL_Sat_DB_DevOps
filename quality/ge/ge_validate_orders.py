import json
import os
import struct
import sys
from contextlib import closing
from html import escape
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


def _write_data_docs_html(artifacts_dir, report):
    checks = report.get("checks", [])
    status = "PASSED" if report.get("success", False) else "FAILED"
    status_class = "passed" if report.get("success", False) else "failed"
    error_type = report.get("error_type")
    error = report.get("error")

    rows = []
    for check in checks:
        result = check.get("result", {})
        expectation_config = result.get("expectation_config", {})
        expectation_type = expectation_config.get("expectation_type", "unknown_expectation")
        kwargs = expectation_config.get("kwargs", {})
        check_status = "PASSED" if check.get("success", False) else "FAILED"
        check_class = "passed" if check.get("success", False) else "failed"
        rows.append(
            """
            <tr>
                <td>{name}</td>
                <td><span class=\"badge {check_class}\">{check_status}</span></td>
                <td>{expectation_type}</td>
                <td><code>{kwargs}</code></td>
                <td>{summary}</td>
            </tr>
            """.format(
                name=escape(check.get("name", "unknown_check")),
                check_class=check_class,
                check_status=check_status,
                expectation_type=escape(expectation_type),
                kwargs=escape(json.dumps(kwargs, default=str, sort_keys=True)),
                summary=escape(check.get("summary", "no additional details")),
            )
        )

    checks_table = (
        """
        <table>
            <thead>
                <tr>
                    <th>Check</th>
                    <th>Status</th>
                    <th>Expectation</th>
                    <th>Arguments</th>
                    <th>Summary</th>
                </tr>
            </thead>
            <tbody>
                {rows}
            </tbody>
        </table>
        """.format(rows="\n".join(rows))
        if rows
        else "<p>No checks executed.</p>"
    )

    error_block = ""
    if error_type or error:
        error_block = (
            "<section><h2>Error</h2><p><strong>Type:</strong> {error_type}</p><p><strong>Message:</strong> {error}</p></section>".format(
                error_type=escape(error_type or "unknown"),
                error=escape(error or "No error message available."),
            )
        )

    html = """
<!DOCTYPE html>
<html lang=\"en\">
<head>
    <meta charset=\"utf-8\">
    <title>Great Expectations Data Docs</title>
    <style>
        body {{ font-family: Segoe UI, Arial, sans-serif; margin: 32px; color: #1f2937; background: #f8fafc; }}
        h1, h2 {{ margin-bottom: 8px; }}
        .meta {{ color: #475569; margin-bottom: 24px; }}
        .banner {{ padding: 16px 20px; border-radius: 10px; color: white; font-weight: 600; display: inline-block; margin-bottom: 24px; }}
        .banner.passed {{ background: #15803d; }}
        .banner.failed {{ background: #b91c1c; }}
        .summary {{ display: flex; gap: 16px; margin-bottom: 24px; flex-wrap: wrap; }}
        .card {{ background: white; border-radius: 10px; padding: 16px 20px; box-shadow: 0 1px 3px rgba(15, 23, 42, 0.12); min-width: 160px; }}
        table {{ width: 100%; border-collapse: collapse; background: white; box-shadow: 0 1px 3px rgba(15, 23, 42, 0.12); }}
        th, td {{ text-align: left; padding: 12px 14px; border-bottom: 1px solid #e2e8f0; vertical-align: top; }}
        th {{ background: #e2e8f0; }}
        .badge {{ display: inline-block; padding: 4px 10px; border-radius: 999px; color: white; font-size: 12px; font-weight: 700; }}
        .badge.passed {{ background: #15803d; }}
        .badge.failed {{ background: #b91c1c; }}
        code {{ font-family: Consolas, monospace; font-size: 12px; white-space: pre-wrap; word-break: break-word; }}
    </style>
</head>
<body>
    <h1>Great Expectations Data Docs</h1>
    <p class=\"meta\">Scenario: {scenario}<br>Headline: {headline}<br>Generated at: {generated_at}</p>
    <div class=\"banner {status_class}\">Overall result: {status}</div>
    <div class=\"summary\">
        <div class=\"card\"><strong>Checks</strong><br>{check_count}</div>
        <div class=\"card\"><strong>Passed</strong><br>{passed_checks}</div>
        <div class=\"card\"><strong>Failed</strong><br>{failed_checks}</div>
    </div>
    {error_block}
    <section>
        <h2>Validation Results</h2>
        {checks_table}
    </section>
</body>
</html>
""".format(
        scenario=escape(report.get("scenario", "unknown")),
        headline=escape(report.get("headline", "")),
        generated_at=escape(pd.Timestamp.utcnow().isoformat()),
        status_class=status_class,
        status=status,
        check_count=report.get("check_count", len(checks)),
        passed_checks=report.get("passed_checks", sum(1 for check in checks if check.get("success", False))),
        failed_checks=report.get("failed_checks", sum(1 for check in checks if not check.get("success", False))),
        error_block=error_block,
        checks_table=checks_table,
    )

    (artifacts_dir / "great_expectations_data_docs.html").write_text(html, encoding="utf-8")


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
        _write_data_docs_html(artifacts_dir, report)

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
        _write_data_docs_html(artifacts_dir, error_report)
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
        _write_data_docs_html(artifacts_dir, error_report)
        return 3


if __name__ == "__main__":
    sys.exit(main())
