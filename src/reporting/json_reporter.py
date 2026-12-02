"""JSON report writer for QE Agent CI reporting."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class JSONReporter:
    """Writes QE Agent execution results to a JSON report file."""

    def write(
        self,
        report: dict[str, Any],
        output_path: str | Path,
    ) -> Path:
        """Write a test execution report to a JSON file.

        Parameters
        ----------
        report : dict
            The execution report dictionary (as produced by the CLI ``run``
            command).
        output_path : str | Path
            Path to the output JSON file.

        Returns
        -------
        Path
            The path to the written file.
        """
        out_path = Path(output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        output = {
            "report_format": "json",
            "report_format_version": "1.0",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            **report,
        }

        out_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
        return out_path

    def read(self, path: str | Path) -> dict[str, Any]:
        """Read a JSON report file."""
        return json.loads(Path(path).read_text(encoding="utf-8"))
