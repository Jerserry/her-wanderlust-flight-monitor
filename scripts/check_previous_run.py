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


class GuardError(RuntimeError):
    """Raised whenever the previous-run safety decision is not trustworthy."""


def evaluate_runs(
    runs, current_run_id, current_run_number, current_run_attempt,
    event_name="schedule", recovery_approved=False,
):
    """Allow only attempt 1 when the immediately preceding run completed successfully."""
    try:
        attempt = int(current_run_attempt)
        current_number = int(current_run_number)
        current_id = int(current_run_id)
    except (TypeError, ValueError) as error:
        raise GuardError("Current GitHub run metadata is invalid; blocking monitor.") from error

    if attempt != 1:
        raise GuardError(
            "Workflow reruns are blocked by the safety gate; manual recovery review is required."
        )

    if not isinstance(runs, list):
        raise GuardError("GitHub workflow history response is invalid; blocking monitor.")

    current = next(
        (item for item in runs if str(item.get("id")) == str(current_id)),
        None,
    )
    if not isinstance(current, dict) or int(current.get("run_number", -1)) != current_number:
        raise GuardError("Current run is missing from GitHub workflow history; blocking monitor.")

    previous = [
        item for item in runs
        if isinstance(item, dict)
        and str(item.get("id")) != str(current_id)
        and isinstance(item.get("run_number"), int)
        and item["run_number"] < current_number
    ]
    if not previous:
        raise GuardError("No previous workflow run is available to verify; blocking monitor.")

    latest_previous = max(previous, key=lambda item: item["run_number"])
    if recovery_approved and event_name == "workflow_dispatch":
        if latest_previous.get("status") != "completed" or not latest_previous.get("conclusion"):
            raise GuardError("Manual recovery cannot override an incomplete previous run; blocking monitor.")
        return True

    if latest_previous.get("status") != "completed" or latest_previous.get("conclusion") != "success":
        run_number = latest_previous.get("run_number", "unknown")
        status = latest_previous.get("status", "unknown")
        conclusion = latest_previous.get("conclusion", "unknown")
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
    except (HTTPError, URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError) as error:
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
