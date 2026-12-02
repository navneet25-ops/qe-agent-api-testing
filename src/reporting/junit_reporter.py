"""JUnit XML report writer for QE Agent CI reporting."""

from __future__ import annotations

import xml.sax.saxutils as saxutils
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class JUnitReporter:
    """Writes QE Agent execution results to a JUnit XML report file.

    Produces a standard JUnit XML format consumable by CI systems
    (Jenkins, GitLab CI, GitHub Actions, etc.).
    """

    def write(
        self,
        report: dict[str, Any],
        output_path: str | Path,
    ) -> Path:
        """Write a test execution report to a JUnit XML file.

        Parameters
        ----------
        report : dict
            The execution report dictionary (as produced by the CLI ``run``
            command).
        output_path : str | Path
            Path to the output XML file.

        Returns
        -------
        Path
            The path to the written file.
        """
        out_path = Path(output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        summary = report.get("summary", {})
        results = report.get("results", [])

        total = summary.get("total_tests", len(results))
        passed = summary.get("passed", 0)
        failed = summary.get("failed", 0)
        errored = summary.get("errored", 0)
        skipped = summary.get("skipped", 0)
        duration = summary.get("duration_ms", 0) / 1000.0

        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<testsuite name="qe-agent" '
            f'tests="{total}" '
            f'failures="{failed}" '
            f'errors="{errored}" '
            f'skipped="{skipped}" '
            f'time="{duration:.3f}" '
            f'timestamp="{datetime.now(timezone.utc).isoformat()}" '
            f'hostname="localhost">',
        ]

        for result in results:
            lines.append(self._testcase_element(result))

        lines.append("</testsuite>")

        out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out_path

    def _testcase_element(self, result: dict[str, Any]) -> str:
        """Build a single <testcase> element."""
        test_id = result.get("test_id", "unknown")
        endpoint = result.get("endpoint", "")
        method = result.get("method", "")
        status = result.get("status", "UNKNOWN")
        actual_status = result.get("actual_status_code")
        latency = result.get("latency_ms", 0) / 1000.0

        name = f"{method} {endpoint}"
        classname = f"qe-agent.{test_id}"

        attrs = f'name="{saxutils.escape(name)}" '
        attrs += f'classname="{saxutils.escape(classname)}" '
        attrs += f'time="{latency:.3f}" '
        attrs += f'status="{saxutils.escape(status)}"'

        if actual_status is not None:
            attrs += f' actual_status_code="{actual_status}"'

        lines = [f"<testcase {attrs}>"]

        # Add schema errors as system-out
        schema_errors = result.get("schema_errors") or []
        if schema_errors:
            error_text = "\n".join(saxutils.escape(e) for e in schema_errors)
            lines.append(f'  <system-out>{error_text}</system-out>')

        # Add failure/error element if test failed or errored
        if status == "FAILED":
            message = saxutils.escape(
                f"Expected {result.get('expected_status', '?')}, "
                f"got {actual_status}"
            )
            detail = ""
            if result.get("response_snapshot"):
                body = result["response_snapshot"].get("body")
                if body is not None:
                    detail = f"\nResponse body: {saxutils.escape(str(body))}"
                headers = result["response_snapshot"].get("headers", {})
                if headers:
                    detail += f"\nResponse headers: {saxutils.escape(str(headers))}"
            lines.append(f'  <failure message="{message}">{detail}</failure>')
        elif status == "ERRORED":
            error_msg = result.get("schema_errors", ["Unknown error"])[0]
            message = saxutils.escape(error_msg)
            detail = result.get("response_snapshot", {}).get("error", "")
            lines.append(f'  <error message="{message}">{saxutils.escape(detail)}</error>')

        lines.append("</testcase>")
        return "\n".join(lines)
