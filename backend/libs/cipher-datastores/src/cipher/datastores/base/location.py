"""Location reads and writes the API uses (the map), independent of the backend that stores them.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.location import Location, LocationQuery, LocationUpdate


class LocationRepository(ABC):
    """Geolocated points: the map's filters, categories and point lookups."""

    @abstractmethod
    async def get_location(self, location_id: str) -> Location | None:
        """A location by id."""

    @abstractmethod
    async def query_locations(self, query: LocationQuery) -> list[Location]:
        """Observed points (gazetteer places excluded) in a box, datasets, sources, categories and dates, newest first."""

    @abstractmethod
    async def count_locations(self, query: LocationQuery) -> int:
        """How many locations `query_locations` would page through."""

    @abstractmethod
    async def get_categories(self) -> list[str]:
        """Categories among observed points, most common first."""

    @abstractmethod
    async def image_ids_for_files(self, file_ids: list[str]) -> dict[str, str]:
        """File id -> image id (sha256) for the files that are images."""

    @abstractmethod
    async def update_location(self, location_id: str, data: LocationUpdate) -> Location | None:
        """Patch a location row."""

    @abstractmethod
    async def delete_location(self, location_id: str) -> bool:
        """Delete a location row (`delete_or_detach` when shared)."""
