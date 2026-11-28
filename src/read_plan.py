import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys


class PlanError(ValueError):
    """An input error whose message is safe to show without plan values."""


@dataclass(frozen=True)
class ResourceChange:
    """Summary metadata only; attribute values and sensitivity masks are omitted."""

    address: str
    resource_type: str | None
    actions: tuple[str, ...]

    @property
    def requires_review(self) -> bool:
        return "delete" in self.actions

    @property
    def change_type(self) -> str:
        """Classify actions without interpreting their configuration as safe."""
        if self.requires_review:
            return "replacement" if "create" in self.actions else "deletion"
        if len(self.actions) == 1:
            return {
                "create": "creation",
                "update": "modification",
                "no-op": "no-op",
                "read": "read",
            }.get(self.actions[0], "other")
        return "other"


def _is_summary_text(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and all(character.isprintable() for character in value)
    )


def parse_plan(plan: object) -> list[ResourceChange]:
    """Validate all summary metadata before returning resources in plan order.

    before/after values and unknown/sensitive masks are deliberately not examined.
    No configuration risk or safety conclusion can be drawn from this summary.
    """
    if not isinstance(plan, dict):
        raise PlanError("Plan must be a JSON object.")

    if "format_version" in plan:
        version = plan["format_version"]
        if not isinstance(version, str) or not re.fullmatch(r"1\.[0-9]+", version):
            raise PlanError("Unsupported format_version; expected a 1.x plan format.")

    for flag in ("errored", "complete"):
        if flag in plan and not isinstance(plan[flag], bool):
            raise PlanError(f"{flag} must be a boolean.")
    if plan.get("errored") is True:
        raise PlanError("Terraform reported a planning error; generate a successful plan.")
    if plan.get("complete") is False:
        raise PlanError("Plan is incomplete; generate a complete plan for review.")

    deferred = plan.get("deferred_changes", [])
    if not isinstance(deferred, list):
        raise PlanError("deferred_changes must be a list.")
    if deferred:
        raise PlanError("Plan contains deferred changes; a complete review is unavailable.")

    if "resource_changes" in plan:
        resource_changes = plan["resource_changes"]
    elif isinstance(plan.get("planned_values"), dict):
        # Terraform can omit resource_changes when there are no resource changes.
        resource_changes = []
    else:
        raise PlanError("Plan must contain resource_changes or a planned_values object.")
    if not isinstance(resource_changes, list):
        raise PlanError("resource_changes must be a list.")

    changes = []
    for index, resource in enumerate(resource_changes):
        location = f"resource_changes[{index}]"
        if not isinstance(resource, dict):
            raise PlanError(f"{location} must be an object.")
        address = resource.get("address")
        if not _is_summary_text(address):
            raise PlanError(f"{location}.address must be a non-empty printable string.")

        resource_type = resource.get("type")
        if "type" in resource and not _is_summary_text(resource_type):
            raise PlanError(f"{location}.type must be a non-empty printable string.")

        change = resource.get("change")
        if not isinstance(change, dict):
            raise PlanError(f"{location}.change must be an object.")
        actions = change.get("actions")
        if (
            not isinstance(actions, list)
            or not actions
            or any(
                not isinstance(action, str)
                or not re.fullmatch(r"[a-z][a-z-]*", action)
                for action in actions
            )
        ):
            raise PlanError(
                f"{location}.change.actions must be a non-empty list of "
                "lowercase action names."
            )
        # Missing types in the original synthetic fixtures remain unspecified.
        changes.append(ResourceChange(address, resource_type, tuple(actions)))
    return changes


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise PlanError("JSON objects must not contain duplicate fields.")
        result[key] = value
    return result


def _reject_nonfinite_number(value: str) -> None:
    raise PlanError("Plan JSON must not contain non-finite numbers.")


def load_plan_document(plan_path: Path) -> object:
    """Decode a plan locally; callers must validate it before using its values."""
    try:
        plan = json.loads(
            plan_path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_nonfinite_number,
        )
    except OSError as error:
        raise PlanError("Cannot read plan file; check its path and permissions.") from error
    except UnicodeError as error:
        raise PlanError("Plan file must contain UTF-8 encoded JSON.") from error
    except json.JSONDecodeError as error:
        raise PlanError(
            f"Invalid JSON at line {error.lineno}, column {error.colno}."
        ) from error
    except RecursionError as error:
        raise PlanError("Plan JSON is nested too deeply.") from error
    return plan


def load_plan(plan_path: Path) -> list[ResourceChange]:
    return parse_plan(load_plan_document(plan_path))


def format_change(resource: ResourceChange) -> str:
    summary = f"{resource.address}: {' -> '.join(resource.actions)}"
    if resource.requires_review:
        summary += " [Review required]"
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize Terraform plan resource actions.")
    parser.add_argument("plan_file", type=Path)
    args = parser.parse_args(argv)
    try:
        changes = load_plan(args.plan_file)
    except PlanError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    for resource in changes:
        print(format_change(resource))
    return 0


if __name__ == "__main__":
    sys.exit(main())
