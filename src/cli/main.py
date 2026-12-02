"""qe-agent CLI — Typer + Rich interface for the QE Agent.

Commands:
  inspect-spec  Load and slice an OpenAPI spec, display endpoints
  sandbox       Start the local FastAPI sandbox API
  generate      Generate deterministic test cases from an OpenAPI spec
  execute       Execute test cases against a target API
  run           Full offline workflow: slice -> generate -> execute -> report
  usage         Show token telemetry for a previous run

Works without invoking the live Cursor agent (no credits consumed).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx
import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.json import JSON

from src.api.spec_parser import load_spec, list_endpoints, slice_by_tag, slice_by_endpoint, resolve_refs, strip_prose
from src.api.request_executor import RequestExecutor
from src.api.response_validator import ResponseValidator
from src.analyzer import FailureAnalyzer
from src.agent.model_router import ModelRouter
from src.tracking.cost_calculator import CostCalculator
from src.tracking.token_counter import TokenCounter, count_tokens
from src.models.contracts import TestCase, ExecutionResult
from src.generator import TestCaseGenerator
from src.mcp.server import (
    list_endpoints as mcp_list_endpoints,
    get_endpoint_spec as mcp_get_endpoint_spec,
    execute_test_batch as mcp_execute_test_batch,
    save_execution_report as mcp_save_execution_report,
    _state as mcp_state,
)
from src.reporting import JSONReporter, JUnitReporter
from src.tracking.exceptions import BudgetExceededError
from src.tracking.ai_budget import DEFAULT_OUTPUT_TOKEN_RESERVE


def _make_budget_router(
    profile: str,
    max_tokens: int,
    budget_usd: float | None,
    allow_downgrade: bool,
) -> ModelRouter:
    config_path = Path("config/config.yaml")
    strict = not allow_downgrade
    router = ModelRouter(
        config_path=config_path,
        active_profile=profile,
        auto_downgrade_to_free=allow_downgrade,
        strict_enforcement=strict,
    )
    router.set_tracker(
        max_tokens=max_tokens,
        budget_usd=budget_usd,
        strict_enforcement=strict,
    )
    return router


def _budget_enforced_flag(router: ModelRouter) -> bool:
    if router.token_tracker is None:
        return False
    t = router.token_tracker
    return t.strict_enforcement and (
        t.max_tokens is not None or t.budget_usd is not None
    )


def _tests_out_path(report_path: str | Path, tests_out: str | None) -> Path:
    """Path for generated test cases JSON (generate-compatible for ``execute``)."""
    if tests_out:
        return Path(tests_out)
    rp = Path(report_path)
    return rp.parent / f"{rp.stem}_tests.json"


def _run_async(coro):
    """Safely run an async coroutine, handling existing event loops."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None and loop.is_running():
        # Already in an async context: create a new loop in a thread
        import concurrent.futures

        def _run():
            new_loop = asyncio.new_event_loop()
            asyncio.set_event_loop(new_loop)
            try:
                return new_loop.run_until_complete(coro)
            finally:
                new_loop.close()

        with concurrent.futures.ThreadPoolExecutor() as executor:
            return executor.submit(_run).result()
    return asyncio.run(coro)

app = typer.Typer(name="qe-agent", help="AI-Powered API Testing & Validation Assistant")
console = Console()

# In-memory CLI state
_cli_state: dict = {
    "token_counter": TokenCounter(),
    "last_run_id": None,
    "last_results": [],
}


# ---------------------------------------------------------------------------
# inspect-spec
# ---------------------------------------------------------------------------
@app.command()
def inspect_spec(
    spec: str = typer.Argument(..., help="Path to OpenAPI/Swagger spec file (JSON or YAML)"),
    tag: Optional[str] = typer.Option(None, "--tag", "-t", help="Filter by OpenAPI tag"),
    path: Optional[str] = typer.Option(None, "--path", "-p", help="Filter by endpoint path"),
    method: Optional[str] = typer.Option(None, "--method", "-m", help="Filter by HTTP method"),
):
    """Load and inspect an OpenAPI spec."""
    try:
        spec_obj = load_spec(spec)
    except Exception as exc:
        console.print(f"[red]Error loading spec:[/red] {exc}")
        raise typer.Exit(1)

    # Token telemetry for loading the spec
    spec_text = json.dumps(spec_obj)
    _cli_state["token_counter"].count_input(spec_text)

    if tag:
        sliced = slice_by_tag(spec_obj, tag)
        eps = list_endpoints(sliced)
        console.print(f"[bold]Spec sliced by tag:[/bold] {tag}")
    elif path and method:
        sliced = slice_by_endpoint(spec_obj, path, method)
        if sliced is None:
            console.print(f"[red]Endpoint {method.upper()} {path} not found.[/red]")
            raise typer.Exit(1)
        eps = list_endpoints(sliced)
        console.print(f"[bold]Spec sliced by endpoint:[/bold] {method.upper()} {path}")
    else:
        eps = list_endpoints(spec_obj)
        console.print("[bold]All endpoints:[/bold]")

    table = Table(title="Endpoints")
    table.add_column("Method", style="cyan")
    table.add_column("Path", style="magenta")
    table.add_column("Tags", style="green")
    table.add_column("Auth", style="yellow")

    for ep in eps:
        table.add_row(
            ep["method"],
            ep["path"],
            ", ".join(ep["tags"]) if ep["tags"] else "-",
            ", ".join(ep["auth"]) if ep["auth"] else "-",
        )

    console.print(table)
    console.print(f"\n[bold]Total endpoints:[/bold] {len(eps)}")

    # Token summary
    token_summary = _cli_state["token_counter"].count_output(json.dumps(eps))
    console.print(Panel(
        f"[bold]Token telemetry (estimate):[/bold]\n"
        f"Input: {token_summary.input_tokens} | Output: {token_summary.output_tokens} | "
        f"Total: {token_summary.total_tokens} | Source: {token_summary.source}",
        title="Telemetry",
    ))


# ---------------------------------------------------------------------------
# sandbox
# ---------------------------------------------------------------------------
@app.command()
def sandbox(
    port: int = typer.Option(8123, "--port", "-p", help="Port to run the sandbox on"),
):
    """Start the local FastAPI sandbox API."""
    import uvicorn
    from src.models.contracts import TestCase  # noqa: F401  ensure contracts loadable

    console.print(f"[bold]Starting QE sandbox on http://localhost:{port}[/bold]")
    console.print("[dim]Press Ctrl+C to stop[/dim]")
    uvicorn.run("tests.sandbox_api.app:app", host="127.0.0.1", port=port, app_dir=".", log_level="warning")


# ---------------------------------------------------------------------------
# generate
# ---------------------------------------------------------------------------
@app.command()
def generate(
    spec: str = typer.Argument(..., help="Path to OpenAPI/Swagger spec file"),
    tag: Optional[str] = typer.Option(None, "--tag", "-t", help="Filter by OpenAPI tag"),
    out: Optional[str] = typer.Option(None, "--out", "-o", help="Output JSON file path"),
    ai: bool = typer.Option(False, "--ai", help="Use AI-backed generation via Cursor CLI (consumes Cursor tokens/credits)"),
    profile: str = typer.Option("free", "--profile", help="Model profile: free, balanced, performance"),
    categories: Optional[str] = typer.Option(None, "--categories", help="Comma-separated scenario categories"),
    max_tokens: int = typer.Option(15000, "--max-tokens", help="Max token budget (estimate)"),
    budget_usd: float | None = typer.Option(None, "--budget-usd", help="Max USD budget cap for the run"),
    allow_downgrade: bool = typer.Option(
        False,
        "--allow-downgrade",
        help="Soft mode: downgrade profile near caps instead of blocking (not strict)",
    ),
):
    """Generate Pydantic-validated test cases from an OpenAPI spec.

    Without --ai: deterministic offline generation (zero Cursor credits).
    With --ai: invokes Cursor CLI's headless 'agent -p' command -- **this
    consumes Cursor tokens/credits from your subscription.**
    """
    cat_list: list[str] | None = None
    if categories:
        cat_list = [c.strip() for c in categories.split(",") if c.strip()]

    try:
        spec_obj = load_spec(spec)
    except Exception as exc:
        console.print(f"[red]Error loading spec:[/red] {exc}")
        raise typer.Exit(1)

    if ai:
        console.print(
            "[bold yellow]WARNING: --ai will invoke Cursor CLI and consume tokens/credits.[/bold yellow]\n"
            f"  Profile: {profile}\n"
            f"  Model: {'auto (free/included)' if profile == 'free' else profile}\n"
            f"  Budget USD: {budget_usd or 'unset'}\n"
            f"  Max tokens: {max_tokens}\n"
            "  Deterministic fallback is used if Cursor CLI is unavailable.\n"
            "  Run without --ai for zero-credit generation."
        )

        router = _make_budget_router(profile, max_tokens, budget_usd, allow_downgrade)
    else:
        router = None

    if tag:
        sliced = slice_by_tag(spec_obj, tag)
    else:
        sliced = spec_obj

    if ai:
        spec_text = json.dumps(sliced)
        spec_tokens = count_tokens(spec_text).total_tokens
        if spec_tokens + DEFAULT_OUTPUT_TOKEN_RESERVE > max_tokens:
            console.print(
                f"[red]Sliced spec (~{spec_tokens} tokens) plus reserved output "
                f"({DEFAULT_OUTPUT_TOKEN_RESERVE}) exceeds --max-tokens {max_tokens}. Aborting.[/red]"
            )
            raise typer.Exit(1)

    generator = TestCaseGenerator()
    try:
        test_cases = generator.generate(
            sliced,
            categories=cat_list,
            profile=profile,
            use_ai=ai,
            budget_router=router,
        )
    except BudgetExceededError as exc:
        console.print(f"[red]Budget cap exceeded:[/red] {exc}")
        raise typer.Exit(1)

    if ai and router is not None:
        gen_telemetry = generator.telemetry()
        if gen_telemetry.get("ai_used"):
            summary = router.tracker_summary() or {}
            console.print(
                f"[dim]Run tracker: {summary.get('total_tokens', 0)} tokens "
                f"(cost: ${summary.get('cost_usd', 0):.6f})[/dim]"
            )

    # Token telemetry output
    gen_text = json.dumps([tc.model_dump(mode="json") for tc in test_cases])
    _cli_state["token_counter"].count_input(gen_text)
    token_summary = _cli_state["token_counter"].count_output(gen_text)

    gen_telemetry_out = generator.telemetry()

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "spec": spec,
        "tag": tag,
        "profile": profile,
        "ai": ai and gen_telemetry_out.get("ai_used", False),
        "total_tests": len(test_cases),
        "test_cases": [tc.model_dump(mode="json") for tc in test_cases],
        "token_telemetry": {
            "input_tokens": token_summary.input_tokens,
            "output_tokens": token_summary.output_tokens,
            "total_tokens": token_summary.total_tokens,
            "source": token_summary.source,
            "estimated": token_summary.estimated,
            "ai_used": gen_telemetry_out.get("ai_used", False),
        },
    }

    if out:
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
        console.print(f"[green]Test cases saved to {out_path}[/green]")
    else:
        console.print(JSON(json.dumps(output, indent=2)))

    console.print(f"\n[bold]Generated {len(test_cases)} test cases[/bold]")
    console.print(f"[bold]Token telemetry (estimate):[/bold] {token_summary.total_tokens} total tokens ({token_summary.source})")

    # Category breakdown
    from collections import Counter
    cat_counts = Counter(tc.scenario_category for tc in test_cases)
    console.print("[bold]Categories:[/bold] " + ", ".join(f"{k}={v}" for k, v in sorted(cat_counts.items())))


# ---------------------------------------------------------------------------
# execute
# ---------------------------------------------------------------------------
@app.command()
def execute(
    tests: str = typer.Argument(..., help="Path to test cases JSON file"),
    base_url: str = typer.Option("http://localhost:8123", "--base-url", "-b", help="Target API base URL"),
    seed_data: str = typer.Option(None, "--seed-data", "-s", help="Path to seed_data.yaml for path params and auth tokens"),
):
    """Execute test cases against a target API deterministically."""
    try:
        data = json.loads(Path(tests).read_text(encoding="utf-8"))
    except Exception as exc:
        console.print(f"[red]Error reading test file:[/red] {exc}")
        raise typer.Exit(1)

    test_cases = data.get("test_cases", [])
    if not test_cases:
        console.print("[yellow]No test cases found in file.[/yellow]")
        raise typer.Exit(1)

    # Load seed data if provided
    sd: dict[str, Any] = {}
    if seed_data:
        import yaml
        try:
            sd = yaml.safe_load(Path(seed_data).read_text(encoding="utf-8")) or {}
        except Exception as exc:
            console.print(f"[red]Error reading seed data:[/red] {exc}")
            raise typer.Exit(1)

    # Execute via RequestExecutor + ResponseValidator (deterministic, direct)
    executor = RequestExecutor(base_url=base_url)
    validator = ResponseValidator()

    results: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    errored = 0
    total_latency = 0.0

    for tc_raw in test_cases:
        try:
            tc = TestCase(
                test_id=tc_raw["test_id"],
                endpoint=tc_raw["endpoint"],
                method=tc_raw["method"],
                headers=tc_raw.get("headers", {}),
                query_params=tc_raw.get("query_params", {}),
                payload=tc_raw.get("payload"),
                expected_status=tc_raw["expected_status"],
                expected_schema=tc_raw.get("expected_schema"),
                scenario_category=tc_raw.get("scenario_category", "positive"),
            )
        except Exception as exc:
            results.append({
                "test_id": tc_raw.get("test_id", "unknown"),
                "status": "ERRORED",
                "error": f"Invalid test case: {exc}",
            })
            errored += 1
            continue

        exec_result = _run_async(executor.execute(tc, seed_data=sd))

        # Apply schema validation if an expected schema is present
        schema_errors: list[str] = list(exec_result.schema_errors or [])
        if exec_result.response_snapshot and tc.expected_schema:
            body = exec_result.response_snapshot.get("body")
            content_type = exec_result.response_snapshot.get("headers", {}).get("content-type", "")
            _passed, _errs = validator.validate(
                expected_status=tc.expected_status,
                actual_status=exec_result.actual_status_code or 0,
                response_body=body,
                expected_schema=tc.expected_schema,
                content_type=content_type,
            )
            schema_errors.extend(_errs)

        # Final status: schema errors override a passing status code
        final_status = "FAILED" if schema_errors else exec_result.status
        if final_status == "PASSED" and exec_result.actual_status_code != tc.expected_status:
            final_status = "FAILED"

        result_dict = exec_result.model_dump(mode="json")
        result_dict["schema_errors"] = schema_errors
        result_dict["status"] = final_status
        results.append(result_dict)

        if final_status == "PASSED":
            passed += 1
        elif final_status == "FAILED":
            failed += 1
        else:
            errored += 1
        total_latency += exec_result.latency_ms

    summary = {
        "total_tests": len(test_cases),
        "passed": passed,
        "failed": failed,
        "skipped": 0,
        "errored": errored,
        "duration_ms": round(total_latency, 2),
        "base_url": base_url,
    }

    output = {
        "summary": summary,
        "results": results,
        "token_telemetry": {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "source": "local_tiktoken_estimate",
            "estimated": True,
        },
    }

    table = Table(title="Execution Results")
    table.add_column("Test ID", style="cyan")
    table.add_column("Method", style="magenta")
    table.add_column("Endpoint", style="green")
    table.add_column("Status", style="bold")
    table.add_column("Status Code", style="yellow")
    table.add_column("Latency (ms)", style="blue")

    for r in results:
        status_color = "green" if r["status"] == "PASSED" else "red"
        table.add_row(
            r.get("test_id", "?"),
            r.get("method", "?"),
            r.get("endpoint", "?"),
            f"[{status_color}]{r['status']}[/{status_color}]",
            str(r.get("actual_status_code", "-")),
            str(r.get("latency_ms", "-")),
        )

    console.print(table)
    console.print(Panel(
        f"[bold]Summary:[/bold]\n"
        f"Total: {summary['total_tests']} | "
        f"Passed: {summary['passed']} | "
        f"Failed: {summary['failed']} | "
        f"Errored: {summary['errored']} | "
        f"Duration: {summary['duration_ms']} ms\n\n"
        f"[bold]Token telemetry (estimate):[/bold]\n"
        f"Input: {output['token_telemetry']['input_tokens']} | "
        f"Output: {output['token_telemetry']['output_tokens']} | "
        f"Total: {output['token_telemetry']['total_tokens']} | "
        f"Source: {output['token_telemetry']['source']}",
        title="Execution Summary",
    ))

    _cli_state["last_run_id"] = f"RUN-{uuid.uuid4().hex[:8]}"
    _cli_state["last_results"] = results
    _cli_state["last_summary"] = summary
    _cli_state["last_telemetry"] = output["token_telemetry"]


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------
@app.command()
def run(
    spec: str = typer.Argument(..., help="Path to OpenAPI/Swagger spec file"),
    base_url: str = typer.Option("http://localhost:8123", "--base-url", "-b", help="Target API base URL"),
    tag: Optional[str] = typer.Option(None, "--tag", "-t", help="Filter by OpenAPI tag"),
    format: str = typer.Option("json", "--format", "-f", help="Report format: json, junit, or both"),
    out: Optional[str] = typer.Option(None, "--out", "-o", help="Output report file path"),
    tests_out: Optional[str] = typer.Option(
        None,
        "--tests-out",
        help="Save generated test cases JSON (default: <report-stem>_tests.json next to --out)",
    ),
    seed_data: Optional[str] = typer.Option(
        None,
        "--seed-data",
        "-s",
        help="Path to seed_data.yaml for path params and auth (default: tests/sandbox_api/seed_data.yaml)",
    ),
    categories: Optional[str] = typer.Option(
        None,
        "--categories",
        help="Comma-separated scenario categories (default: all five)",
    ),
    ai: bool = typer.Option(
        False,
        "--ai",
        help="Use AI-backed test generation via Cursor CLI (consumes Cursor tokens/credits)",
    ),
    max_tokens: int = typer.Option(15000, "--max-tokens", help="Max token budget (estimate)"),
    profile: str = typer.Option("free", "--profile", help="Model profile: free, balanced, performance"),
    budget_usd: float | None = typer.Option(None, "--budget-usd", help="Max USD budget cap for the run"),
    triage: bool = typer.Option(False, "--triage", help="Run AI failure triage on failed results (consumes Cursor tokens/credits)"),
    allow_downgrade: bool = typer.Option(
        False,
        "--allow-downgrade",
        help="Soft mode: downgrade profile near caps instead of blocking (not strict)",
    ),
):
    """Full workflow: slice spec -> generate tests -> execute -> report; optional AI generate/triage."""
    run_id = f"RUN-{uuid.uuid4().hex[:8]}"
    cat_list: list[str] | None = None
    if categories:
        cat_list = [c.strip() for c in categories.split(",") if c.strip()]

    console.print(Panel(f"[bold]qe-agent run[/bold]\nRun ID: {run_id}\nSpec: {spec}\nBase URL: {base_url}\nProfile: {profile}\nMax tokens: {max_tokens}\nBudget USD: {budget_usd or 'unset'}", title="Starting"))

    if ai:
        console.print(
            "[bold yellow]WARNING: --ai will invoke Cursor CLI for test generation (consumes tokens/credits).[/bold yellow]\n"
            f"  Profile: {profile}\n"
            f"  Model: {'auto (free/included)' if profile == 'free' else profile}\n"
            "  Deterministic fallback is used if Cursor CLI is unavailable."
        )
    if triage:
        console.print(
            "[bold yellow]WARNING: --triage will invoke Cursor CLI for failure analysis (consumes tokens/credits).[/bold yellow]\n"
            f"  Profile: {profile}\n"
            f"  Only FAILED results are sent for triage (token efficient).\n"
            "  Deterministic fallback is used if Cursor CLI is unavailable."
        )
    if not ai and not triage:
        console.print("[dim]No --ai or --triage: this run uses zero Cursor credits.[/dim]")

    router = _make_budget_router(profile, max_tokens, budget_usd, allow_downgrade)

    # Step 1: Load and slice spec
    try:
        spec_obj = load_spec(spec)
    except Exception as exc:
        console.print(f"[red]Error loading spec:[/red] {exc}")
        raise typer.Exit(1)

    if tag:
        sliced = slice_by_tag(spec_obj, tag)
    else:
        sliced = spec_obj

    eps = list_endpoints(sliced)
    console.print(f"[green]Step 1:[/green] Sliced spec — {len(eps)} endpoints found")

    # Token check: spec tokens
    spec_text = json.dumps(sliced)
    spec_tokens = _cli_state["token_counter"].count_input(spec_text).total_tokens
    console.print(f"[dim]Spec token estimate: {spec_tokens}[/dim]")

    if (ai or triage) and spec_tokens + DEFAULT_OUTPUT_TOKEN_RESERVE > max_tokens:
        console.print(
            f"[red]Sliced spec ({spec_tokens} tokens) plus reserved output "
            f"({DEFAULT_OUTPUT_TOKEN_RESERVE}) exceeds --max-tokens {max_tokens}. Aborting.[/red]"
        )
        raise typer.Exit(1)

    # Step 2: Generate Pydantic-validated test cases via TestCaseGenerator
    generator = TestCaseGenerator()
    try:
        test_case_models = generator.generate(
            sliced,
            categories=cat_list,
            profile=profile,
            use_ai=ai,
            budget_router=router if ai else None,
        )
    except BudgetExceededError as exc:
        console.print(f"[red]Budget cap exceeded during generation:[/red] {exc}")
        raise typer.Exit(1)
    test_cases = [tc.model_dump(mode="json") for tc in test_case_models]
    gen_mode = "AI-backed" if ai else "deterministic"
    console.print(f"[green]Step 2:[/green] Generated {len(test_cases)} test cases ({gen_mode})")
    if ai:
        gen_tel = generator.telemetry()
        if gen_tel.get("ai_used"):
            summary = router.tracker_summary() or {}
            console.print(
                f"[dim]Generation tracker: {summary.get('total_tokens', 0)} tokens "
                f"(cost: ${summary.get('cost_usd', 0):.6f})[/dim]"
            )

    report_path_for_tests = out or f"reports/{run_id}.json"
    tests_path = _tests_out_path(report_path_for_tests, tests_out)
    tests_path.parent.mkdir(parents=True, exist_ok=True)
    gen_telemetry_out = generator.telemetry()
    tests_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "spec": spec,
        "tag": tag,
        "profile": profile,
        "ai": ai and gen_telemetry_out.get("ai_used", False),
        "total_tests": len(test_cases),
        "test_cases": test_cases,
        "token_telemetry": {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "source": gen_telemetry_out.get("source", "local_tiktoken_estimate"),
            "estimated": gen_telemetry_out.get("estimated", True),
            "ai_used": gen_telemetry_out.get("ai_used", False),
        },
    }
    tests_path.write_text(json.dumps(tests_payload, indent=2), encoding="utf-8")
    console.print(f"[green]Step 2b:[/green] Test cases saved to {tests_path}")

    # Step 3: Execute via RequestExecutor + ResponseValidator (deterministic, direct)
    console.print(f"[green]Step 3:[/green] Executing test batch against {base_url}...")
    executor = RequestExecutor(base_url=base_url)
    validator = ResponseValidator()

    # Load seed data for path params and auth
    sd: dict[str, Any] = {}
    seed_path = Path(seed_data) if seed_data else Path("tests/sandbox_api/seed_data.yaml")
    if seed_path.exists():
        import yaml
        try:
            sd = yaml.safe_load(seed_path.read_text(encoding="utf-8")) or {}
        except Exception:
            sd = {}

    results: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    errored = 0
    total_latency = 0.0

    for tc_raw in test_cases:
        try:
            tc = TestCase(
                test_id=tc_raw["test_id"],
                endpoint=tc_raw["endpoint"],
                method=tc_raw["method"],
                headers=tc_raw.get("headers", {}),
                query_params=tc_raw.get("query_params", {}),
                payload=tc_raw.get("payload"),
                expected_status=tc_raw["expected_status"],
                expected_schema=tc_raw.get("expected_schema"),
                scenario_category=tc_raw.get("scenario_category", "positive"),
            )
        except Exception as exc:
            results.append({
                "test_id": tc_raw.get("test_id", "unknown"),
                "status": "ERRORED",
                "error": f"Invalid test case: {exc}",
            })
            errored += 1
            continue

        exec_result = _run_async(executor.execute(tc, seed_data=sd))

        schema_errors: list[str] = list(exec_result.schema_errors or [])
        if exec_result.response_snapshot and tc.expected_schema:
            body = exec_result.response_snapshot.get("body")
            content_type = exec_result.response_snapshot.get("headers", {}).get("content-type", "")
            _passed, _errs = validator.validate(
                expected_status=tc.expected_status,
                actual_status=exec_result.actual_status_code or 0,
                response_body=body,
                expected_schema=tc.expected_schema,
                content_type=content_type,
            )
            schema_errors.extend(_errs)

        final_status = "FAILED" if schema_errors else exec_result.status
        if final_status == "PASSED" and exec_result.actual_status_code != tc.expected_status:
            final_status = "FAILED"

        result_dict = exec_result.model_dump(mode="json")
        result_dict["schema_errors"] = schema_errors
        result_dict["status"] = final_status
        results.append(result_dict)

        if final_status == "PASSED":
            passed += 1
        elif final_status == "FAILED":
            failed += 1
        else:
            errored += 1
        total_latency += exec_result.latency_ms

    summary = {
        "total_tests": len(test_cases),
        "passed": passed,
        "failed": failed,
        "skipped": 0,
        "errored": errored,
        "duration_ms": round(total_latency, 2),
        "base_url": base_url,
    }

    exec_output = {
        "summary": summary,
        "results": results,
        "token_telemetry": {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "source": "local_tiktoken_estimate",
            "estimated": True,
        },
    }

    # Step 4: Save report
    report = {
        "run_id": run_id,
        "spec": spec,
        "tag": tag,
        "base_url": base_url,
        "profile": profile,
        "max_tokens": max_tokens,
        "generation_ai": ai,
        "generation_ai_used": gen_telemetry_out.get("ai_used", False),
        "generation_telemetry": tests_payload.get("token_telemetry"),
        "summary": summary,
        "test_cases_path": str(tests_path),
        "test_cases": test_cases,
        "results": results,
        "token_telemetry": exec_output["token_telemetry"],
        "status": "COMPLETED_WITH_FAILURES" if summary["failed"] > 0 else "COMPLETED_ALL_PASS",
    }

    # Add model router / budget summary to report
    router_summary = router.tracker_summary()
    if router_summary:
        report["router_summary"] = router_summary
        report["budget_enforced"] = _budget_enforced_flag(router)

    out_path = out or f"reports/{run_id}.json"
    report_result = _run_async(mcp_save_execution_report(run_id=run_id, report=report, output_path=out_path))
    report_output = json.loads(report_result[0].text)

    console.print(f"[green]Step 4:[/green] Report saved to {report_output['path']}")

    # Write additional report formats if requested
    json_reporter = JSONReporter()
    junit_reporter = JUnitReporter()

    json_path = out or f"reports/{run_id}.json"
    json_reporter.write(report, json_path)

    if format in ("junit", "both"):
        junit_path = out.replace(".json", ".xml") if out else f"reports/{run_id}.xml"
        junit_reporter.write(report, junit_path)
        console.print(f"[green]Step 4:[/green] JUnit report saved to {junit_path}")

    # Display results
    table = Table(title="Execution Results")
    table.add_column("Test ID", style="cyan")
    table.add_column("Method", style="magenta")
    table.add_column("Endpoint", style="green")
    table.add_column("Status", style="bold")
    table.add_column("Status Code", style="yellow")
    table.add_column("Latency (ms)", style="blue")

    for r in results:
        status_color = "green" if r["status"] == "PASSED" else "red"
        table.add_row(
            r.get("test_id", "?"),
            r.get("method", "?"),
            r.get("endpoint", "?"),
            f"[{status_color}]{r['status']}[/{status_color}]",
            str(r.get("actual_status_code", "-")),
            str(r.get("latency_ms", "-")),
        )

    console.print(table)
    console.print(Panel(
        f"[bold]Final Summary:[/bold]\n"
        f"Total: {summary['total_tests']} | Passed: {summary['passed']} | "
        f"Failed: {summary['failed']} | Errored: {summary['errored']}\n\n"
        f"[bold]Token telemetry (estimate):[/bold]\n"
        f"Input: {exec_output['token_telemetry']['input_tokens']} | "
        f"Output: {exec_output['token_telemetry']['output_tokens']} | "
        f"Total: {exec_output['token_telemetry']['total_tokens']} | "
        f"Source: {exec_output['token_telemetry']['source']}\n\n"
        f"[bold]Run status:[/bold] {report['status']}",
        title="Week 1 Deliverable — Complete",
    ))

    # Step 5: AI failure triage (only when --triage is passed)
    triage_results: list[dict[str, Any]] = []
    if triage:
        # Budget check before triage
        console.print("[green]Step 5:[/green] Running AI failure triage on failed results...")
        analyzer = FailureAnalyzer()
        try:
            triage_models = analyzer.triage(
                results, profile=profile, use_ai=True, budget_router=router
            )
        except BudgetExceededError as exc:
            console.print(f"[red]Budget cap exceeded before triage:[/red] {exc}")
            raise typer.Exit(1)
        triage_results = [fa.model_dump(mode="json") for fa in triage_models]

        triage_table = Table(title="Failure Triage")
        triage_table.add_column("Test ID", style="cyan")
        triage_table.add_column("Category", style="magenta")
        triage_table.add_column("Confidence", style="blue")
        triage_table.add_column("Hypothesis", style="green")
        triage_table.add_column("Recommended Fix", style="yellow")

        for fa in triage_results:
            triage_table.add_row(
                fa.get("test_id", "?"),
                fa.get("failure_category", "?"),
                str(fa.get("confidence_level", "-")),
                (fa.get("root_cause_hypothesis", "") or "")[:60],
                (fa.get("recommended_fix", "") or "")[:60],
            )
        console.print(triage_table)

        tel = analyzer.telemetry
        console.print(Panel(
            f"[bold]Triage Token Telemetry:[/bold]\n"
            f"Input: {tel['input_tokens']} | "
            f"Output: {tel['output_tokens']} | "
            f"Total: {tel['total_tokens']} | "
            f"Source: {tel['source']} | "
            f"AI Used: {tel['ai_used']}",
            title="Triage Summary",
        ))

        # Accumulate triage tokens if AI was used
        if tel.get("ai_used"):
            summary = router.tracker_summary() or {}
            console.print(
                f"[dim]Run tracker after triage: {summary.get('total_tokens', 0)} tokens "
                f"(cost: ${summary.get('cost_usd', 0):.6f})[/dim]"
            )

        # Merge triage results into report and persist updated JSON
        report["triage_results"] = triage_results
        report["triage_telemetry"] = tel
        report["triage_ai_used"] = tel.get("ai_used", False)
        json_reporter.write(report, json_path)
        triage_sidecar = Path(json_path).with_suffix(".triage.json")
        triage_sidecar.write_text(
            json.dumps(
                {
                    "source_file": str(json_path),
                    "profile": profile,
                    "triage_ai_used": tel.get("ai_used", False),
                    "triage_telemetry": tel,
                    "triage_results": triage_results,
                    "budget_enforced": _budget_enforced_flag(router),
                    "router_summary": router.tracker_summary(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        console.print(f"[green]Step 5b:[/green] Triage saved to {triage_sidecar} (report updated)")

    # Add router summary to state
    _cli_state["router_summary"] = router.tracker_summary()


# ---------------------------------------------------------------------------
# usage
# ---------------------------------------------------------------------------
@app.command()
def usage(
    run_id: Optional[str] = typer.Argument(None, help="Run ID to inspect (defaults to last run)"),
):
    """Show token telemetry for a previous run."""
    rid = run_id or _cli_state.get("last_run_id")
    if not rid:
        console.print("[yellow]No run ID provided and no previous run found.[/yellow]")
        raise typer.Exit(1)

    telemetry = _cli_state.get("last_telemetry")
    if not telemetry:
        console.print(f"[yellow]No telemetry data for run {rid}.[/yellow]")
        raise typer.Exit(1)

    console.print(Panel(
        f"[bold]Run ID:[/bold] {rid}\n"
        f"[bold]Input tokens:[/bold] {telemetry['input_tokens']}\n"
        f"[bold]Output tokens:[/bold] {telemetry['output_tokens']}\n"
        f"[bold]Total tokens:[/bold] {telemetry['total_tokens']}\n"
        f"[bold]Source:[/bold] {telemetry['source']}\n"
        f"[bold]Estimated:[/bold] {telemetry['estimated']}",
        title="Token Usage",
    ))


# ---------------------------------------------------------------------------
# triage
# ---------------------------------------------------------------------------
@app.command()
def triage(
    results_file: str = typer.Argument(..., help="Path to execution results JSON file"),
    profile: str = typer.Option("free", "--profile", help="Model profile: free, balanced, performance"),
    max_tokens: int = typer.Option(15000, "--max-tokens", help="Max token budget (estimate)"),
    budget_usd: float | None = typer.Option(None, "--budget-usd", help="Max USD budget cap for the run"),
    allow_downgrade: bool = typer.Option(
        False,
        "--allow-downgrade",
        help="Soft mode: downgrade profile near caps instead of blocking (not strict)",
    ),
):
    """Run AI failure triage on failed execution results from a JSON file.

    Only FAILED results are sent to Cursor CLI — **this consumes Cursor
    tokens/credits.** Without --triage on run, this is the only way to
    invoke AI triage.
    """
    try:
        data = json.loads(Path(results_file).read_text(encoding="utf-8"))
    except Exception as exc:
        console.print(f"[red]Error reading results file:[/red] {exc}")
        raise typer.Exit(1)

    results = data.get("results", [])
    if not results:
        # The `run` command nests results under "report.results"
        results = data.get("report", {}).get("results", [])
    if not results:
        console.print("[yellow]No results found in file.[/yellow]")
        raise typer.Exit(1)

    console.print(
        "[bold yellow]WARNING: triage will invoke Cursor CLI and consume tokens/credits.[/bold yellow]\n"
        f"  Profile: {profile}\n"
        f"  Model: {'auto (free/included)' if profile == 'free' else profile}\n"
        f"  Budget USD: {budget_usd or 'unset'}\n"
        f"  Max tokens: {max_tokens}\n"
        f"  Only FAILED results are sent for triage (token efficient).\n"
        "  Deterministic fallback is used if Cursor CLI is unavailable."
    )

    router = _make_budget_router(profile, max_tokens, budget_usd, allow_downgrade)

    analyzer = FailureAnalyzer()
    try:
        triage_models = analyzer.triage(
            results, profile=profile, use_ai=True, budget_router=router
        )
    except BudgetExceededError as exc:
        console.print(f"[red]Budget cap exceeded:[/red] {exc}")
        raise typer.Exit(1)
    triage_results = [fa.model_dump(mode="json") for fa in triage_models]

    if not triage_results:
        console.print("[green]No failed results to triage.[/green]")
        raise typer.Exit(0)

    table = Table(title="Failure Triage")
    table.add_column("Test ID", style="cyan")
    table.add_column("Category", style="magenta")
    table.add_column("Confidence", style="blue")
    table.add_column("Hypothesis", style="green")
    table.add_column("Recommended Fix", style="yellow")

    for fa in triage_results:
        table.add_row(
            fa.get("test_id", "?"),
            fa.get("failure_category", "?"),
            str(fa.get("confidence_level", "-")),
            (fa.get("root_cause_hypothesis", "") or "")[:60],
            (fa.get("recommended_fix", "") or "")[:60],
        )
    console.print(table)

    tel = analyzer.telemetry
    console.print(Panel(
        f"[bold]Triage Token Telemetry:[/bold]\n"
        f"Input: {tel['input_tokens']} | "
        f"Output: {tel['output_tokens']} | "
        f"Total: {tel['total_tokens']} | "
        f"Source: {tel['source']} | "
        f"AI Used: {tel['ai_used']}",
        title="Triage Summary",
    ))

    # Accumulate triage tokens if AI was used
    if tel.get("ai_used"):
        summary = router.tracker_summary() or {}
        console.print(
            f"[dim]Run tracker: {summary.get('total_tokens', 0)} tokens "
            f"(cost: ${summary.get('cost_usd', 0):.6f})[/dim]"
        )

    # Save triage results
    out_path = Path(results_file).with_suffix(".triage.json")
    out_path.write_text(
        json.dumps({
            "source_file": results_file,
            "profile": profile,
            "triage_ai_used": tel.get("ai_used", False),
            "triage_telemetry": tel,
            "triage_results": triage_results,
            "budget_enforced": _budget_enforced_flag(router),
            "router_summary": router.tracker_summary(),
        }, indent=2),
        encoding="utf-8",
    )
    console.print(f"[green]Triage results saved to {out_path}[/green]")


if __name__ == "__main__":
    app()
