from sqlalchemy.orm import DeclarativeBase

from cipher.datastores.postgres.tables.access import install_access
from cipher.datastores.postgres.tables.changes import install_touch_triggers


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""

    pass


install_touch_triggers(Base.metadata)
install_access(Base.metadata)
