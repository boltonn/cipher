"""Location reads the API serves (the map), independent of the backend that stores them.

Recording, correcting and deleting points stay on the Postgres class. See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.location import Location, LocationQuery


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
