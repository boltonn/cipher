import re
import unicodedata
from collections.abc import Iterable, Iterator
from typing import Any, cast

import asyncpg
from sqlalchemy import ColumnElement, CursorResult, Result, String, any_, literal, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession
from sqlalchemy.orm import QueryableAttribute

from cipher.datastores.postgres.tables.base import Base
from cipher.names import strip_copy_marker
from cipher.schemas._base.exceptions import EntityNotFoundError

_WS_RE = re.compile(r"\s+")
_QUOTES = "'\"`\u2018\u2019\u201a\u201c\u201d\u201e\u00ab\u00bb\u2039\u203a"
_POSSESSIVE_RE = re.compile(r"(?<=[\w.])['\u2019\u02bc][sS]$")
# Name-key folding: one apostrophe glyph; punctuation, dashes and brackets are word breaks
_APOSTROPHES = str.maketrans(dict.fromkeys("`\u2018\u2019\u02bc\u2032", "'"))
_BREAK_RE = re.compile(
    r"[\s.,;:|/\\()\[\]{}<>\"\u201a\u201c\u201d\u201e\u00ab\u00bb\u2039\u203a!?*_~\u2022\u00b7\u2010-\u2015\u2212\u2043-]+"
)
_KEY_POSSESSIVE_RE = re.compile(r"(?<=\w) ?'s$")  # after breaks, `Inc.'s` reads `inc 's`
_INNER_POSSESSIVE_RE = re.compile(r"(?<=\w)'s(?= )")  # `men's soccer` = `mens soccer`
# Short forms written for a whole word (after breaks, so `Univ.` reads `univ`)
_ABBREVIATIONS = {
    "univ": "university",
    "intl": "international",
    "assn": "association",
    "assoc": "association",
    "dept": "department",
    "natl": "national",
}
_AMPERSAND_RE = re.compile(r"\s*&\s*")
_INITIALS_RE = re.compile(r"\b(?:[^\W\d_] ){1,}[^\W\d_]\b")
# variation selectors, Khmer inherent vowels, Hangul fillers: letter-class but invisible
_INVISIBLE_RE = re.compile("[\ufe00-\ufe0f\U000e0100-\U000e01ef\u17b4\u17b5\u115f\u1160\u3164\uffa0]")
# invisible format/control/private-use chars (spam obfuscation) and symbols like ® ™ ⚽
_DROPPED_CATEGORIES = frozenset({"Cf", "Cc", "Cn", "Co", "Cs", "So", "Sk"})
# Words around a name that never tell two things apart. Short forms that are also name parts
# (`co`, `sa`, `ag`, `as`) are left alone.
_LEGAL_SUFFIXES = frozenset(
    {"inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "plc", "gmbh", "llp"}
)
_LEGAL_PREFIXES = frozenset({"the", "ооо", "оао", "зао", "пао", "тов", "mr", "mrs", "ms", "miss", "dr", "prof"})
_MAILBOX_SUFFIXES = (("no", "reply"), ("noreply",), ("do", "not", "reply"), ("donotreply",))
# A trailing word naming what kind of group it is, which a name is written with or without
_GROUP_SUFFIXES = frozenset({"team"})


def _reading_order(value: str) -> str:
    """`Lindqvist, Peter` -> `Peter Lindqvist` -- a person written surname first.

    Only `Surname, Given [Middle]` shapes: one comma, short sides, no legal form or state
    code after it (`Roku, Inc`, `Newark, NJ` stay as written).
    """
    if value.count(",") != 1:
        return value
    left, right = (part.strip() for part in value.split(","))
    left_words, right_words = left.split(), right.split()
    if not (1 <= len(left_words) <= 2 and 1 <= len(right_words) <= 2):
        return value
    state_code = len(right_words) == 1 and right.isupper() and len(right) <= 3
    if state_code or right.casefold().strip(".") in _LEGAL_SUFFIXES:
        return value
    return f"{right} {left}"


def _drop_affixes(words: str) -> str:
    """`the paypal inc` -> `paypal`, `corvana no reply` -> `corvana`; never down to nothing."""
    tokens = words.split(" ")
    changed = True
    while changed:
        changed = False
        for suffix in _MAILBOX_SUFFIXES:
            if len(tokens) > len(suffix) and tuple(tokens[-len(suffix) :]) == suffix:
                tokens, changed = tokens[: -len(suffix)], True
        if len(tokens) > 1 and (tokens[-1] in _LEGAL_SUFFIXES or tokens[-1] in _GROUP_SUFFIXES):
            tokens, changed = tokens[:-1], True
        if len(tokens) > 1 and tokens[0] in _LEGAL_PREFIXES:
            tokens, changed = tokens[1:], True
    return " ".join(tokens)


def normalize_name(value: str) -> str:
    """Fold a name into its name-group key, so spellings that differ only in formatting group together.

    Accents are removed (NFKD, combining marks dropped) and the result casefolded;
    non-Latin scripts (Cyrillic, Han) are otherwise left intact -- fuzzy matching
    there relies on the name embedding. On top of that, every difference seen not
    to matter in real data is folded away:

    * quotes and brackets anywhere, and a trailing possessive (`"Greg Wexley's"`)
    * punctuation and dash variants as word breaks (`Roku, Inc.`, `Asia-Pacific`, `7‐Eleven`, `Yahoo! Mail`)
    * spaced initials joined (`J. K. Rowling` = `J.K. Rowling` = `JK Rowling`)
    * apostrophe glyphs (`O’Reilly` = `O'Reilly`), spacing around `&`
    * invisible format characters and symbols (`Indigo® Mastercard®`, emoji)
    * a trailing legal form, mailbox label or `team`, and a leading `the` or title (`The PayPal, Inc.` =
      `PayPal`, `Corvana (no reply)` = `Corvana`, `Mr. Wexley` = `Wexley`, `Rovers Team` = `Rovers`)
    * a possessive inside the name (`Men's Soccer` = `Mens Soccer`) and common short forms
      (`Univ.` = `University`, `Intl` = `International`)
    * a person written surname first (`Lindqvist, Peter` = `Peter Lindqvist`)
    * a list or footnote counter glued on by extraction (`Greg Wexley(2` = `Greg Wexley`)

    The key is the resolution unit: everything sharing it is one name, whatever its type.
    """
    # whitespace first: a line break or tab is a word break, not a control character to drop
    spaced = strip_copy_marker(_WS_RE.sub(" ", value))
    decomposed = unicodedata.normalize("NFKD", _reading_order(_INVISIBLE_RE.sub("", spaced)).translate(_APOSTROPHES))
    kept = "".join(
        ch for ch in decomposed if not unicodedata.combining(ch) and unicodedata.category(ch) not in _DROPPED_CATEGORIES
    )
    folded = unicodedata.normalize("NFKC", kept).casefold()
    words = _AMPERSAND_RE.sub(" & ", _BREAK_RE.sub(" ", folded)).strip(" '")
    words = _INITIALS_RE.sub(lambda initials: initials.group().replace(" ", ""), words)
    words = _INNER_POSSESSIVE_RE.sub("s", _KEY_POSSESSIVE_RE.sub("", words).strip(" '"))
    words = _drop_affixes(" ".join(_ABBREVIATIONS.get(word, word) for word in words.split(" ")))
    return words or _WS_RE.sub(" ", value.casefold()).strip()


def trim_name_span(surface: str) -> tuple[int, int]:
    """`(start, end)` of `surface` without surrounding quotes/whitespace or a trailing possessive.

    Unlike `normalize_name` it keeps dots and brackets (`Acme Inc.`), so the trimmed span
    is still the name as written.
    """
    start, end = 0, len(surface)
    for _ in range(2):
        while start < end and (surface[start] in _QUOTES or surface[start].isspace()):
            start += 1
        while end > start and (surface[end - 1] in _QUOTES or surface[end - 1].isspace()):
            end -= 1
        if possessive := _POSSESSIVE_RE.search(surface, start, end):
            end = possessive.start()
    return (start, end) if start < end else (0, len(surface))


def strip_null_bytes(value: Any) -> Any:
    """Recursively strip NUL (0x00) bytes from strings, dicts, and lists.

    Postgres text/JSONB columns reject embedded NUL bytes outright, but
    extracted content (HTML emails, PDFs, legacy encodings) sometimes
    contains them -- this sanitizes a value tree before it reaches asyncpg.
    """
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {key: strip_null_bytes(item) for key, item in value.items()}
    if isinstance(value, list):
        return [strip_null_bytes(item) for item in value]
    return value


def contains_pattern(value: str) -> str:
    """An ILIKE pattern matching `value` anywhere, its wildcards and escape character taken literally."""
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def any_of(column: ColumnElement[Any] | QueryableAttribute[Any], values: Iterable[str]) -> ColumnElement[bool]:
    """`column = ANY(:values)` with one array parameter -- `in_()` binds one per value and asyncpg caps a query at 32767."""
    return column == any_(literal(list(values), type_=ARRAY(String)))


def row_batches(table: type[Base], rows: list[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    """`rows` in slices one multi-row INSERT into `table` can take: asyncpg caps a statement at 32767 parameters.

    Counts every column of the table, since column defaults (ids, timestamps) are bound per row too.
    """
    size = 32_767 // len(table.__table__.columns)
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


async def copy_insert(session: AsyncSession, table: type[Base], rows: list[dict[str, Any]]) -> int:
    """Insert `rows` into `table` with one COPY and one INSERT, in the session's transaction; returns rows written.

    A multi-row INSERT takes at most 32767 parameters (about 1,000 rows of a wide table), so a big batch is many
    statements, each firing the table's statement triggers and SQLAlchemy's per-row statement building. Here the
    rows are copied into a temporary table and moved over in one statement. Values are encoded as SQLAlchemy would
    (each column's own bind processor: enum names, JSON text) and columns missing from a row take their Python-side
    default, so the rows match an ORM `insert()`.
    """
    if not rows:
        return 0
    connection = await session.connection()
    dialect = connection.dialect
    columns = list(table.__table__.columns)
    encoders = [column.type.dialect_impl(dialect).bind_processor(dialect) for column in columns]
    records = []
    for row in rows:
        record = []
        for column, encode in zip(columns, encoders, strict=True):
            if column.key in row:
                value = row[column.key]
            elif column.default is not None and column.default.is_callable:
                value = column.default.arg(None)
            elif column.default is not None and column.default.is_scalar:
                value = column.default.arg
            else:
                value = None
            record.append(encode(value) if encode is not None and value is not None else value)
        records.append(tuple(record))
    staging = f"cipher_copy_{table.__tablename__}"
    names = ", ".join(f'"{column.name}"' for column in columns)
    driver = cast(asyncpg.Connection, (await connection.get_raw_connection()).driver_connection)
    await driver.execute(
        f'CREATE TEMP TABLE IF NOT EXISTS "{staging}" (LIKE "{table.__tablename__}") ON COMMIT DELETE ROWS'
    )
    await driver.copy_records_to_table(staging, records=records, columns=[column.name for column in columns])
    await driver.execute(f'INSERT INTO "{table.__tablename__}" ({names}) SELECT {names} FROM "{staging}"')
    await driver.execute(f'TRUNCATE "{staging}"')
    return len(records)


def affected_rows(result: Result[Any]) -> int:
    """Rows an UPDATE / DELETE / INSERT changed (`session.execute` types its result without `rowcount`)."""
    return cast(CursorResult[Any], result).rowcount or 0


def engine_of(session: AsyncSession) -> AsyncEngine:
    """The engine a session is bound to (sessions here are always bound to an engine, never a connection)."""
    return cast(AsyncEngine, session.bind)


def required[T](value: T | None, *, entity_name: str, identifier: str) -> T:
    """`value`, or `EntityNotFoundError` when a row the caller just wrote or selected is gone."""
    if value is None:
        raise EntityNotFoundError(entity_name, identifier)
    return value


async def wait_for_schema_setup(connection: AsyncConnection) -> None:
    """Let one process at a time create tables and functions; call first in the transaction that does.

    Every API start re-creates its functions, and Postgres fails one of two servers doing that together
    ("tuple concurrently updated"). The others wait here until the first commits.
    """
    await connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('cipher-schema-setup'))"))
