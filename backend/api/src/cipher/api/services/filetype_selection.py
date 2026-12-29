"""Check the files a requested step reads against the filetyper's registry, so a typo fails at request time."""

import json
from collections.abc import Iterable
from functools import cache, partial
from typing import Any

from fastapi import HTTPException, status
from filetyper.models.magic import DEFAULT_REGISTRY_PATH

from cipher.schemas.ingestion.dataset_request import FiletypeParams, TextStepParams
from cipher.schemas.ingestion.enrichment import READABLE_FILES, EnrichmentType, FiletypeSelection
from cipher.schemas.ingestion.file import Filetype
from cipher.schemas.ingestion.run_plan import step_params


@cache
def registry_filetypes() -> list[Filetype]:
    """Every filetype the filetyper can name, by group and name."""
    entries = json.loads(DEFAULT_REGISTRY_PATH.read_text())
    return sorted(
        (
            Filetype(
                filetype=entry["name"],
                filetype_group=entry["group"],
                mime_type=entry.get("mime_type"),
                extensions=entry.get("extensions") or [],
            )
            for entry in entries
        ),
        key=lambda it: (it.filetype_group, it.filetype),
    )


@cache
def registry_groups() -> dict[str, str]:
    """Every filetype the filetyper names, and its filetype group."""
    return {entry.filetype: entry.filetype_group for entry in registry_filetypes()}


def check_filetype_selections(
    steps: Iterable[tuple[str, dict[str, Any]]], *, plan_selection: FiletypeSelection | None = None
) -> None:
    """Refuse unknown groups and filetypes, ones a step can't read, and ones included or excluded to no effect.

    Args:
        steps: `(step_type, parameters)` of each requested step, parameters already validated.
        plan_selection: The files the whole plan is limited to.

    Raises:
        HTTPException: 422 naming the step and the problem.
    """
    group_of = registry_groups()
    groups = set(group_of.values())

    def unknown_in(selection: FiletypeSelection) -> list[str]:
        return [group for group in selection.filetype_groups if group not in groups] + selection.check(group_of)

    def unknown_to(step_type: str, parameters: dict[str, Any]) -> list[str]:
        params = step_params(step_type, parameters)
        if isinstance(params, TextStepParams):
            return unknown_in(params.selection())
        if isinstance(params, FiletypeParams):
            readable = READABLE_FILES[EnrichmentType(step_type)]
            return readable.check_reads([*params.filetypes, *params.exclude_filetypes], group_of=group_of)
        return []

    checks = [(step_type, partial(unknown_to, step_type, parameters)) for step_type, parameters in steps]
    if plan_selection:
        checks.append(("filetype_selection", partial(unknown_in, plan_selection)))
    for name, unknown_names in checks:
        try:
            unknown = unknown_names()
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"{name}: {exc}") from exc
        if unknown:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{name}: unknown filetype group or filetype: {', '.join(unknown)}",
            )
