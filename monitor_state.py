"""Validation and safe loading for the persistent flight-monitor state.

This module is deliberately not wired into monitor.py in this commit.
A missing or invalid state must fail closed when the preflight is integrated.
"""
import json
import re
import os
import tempfile
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).parent
STATE_PATH = ROOT / "docs/data/monitor_state.json"

API_STATUSES = {
    "ACTIVE",
    "PAUSED_QUOTA",
    "PAUSED_ERROR",
    "VALIDATION_REQUIRED",
    "RECOVERY_CHECK",
}
PAIR_PATTERN = re.compile(
    r"^(?P<destination>[A-Z]{3})\|round_trip\|"
    r"(?P<departure>\d{4}-\d{2}-\d{2})\|"
    r"(?P<return>\d{4}-\d{2}-\d{2})$"
)


class MonitorStateError(ValueError):
    """Raised when persistent monitor state is missing or unsafe to use."""


def _aware_datetime(value, field, nullable=False):
    if value is None and nullable:
        return
    if not isinstance(value, str):
        raise MonitorStateError(f"{field} must be an ISO-8601 datetime.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise MonitorStateError(f"{field} must be an ISO-8601 datetime.") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise MonitorStateError(f"{field} must include a timezone offset.")


def _validate_pair_key(value, field):
    if not isinstance(value, str):
        raise MonitorStateError(f"{field} entries must be strings.")
    match = PAIR_PATTERN.fullmatch(value)
    if not match:
        raise MonitorStateError(f"{field} contains an invalid date-pair key.")
    try:
        departure = date.fromisoformat(match.group("departure"))
        returning = date.fromisoformat(match.group("return"))
    except ValueError as error:
        raise MonitorStateError(f"{field} contains an invalid calendar date.") from error
    if returning <= departure:
        raise MonitorStateError(f"{field} return date must follow departure date.")


def validate_monitor_state(state):
    """Validate the complete version-1 state document; return it unchanged."""
    if not isinstance(state, dict):
        raise MonitorStateError("Monitor state must be a JSON object.")
    required = {"schema_version", "provider", "api", "checkpoint", "updated_at"}
    if set(state) != required:
        raise MonitorStateError("Monitor state has missing or unexpected top-level fields.")
    if state["schema_version"] != 1 or isinstance(state["schema_version"], bool):
        raise MonitorStateError("Unsupported monitor-state schema_version.")
    if state["provider"] != "serpapi":
        raise MonitorStateError("Unsupported monitor-state provider.")

    api = state["api"]
    if not isinstance(api, dict) or set(api) != {
        "status", "pause_reason", "paused_at", "quota_period",
        "reported_limit", "reported_usage", "recovery_requires_manual_confirmation",
    }:
        raise MonitorStateError("API state has missing or unexpected fields.")
    if api["status"] not in API_STATUSES:
        raise MonitorStateError("API status is not recognized.")
    if api["pause_reason"] is not None and not isinstance(api["pause_reason"], str):
        raise MonitorStateError("api.pause_reason must be a string or null.")
    _aware_datetime(api["paused_at"], "api.paused_at", nullable=True)
    if not isinstance(api["quota_period"], str) or not api["quota_period"]:
        raise MonitorStateError("api.quota_period must be a non-empty string.")
    for field in ("reported_limit", "reported_usage"):
        value = api[field]
        if value is not None and (
            not isinstance(value, int) or isinstance(value, bool) or value < 0
        ):
            raise MonitorStateError(f"api.{field} must be a non-negative integer or null.")
    if not isinstance(api["recovery_requires_manual_confirmation"], bool):
        raise MonitorStateError("api.recovery_requires_manual_confirmation must be boolean.")

    checkpoint = state["checkpoint"]
    if not isinstance(checkpoint, dict) or set(checkpoint) != {
        "cycle_id", "completed_pairs", "failed_pairs", "last_completed_at",
    }:
        raise MonitorStateError("Checkpoint has missing or unexpected fields.")
    if not isinstance(checkpoint["cycle_id"], str) or not re.fullmatch(
        r"\d{4}-\d{2}", checkpoint["cycle_id"]
    ):
        raise MonitorStateError("checkpoint.cycle_id must use YYYY-MM.")
    try:
        datetime.strptime(checkpoint["cycle_id"], "%Y-%m")
    except ValueError as error:
        raise MonitorStateError("checkpoint.cycle_id is not a valid month.") from error

    completed = checkpoint["completed_pairs"]
    failed = checkpoint["failed_pairs"]
    if not isinstance(completed, list) or not isinstance(failed, list):
        raise MonitorStateError("Checkpoint pair collections must be lists.")
    for key in completed:
        _validate_pair_key(key, "checkpoint.completed_pairs")
    if len(completed) != len(set(completed)):
        raise MonitorStateError("checkpoint.completed_pairs contains duplicates.")
    for item in failed:
        if not isinstance(item, dict) or set(item) != {"pair_key", "reason", "failed_at"}:
            raise MonitorStateError("Each failed pair must contain pair_key, reason, and failed_at.")
        _validate_pair_key(item["pair_key"], "checkpoint.failed_pairs")
        if not isinstance(item["reason"], str) or not item["reason"]:
            raise MonitorStateError("Failed-pair reason must be a non-empty string.")
        _aware_datetime(item["failed_at"], "checkpoint.failed_pairs.failed_at")
    _aware_datetime(checkpoint["last_completed_at"], "checkpoint.last_completed_at", nullable=True)
    _aware_datetime(state["updated_at"], "updated_at")
    return state


def load_monitor_state(path=STATE_PATH):
    """Load and validate persisted state; never silently initialize or reset it."""
    path = Path(path)
    if not path.is_file():
        raise MonitorStateError("Persistent monitor state is missing; refusing to proceed.")
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise MonitorStateError("Persistent monitor state is unreadable or invalid JSON.") from error
    return validate_monitor_state(state)



def persist_quota_pause(path=STATE_PATH, paused_at=None):
    """Atomically persist a manual-recovery-required quota pause."""
    path = Path(path)
    try:
        state = load_monitor_state(path)
        timestamp = paused_at or datetime.now().astimezone().isoformat()
        _aware_datetime(timestamp, "api.paused_at")
        updated = json.loads(json.dumps(state))
        updated["api"].update({
            "status": "PAUSED_QUOTA",
            "pause_reason": "http_429_rate_limit",
            "paused_at": timestamp,
            "recovery_requires_manual_confirmation": True,
        })
        updated["updated_at"] = timestamp
        validate_monitor_state(updated)

        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(json.dumps(updated, ensure_ascii=False, indent=2) + "\\n")
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, path)
            temporary_path = None
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass

        return load_monitor_state(path)
    except MonitorStateError:
        raise
    except (OSError, TypeError, ValueError) as error:
        raise MonitorStateError("Unable to persist SerpApi quota pause safely.") from error
