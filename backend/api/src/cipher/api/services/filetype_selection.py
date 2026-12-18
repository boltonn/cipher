"""Check the files a requested text step reads against the filetyper's registry, so a typo fails at request time."""

import json
from collections.abc import Iterable
from functools import cache
from typing import Any

from fastapi import HTTPException, status
from filetyper.models.magic import DEFAULT_REGISTRY_PATH

from cipher.schemas.ingestion.dataset_request import TextStepParams
from cipher.schemas.ingestion.run_plan import step_params


@cache
def registry_groups() -> dict[str, str]:
    """Every filetype the filetyper names, and its filetype group."""
    return {entry["name"]: entry["group"] for entry in json.loads(DEFAULT_REGISTRY_PATH.read_text())}


def check_filetype_selections(steps: Iterable[tuple[str, dict[str, Any]]]) -> None:
    """Refuse a text step whose groups or filetypes are unknown, or that includes or excludes a filetype to no effect.

    Args:
        steps: `(step_type, parameters)` of each requested step, parameters already validated.

    Raises:
        HTTPException: 422 naming the step and the problem.
    """
    group_of = registry_groups()
    groups = set(group_of.values())
    for step_type, parameters in steps:
        params = step_params(step_type, parameters)
        if not isinstance(params, TextStepParams):
            continue
        selection = params.selection()
        try:
            unknown = [group for group in selection.filetype_groups if group not in groups]
            unknown += selection.check(group_of)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"{step_type}: {exc}"
            ) from exc
        if unknown:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{step_type}: unknown filetype group or filetype: {', '.join(unknown)}",
            )
