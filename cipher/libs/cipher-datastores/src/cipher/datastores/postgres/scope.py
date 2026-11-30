"""Which datasets this request may read and write, applied to every Postgres transaction it opens.

`restrict_to(...)` scopes the current request (a non-admin's datasets); `None` lifts it (admins).
Sessions made with `scoped(session)` start each transaction as `cipher_member` with the scope set,
so row-level security (`tables/access.py`) hides what the user can't see. Nothing restricted --
pipelines, admins, startup tasks -- runs as the owning role.
"""

from contextvars import ContextVar
from dataclasses import dataclass

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.tables.access import MEMBER_ROLE, MEMBER_SCOPE_SETTING, SCOPE_SETTING


@dataclass(frozen=True)
class Scope:
    """Datasets a request can read (its memberships plus open datasets) and write (memberships)."""

    readable: frozenset[str]
    writable: frozenset[str]


_scope: ContextVar[Scope | None] = ContextVar("cipher_dataset_scope", default=None)


def restrict_to(scope: Scope | None) -> None:
    """Scope this request's later transactions (`None`: unrestricted)."""
    _scope.set(scope)


def current_scope() -> Scope | None:
    """What this request is restricted to, or `None` when it isn't."""
    return _scope.get()


def _array(dataset_ids: frozenset[str]) -> str:
    return "{" + ",".join(f'"{dataset_id}"' for dataset_id in sorted(dataset_ids)) + "}"


def _begin(session, transaction, connection) -> None:  # noqa: ANN001
    scope = _scope.get()
    if scope is None:
        return
    connection.exec_driver_sql(f"SET LOCAL ROLE {MEMBER_ROLE}")
    connection.execute(
        text("SELECT set_config(:read, :readable, true), set_config(:write, :writable, true)"),
        {
            "read": SCOPE_SETTING,
            "readable": _array(scope.readable),
            "write": MEMBER_SCOPE_SETTING,
            "writable": _array(scope.writable),
        },
    )


def scoped[S: AsyncSession](session: S) -> S:
    """This session with every transaction limited to the request's datasets."""
    event.listen(session.sync_session, "after_begin", _begin)
    return session
