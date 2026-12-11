"""Seed demo entities, mentions, and relationships into the `rag` dataset.

The extraction pipeline (pyselectors / GLiNER) is not wired up yet, so this
script hand-builds a small knowledge graph so the frontend entity UI has data:

  * finds real files in `rag` that have extracted text
  * scans that text for real email / phone / capitalized-name spans
  * creates Person / Organization / Location / Selector entities from those spans
  * creates mentions anchored at real char offsets, most resolved, a few left
    unresolved to populate the review queue
  * asserts typed relationships between the entities

Everything it creates is tagged `demo` + `entities-seed`. Re-run with
``--teardown`` to delete it all (ids are recorded in ``.entities_seed.json``).

Usage:
    uv run python scripts/seed_entities_demo.py
    uv run python scripts/seed_entities_demo.py --teardown
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

import httpx
from sqlalchemy import func, select

from cipher.api.deps.postgres import get_session
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable

API = "http://localhost:8000/api"
DATASET_NAME = "rag"
SEED_TAGS = ["demo", "entities-seed"]
STATE_PATH = Path(__file__).with_name(".entities_seed.json")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?\d[\d ().-]{8,}\d")
NAME_RE = re.compile(r"\b([A-Z][a-z]{2,}) ([A-Z][a-z]{2,})\b")


def _norm_phone(raw: str) -> str:
    return "+" + re.sub(r"\D", "", raw)


async def _pick_files(limit: int = 6) -> tuple[list[dict], str]:
    """Return ([{file_id, display_name, text_id, content}], dataset_id) for files that have text."""
    from cipher.datastores.postgres.tables.dataset import DatasetTable

    async with get_session() as session:
        dataset_id = (
            await session.execute(select(DatasetTable.id).where(DatasetTable.name == DATASET_NAME))
        ).scalar_one()

        rows = (
            await session.execute(
                select(
                    FileTable.id,
                    FileTable.name,
                    ExtractedTextTable.id,
                    ExtractedTextTable.content,
                )
                .join(ExtractedTextTable, ExtractedTextTable.file_id == FileTable.id)
                .where(
                    FileTable.dataset_id == dataset_id,
                    func.length(ExtractedTextTable.content) > 400,
                )
                .limit(limit * 4)
            )
        ).all()

    out: list[dict] = []
    for file_id, name, text_id, content in rows:
        if EMAIL_RE.search(content) or PHONE_RE.search(content) or NAME_RE.search(content):
            out.append({"file_id": file_id, "display_name": name, "text_id": text_id, "content": content})
        if len(out) >= limit:
            break
    return out, str(dataset_id)


def _spans(content: str) -> dict:
    """First real email / phone / two capitalized-name spans in the text."""
    found: dict = {"names": []}
    if m := EMAIL_RE.search(content):
        found["email"] = (m.group(0), m.start(), m.end())
    if m := PHONE_RE.search(content):
        raw = m.group(0).strip()
        found["phone"] = (raw, content.index(raw), content.index(raw) + len(raw))
    for m in NAME_RE.finditer(content):
        found["names"].append((m.group(0), m.start(), m.end()))
        if len(found["names"]) >= 3:
            break
    return found


async def _seed() -> None:
    files, dataset_id = await _pick_files()
    if not files:
        raise SystemExit("No files with extractable text + entity-like spans found in `rag`.")

    state: dict = {"dataset_id": dataset_id, "entities": [], "mentions": [], "relationships": []}

    async with httpx.AsyncClient(base_url=API, timeout=30) as client:

        async def make_entity(entity_type: str, display_name: str, **extra) -> str:
            body = {
                "datasetId": dataset_id,
                "entityType": entity_type,
                "displayName": display_name,
                "tags": SEED_TAGS,
                "source": "manual",
                **extra,
            }
            r = await client.post("/entities", json=body)
            r.raise_for_status()
            eid = r.json()["id"]
            state["entities"].append(eid)
            return eid

        async def patch_detail(entity_id: str, detail: dict) -> None:
            r = await client.patch(f"/entities/{entity_id}/detail", json=detail)
            r.raise_for_status()

        async def make_mention(
            *,
            file_id: str,
            text_id: str,
            surface: str,
            start: int,
            end: int,
            entity_id: str | None,
            entity_type: str,
            selector_type: str | None = None,
        ) -> str:
            content = next(f["content"] for f in files if f["file_id"] == file_id)
            body = {
                "datasetId": dataset_id,
                "entityId": entity_id,
                "mentionedType": "extracted_text",
                "mentionedId": text_id,
                "fileId": file_id,
                "surfaceText": surface,
                "entityType": entity_type,
                "selectorType": selector_type,
                "startOffset": start,
                "endOffset": end,
                "context": content[max(0, start - 80) : end + 80],
                "extractor": "manual",
            }
            r = await client.post("/mentions", json=body)
            r.raise_for_status()
            mid = r.json()["id"]
            state["mentions"].append(mid)
            return mid

        async def relate(src: str, dst: str, rel_type: str) -> None:
            body = {
                "datasetId": dataset_id,
                "srcEntityId": src,
                "dstEntityId": dst,
                "relationshipType": rel_type,
                "source": "manual",
            }
            r = await client.post(f"/entities/{src}/relationships", json=body)
            r.raise_for_status()
            state["relationships"].append(r.json()["id"])

        # --- build one connected cluster from the first file, extra mentions from the rest
        primary = files[0]
        s = _spans(primary["content"])

        org_id = await make_entity("organization", "Meridian Logistics Group")
        await patch_detail(org_id, {"legalName": "Meridian Logistics Group Ltd", "orgType": "company", "country": "US"})

        loc_id = await make_entity("location", "Rotterdam")
        await patch_detail(
            loc_id, {"addressText": "Rotterdam, Netherlands", "latitude": 51.9244, "longitude": 4.4777, "country": "NL"}
        )

        people: list[str] = []
        for i, (surface, start, end) in enumerate(s["names"][:2]):
            pid = await make_entity("person", surface, isVerified=(i == 0))
            people.append(pid)
            await make_mention(
                file_id=primary["file_id"],
                text_id=primary["text_id"],
                surface=surface,
                start=start,
                end=end,
                entity_id=pid,
                entity_type="person",
            )

        selectors: list[str] = []
        if "email" in s:
            raw, start, end = s["email"]
            eid = await make_entity("selector", raw.lower())
            await patch_detail(eid, {"selectorKind": "email", "rawValue": raw, "normalizedValue": raw.lower()})
            selectors.append(("email", eid))
            await make_mention(
                file_id=primary["file_id"],
                text_id=primary["text_id"],
                surface=raw,
                start=start,
                end=end,
                entity_id=eid,
                entity_type="selector",
                selector_type="email",
            )
        if "phone" in s:
            raw, start, end = s["phone"]
            norm = _norm_phone(raw)
            pid = await make_entity("selector", norm)
            await patch_detail(pid, {"selectorKind": "phone", "rawValue": raw, "normalizedValue": norm})
            selectors.append(("phone", pid))
            await make_mention(
                file_id=primary["file_id"],
                text_id=primary["text_id"],
                surface=raw,
                start=start,
                end=end,
                entity_id=pid,
                entity_type="selector",
                selector_type="phone",
            )

        # relationships
        if people:
            await relate(people[0], org_id, "member_of")
            for _kind, sid in selectors:
                await relate(people[0], sid, "has_selector")
        if len(people) > 1:
            await relate(people[0], people[1], "associate_of")
        await relate(org_id, loc_id, "located_in")
        if len(selectors) == 2:
            await relate(selectors[0][1], selectors[1][1], "communicates_with")

        # unresolved mentions from the other files -> review queue
        for f in files[1:4]:
            fs = _spans(f["content"])
            for surface, start, end in fs["names"][:2]:
                await make_mention(
                    file_id=f["file_id"],
                    text_id=f["text_id"],
                    surface=surface,
                    start=start,
                    end=end,
                    entity_id=None,
                    entity_type="person",
                )

    STATE_PATH.write_text(json.dumps(state, indent=2))
    print(
        f"Seeded {len(state['entities'])} entities, {len(state['mentions'])} mentions, "
        f"{len(state['relationships'])} relationships into dataset {dataset_id}."
    )
    print(f"State written to {STATE_PATH}")
    if state["entities"]:
        print(f"Try: GET {API}/entities?datasetId={dataset_id}&entityType=person")
        print(f"     GET {API}/entities/{state['entities'][0]}/profile")


async def _teardown() -> None:
    if not STATE_PATH.exists():
        raise SystemExit(f"No {STATE_PATH} -- nothing to tear down.")
    state = json.loads(STATE_PATH.read_text())
    async with httpx.AsyncClient(base_url=API, timeout=30) as client:
        for mid in state.get("mentions", []):
            await client.delete(f"/mentions/{mid}")
        for eid in state.get("entities", []):
            await client.delete(f"/entities/{eid}")  # relationships cascade
    STATE_PATH.unlink()
    print(f"Removed {len(state.get('entities', []))} entities and {len(state.get('mentions', []))} mentions.")


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--teardown", action="store_true", help="Delete previously seeded data")
    args = parser.parse_args()
    asyncio.run(_teardown() if args.teardown else _seed())


if __name__ == "__main__":
    main()
