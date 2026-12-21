from typing import Any
from uuid import uuid4

from sqlalchemy import and_, delete, false, func, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.location import LocationRepository
from cipher.datastores.postgres.geo import geojson_to_geom, geom_to_geojson, point_to_geom, representative_point
from cipher.datastores.postgres.shared_rows import delete_or_detach
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.image import ImageTable
from cipher.datastores.postgres.tables.location import FILE_SOURCE_UNIQUE_WHERE, LocationTable
from cipher.datastores.postgres.utils import engine_of, strip_null_bytes
from cipher.schemas.graph.location import Location, LocationCreate, LocationPart, LocationQuery, LocationUpdate
from cipher.schemas.graph.ontology import LocationSource

_UPSERT_KEYS = (
    "latitude",
    "longitude",
    "altitude",
    "geom",
    "geohash",
    "precision_m",
    "bearing",
    "pitch",
    "velocity",
    "velocity_accuracy",
    "horizontal_accuracy",
    "vertical_accuracy",
    "name",
    "date_recorded",
    "duration_seconds",
    "attributes",
    "selector_type",
    "selector_value",
)

# What a child location takes from its parent when it doesn't say otherwise.
_INHERITED = ("file_id", "dataset_ids", "source", "selector_type", "selector_value")


# A gazetteer place (a city/country centroid behind a place entity) is reference
# data, not an observed coordinate: no file, and kept off the map.
IS_GAZETTEER_PLACE = and_(LocationTable.source == LocationSource.NAME_MENTION, LocationTable.file_id.is_(None))
_IS_OBSERVED_POINT = and_(~IS_GAZETTEER_PLACE, LocationTable.geom.is_not(None))


def _query_filters(query: LocationQuery) -> list[Any]:
    """WHERE clauses for a map query: observed locations only, top level unless `parent_id` asks for parts."""
    where = [_IS_OBSERVED_POINT]
    if query.parent_id is not None:
        where.append(LocationTable.parent_id == query.parent_id)
    else:
        where.append(LocationTable.parent_id.is_(None))
    if query.selectors is not None:
        keys = [(s.selector_type.name, s.selector_value) for s in query.selectors]
        where.append(tuple_(LocationTable.selector_type, LocationTable.selector_value).in_(keys) if keys else false())
    if query.bbox is not None:
        west, south, east, north = query.bbox
        where.append(func.ST_Intersects(LocationTable.geom, func.ST_MakeEnvelope(west, south, east, north, 4326)))
    if query.dataset_ids:
        where.append(LocationTable.dataset_ids.overlap(query.dataset_ids))
    if query.sources:
        where.append(LocationTable.source.in_(query.sources))
    if query.categories:
        where.append(LocationTable.category.in_(query.categories))
    if query.date_from is not None:
        where.append(LocationTable.date_recorded >= query.date_from)
    if query.date_to is not None:
        where.append(LocationTable.date_recorded <= query.date_to)
    return where


def with_shape(values: dict[str, Any]) -> dict[str, Any]:
    """Set `geom` from `geo_json` (deriving latitude/longitude/altitude from it) or else from lat/lon."""
    geo_json = values.pop("geo_json", None)
    if geo_json is not None:
        values["geom"] = geojson_to_geom(geo_json)
        values["latitude"], values["longitude"], altitude = representative_point(geo_json)
        if altitude is not None and values.get("altitude") is None:
            values["altitude"] = altitude
    elif values.get("latitude") is not None and values.get("longitude") is not None:
        values["geom"] = point_to_geom(latitude=values["latitude"], longitude=values["longitude"])
    return values


def _row_values(payload: LocationPart) -> dict[str, Any]:
    """A location or part -> column dict (children left out), resolving `geo_json`/lat-lon into a `geom`."""
    values = strip_null_bytes(payload.model_dump(by_alias=False, exclude={"children"}))
    values["id"] = str(uuid4())
    return with_shape(values)


def _child_rows(*, parent: dict[str, Any], children: list[LocationPart]) -> list[dict[str, Any]]:
    """Column dicts for `children` (and theirs) in order, inheriting provenance the child leaves unset."""
    rows = []
    for index, child in enumerate(children):
        values = _row_values(child)
        values["parent_id"] = parent["id"]
        values["sequence"] = child.sequence if child.sequence is not None else index
        for key in _INHERITED:
            if key not in child.model_fields_set:
                values[key] = parent[key]
        rows += [values, *_child_rows(parent=values, children=child.children)]
    return rows


def _tree_rows(payload: LocationCreate) -> list[dict[str, Any]]:
    """A location and all its parts as column dicts, parent first."""
    values = _row_values(payload)
    return [values, *_child_rows(parent=values, children=payload.children)]


def location_from_row(row: LocationTable) -> Location:
    """A location row as the schema, its geometry as GeoJSON."""
    data = {c.name: getattr(row, c.name) for c in row.__table__.columns}
    geom = data.pop("geom", None)
    data["geo_json"] = geom_to_geojson(geom).model_dump(mode="json") if geom is not None else None
    return Location.model_validate(data)


class PostgresLocationRepository(LocationRepository):
    """Postgres datastore for geolocated points."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_table(self):
        """Create the location table using SQLAlchemy metadata."""
        async with engine_of(self.session).begin() as conn:
            await conn.run_sync(LocationTable.metadata.create_all)

    async def get_count(self) -> int:
        """Total number of location rows."""
        result = await self.session.execute(select(func.count(LocationTable.id)))
        return result.scalar_one()

    async def add_location(self, payload: LocationCreate) -> Location:
        """Insert a location and its parts (`children`)."""
        rows = [LocationTable(**values) for values in _tree_rows(payload)]
        self.session.add_all(rows)
        await self.session.commit()
        await self.session.refresh(rows[0])
        return location_from_row(rows[0])

    async def replace_file_locations(self, *, file_id: str, source: str, rows: list[LocationCreate]) -> int:
        """Delete a file's locations for one `source` and re-insert `rows` (many per file, with their parts).

        Unlike `upsert_file_locations` (one location per file per source), this
        supports a document that mentions several coordinates. Idempotent per
        `(file_id, source)`. Does not commit.
        """
        await self.session.execute(
            delete(LocationTable).where(LocationTable.file_id == file_id, LocationTable.source == source)
        )
        payloads = [values for r in rows for values in _tree_rows(r)]
        if payloads:
            self.session.add_all(LocationTable(**p) for p in payloads)
        return len(payloads)

    async def upsert_file_locations(self, rows: list[LocationCreate]) -> int:
        """Insert locations keyed by their source file, updating on `(file_id, source)`.

        Idempotent: re-running an extractor over the same files refreshes the
        shape rather than creating a duplicate; a location's parts are replaced.
        """
        # One row per (file_id, source): a conflict-target key repeated in a
        # single INSERT ... ON CONFLICT is rejected by Postgres.
        deduped = {(r.file_id, r.source): r for r in rows if r.file_id is not None}
        if not deduped:
            return 0
        payloads = {key: _row_values(r) for key, r in deduped.items()}
        stmt = pg_insert(LocationTable).values(list(payloads.values()))
        stmt = stmt.on_conflict_do_update(
            index_elements=["file_id", "source"],
            index_where=text(FILE_SOURCE_UNIQUE_WHERE),
            set_={k: getattr(stmt.excluded, k) for k in _UPSERT_KEYS},
        ).returning(LocationTable.id, LocationTable.file_id, LocationTable.source)
        stored_ids = {(file_id, source): id_ for id_, file_id, source in (await self.session.execute(stmt)).all()}
        await self.session.execute(delete(LocationTable).where(LocationTable.parent_id.in_(stored_ids.values())))
        children = [
            values
            for key, row in deduped.items()
            for values in _child_rows(parent={**payloads[key], "id": stored_ids[key]}, children=row.children)
        ]
        if children:
            self.session.add_all(LocationTable(**values) for values in children)
        await self.session.commit()
        return len(deduped)

    async def query_locations(self, query: LocationQuery) -> list[Location]:
        """Observed locations matching the viewer's filters (gazetteer places excluded).

        Top-level locations newest first, or with `parent_id` that location's parts in sequence.
        """
        if query.parent_id is not None:
            order = (LocationTable.sequence.nullslast(), LocationTable.date_recorded.nullslast(), LocationTable.id)
        else:
            order = (LocationTable.date_recorded.desc().nullslast(), LocationTable.id)
        stmt = (
            select(LocationTable)
            .where(*_query_filters(query))
            .order_by(*order)
            .offset((query.page - 1) * query.limit)
            .limit(query.limit)
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        return [location_from_row(row) for row in rows]

    async def count_locations(self, query: LocationQuery) -> int:
        """How many locations `query_locations` would page through."""
        return (await self.session.execute(select(func.count()).where(*_query_filters(query)))).scalar_one()

    async def get_categories(self) -> list[str]:
        """Distinct categories present among observed points, most common first."""
        stmt = (
            select(LocationTable.category)
            .where(LocationTable.category.is_not(None), _IS_OBSERVED_POINT)
            .group_by(LocationTable.category)
            .order_by(func.count().desc(), LocationTable.category.collate("C"))
        )
        return [category for category in (await self.session.execute(stmt)).scalars() if category is not None]

    async def image_ids_for_files(self, file_ids: list[str]) -> dict[str, str]:
        """Map file_id -> image content id (sha256) for files that are images.

        Lets the map link a point back to the image viewer without storing a
        redundant image id on the location row.
        """
        wanted = {fid for fid in file_ids if fid}
        if not wanted:
            return {}
        rows = (
            await self.session.execute(
                select(FileTable.id, FileTable.sha256)
                .join(ImageTable, ImageTable.id == FileTable.sha256)
                .where(FileTable.id.in_(wanted))
            )
        ).all()
        return {file_id: sha256 for file_id, sha256 in rows}

    async def get_location(self, location_id: str) -> Location | None:
        """Fetch one location by id."""
        row = (
            await self.session.execute(select(LocationTable).where(LocationTable.id == location_id))
        ).scalar_one_or_none()
        return location_from_row(row) if row else None

    async def update_location(self, location_id: str, data: LocationUpdate) -> Location | None:
        """Patch a location row."""
        patch = with_shape(strip_null_bytes(data.model_dump(exclude_unset=True, by_alias=False)))
        if patch:
            await self.session.execute(update(LocationTable).where(LocationTable.id == location_id).values(**patch))
            await self.session.commit()
        return await self.get_location(location_id)

    async def delete_location(self, location_id: str) -> bool:
        """Delete a location row (`delete_or_detach` when shared)."""
        removed = await delete_or_detach(self.session, LocationTable, LocationTable.id == location_id)
        await self.session.commit()
        return bool(removed)

    async def find_by_name(self, name: str, *, dataset_id: str | None = None) -> Location | None:
        """Exact (case-insensitive) match on a named location in the dataset or the gazetteer; prefers the gazetteer.

        Used by `resolve-event-links` to attach an `event_place` to a place that
        is already on the map. No geocoding -- a miss just leaves `raw_text`.
        """
        needle = name.strip().lower()
        if not needle:
            return None
        where = [func.lower(LocationTable.name) == needle]
        if dataset_id is not None:
            where.append(LocationTable.dataset_ids.contains([dataset_id]) | IS_GAZETTEER_PLACE)
        row = (
            await self.session.execute(select(LocationTable).where(*where).order_by(IS_GAZETTEER_PLACE.desc()).limit(1))
        ).scalar_one_or_none()
        return location_from_row(row) if row else None
