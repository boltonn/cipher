"""Give a phone written without its country the country the dataset states for it elsewhere.

`302-555-0142` keeps its national digits (`3025550142`) because the text never says its country,
and pyselectors never guesses one. When the same dataset also has the number written with its
country (`+1 302 555 0142`), that is evidence, not a guess: the national selector folds into the
international one. Digits that more than one international number can be written as (the same
national digits in two countries) stay apart for an analyst (`same_phone` on the selector page).
"""

from collections import defaultdict

from pyselectors.normalize import is_national_phone, national_forms
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories._merge import fold_entity

_PHONES_SQL = """
SELECT s.entity_id, s.normalized_value FROM selector s
WHERE s.selector_type = 'PHONE' AND (s.dataset_ids @> ARRAY[CAST(:ds AS text)] OR s.entity_id IN (
    SELECT entity_id FROM mention WHERE dataset_ids @> ARRAY[CAST(:ds AS text)] AND selector_type = 'PHONE' AND entity_id IS NOT NULL))
"""


def stated_countries(phones: dict[str, str]) -> dict[str, str]:
    """National phone entity -> the one international phone entity it is written as, from ``{entity_id: value}``."""
    written_as: dict[str, set[str]] = defaultdict(set)
    for entity_id, value in phones.items():
        for form in national_forms(value):
            written_as[form].add(entity_id)
    return {
        entity_id: next(iter(matches))
        for entity_id, value in phones.items()
        if is_national_phone(value) and len(matches := written_as.get(value, set())) == 1
    }


async def fold_national_phones(session: AsyncSession, dataset_id: str) -> int:
    """Fold national phone selectors into the international number the dataset writes them as. Returns folds."""
    rows = await session.execute(text(_PHONES_SQL), {"ds": dataset_id})
    folds = stated_countries({row.entity_id: row.normalized_value for row in rows})
    for source_id, target_id in folds.items():
        await fold_entity(session, source_id=source_id, target_id=target_id)
    await session.commit()
    return len(folds)
