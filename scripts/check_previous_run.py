"""Fail-closed guard for the previous scheduled flight-monitor run.

A failed or ambiguous previous run blocks the next run. Reruns are deliberately
blocked so retrying a failed run cannot bypass the cross-run safety gate.
"""
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

API_ROOT = "https://api.github.com"
RECOVERABLE_FAILURE_CONCLUSIONS = {"action_required", "cancelled", "failure", "timed_out"}


class GuardError(RuntimeError):
    """Raised whenever the previous-run safety decision is not trustworthy."""


def _positive_int(value, field):
    """Accept positive integers or decimal environment strings; reject bools/floats."""
    if isinstance(value, bool):
        raise GuardError(f"{field} is invalid; blocking monitor.")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and value.isdecimal():
        parsed = int(value)
    else:
        raise GuardError(f"{field} is invalid; blocking monitor.")
    if parsed <= 0:
        raise GuardError(f"{field} is invalid; blocking monitor.")
    return parsed


def _validate_run_item(item):
    """Reject malformed API records rather than silently skipping ambiguous history."""
    if not isinstance(item, dict):
        raise GuardError("GitHub workflow history contains a malformed run; blocking monitor.")
    _positive_int(item.get("id"), "Workflow run id")
    _positive_int(item.get("run_number"), "Workflow run number")
    if not isinstance(item.get("status"), str) or not item["status"]:
        raise GuardError("GitHub workflow history contains an invalid run status; blocking monitor.")
    if "conclusion" not in item:
        raise GuardError("GitHub workflow history contains an invalid run conclusion; blocking monitor.")
    conclusion = item["conclusion"]
    if conclusion is not None and not isinstance(conclusion, str):
        raise GuardError("GitHub workflow history contains an invalid run conclusion; blocking monitor.")


def evaluate_runs(
    runs, current_run_id, current_run_number, current_run_attempt,
    event_name="schedule", recovery_approved=False,
):
    """Allow only attempt 1 when the immediately preceding run completed successfully."""
    current_id = _positive_int(current_run_id, "Current GitHub run id")
    current_number = _positive_int(current_run_number, "Current GitHub run number")
    attempt = _positive_int(current_run_attempt, "Current GitHub run attempt")

    if attempt != 1:
        raise GuardError(
            "Workflow reruns are blocked by the safety gate; manual recovery review is required."
        )

    if not isinstance(runs, list):
        raise GuardError("GitHub workflow history response is invalid; blocking monitor.")
    for item in runs:
        _validate_run_item(item)

    current = next(
        (item for item in runs if item["id"] == current_id),
        None,
    )
    if current is None or current["run_number"] != current_number:
        raise GuardError("Current run is missing from GitHub workflow history; blocking monitor.")

    previous = [
        item for item in runs
        if item["id"] != current_id and item["run_number"] < current_number
    ]
    if not previous:
        raise GuardError("No previous workflow run is available to verify; blocking monitor.")

    latest_previous = max(previous, key=lambda item: item["run_number"])
    if latest_previous["status"] != "completed":
        raise GuardError("Manual recovery cannot override an incomplete previous run; blocking monitor.")

    previous_conclusion = latest_previous["conclusion"]
    if not previous_conclusion:
        raise GuardError("Manual recovery cannot override an incomplete previous run; blocking monitor.")

    if previous_conclusion == "success":
        return True

    if (
        recovery_approved is True
        and event_name == "workflow_dispatch"
        and previous_conclusion in RECOVERABLE_FAILURE_CONCLUSIONS
    ):
        return True

    if previous_conclusion != "success":
        run_number = latest_previous["run_number"]
        status = latest_previous["status"]
        conclusion = latest_previous["conclusion"] or "unknown"
        raise GuardError(
            f"Previous workflow run #{run_number} is not a confirmed success "
            f"(status={status}, conclusion={conclusion}); blocking monitor."
        )
    return True


def fetch_workflow_runs(repository, workflow_file, token, opener=urlopen):
    if not repository or "/" not in repository or not token:
        raise GuardError("GitHub repository or token is unavailable; blocking monitor.")
    workflow = quote(workflow_file, safe="")
    url = (
        f"{API_ROOT}/repos/{repository}/actions/workflows/{workflow}/runs"
        "?per_page=100"
    )
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "her-wanderlust-flight-monitor-safety-gate",
        },
        method="GET",
    )
    try:
        with opener(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as error:
        # Network, HTTP, decoding, and unexpected adapter failures all fail closed.
        raise GuardError("Unable to verify previous GitHub workflow run; blocking monitor.") from error

    runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
    if not isinstance(runs, list):
        raise GuardError("GitHub workflow history payload is invalid; blocking monitor.")
    return runs


def main():
    try:
        repository = os.environ.get("GITHUB_REPOSITORY")
        token = os.environ.get("GH_TOKEN")
        current_run_id = os.environ.get("GITHUB_RUN_ID")
        current_run_number = os.environ.get("GITHUB_RUN_NUMBER")
        current_run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT")
        workflow_file = os.environ.get("WORKFLOW_FILE", "flight-monitor.yml")
        event_name = os.environ.get("GITHUB_EVENT_NAME", "schedule")
        recovery_approved = os.environ.get("RECOVERY_APPROVED", "false").lower() == "true"

        # Block reruns before making any API request.
        if current_run_attempt != "1":
            raise GuardError(
                "Workflow reruns are blocked by the safety gate; manual recovery review is required."
            )
        runs = fetch_workflow_runs(repository, workflow_file, token)
        evaluate_runs(
            runs, current_run_id, current_run_number, current_run_attempt,
            event_name=event_name, recovery_approved=recovery_approved,
        )
    except GuardError as error:
        print(f"WORKFLOW SAFETY GATE BLOCKED: {error}", file=sys.stderr)
        raise SystemExit(1) from error

    print("WORKFLOW SAFETY GATE PASSED: previous run completed successfully.")


if __name__ == "__main__":
    main()
