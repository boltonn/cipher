"""The session class API requests use: every read sees what the request already wrote."""

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session


class RequestSession(Session):
    """A session that always re-reads rows from the database, even ones it already loaded.

    Why: a request's repositories share one session, and SQLAlchemy keeps each row it loads. When one repository
    then changes that row with an SQL UPDATE, a plain session would hand the next repository the old copy.
    """

    def get(self, entity: Any, ident: Any, **kwargs: Any) -> Any:
        """`Session.get`, always from the database (after sending what is pending)."""
        self.flush()
        kwargs["populate_existing"] = True
        return super().get(entity, ident, **kwargs)


@event.listens_for(RequestSession, "do_orm_execute")
def _reread(state: ORMExecuteState) -> None:
    if state.is_select and not state.is_column_load and not state.is_relationship_load:
        state.update_execution_options(populate_existing=True)
