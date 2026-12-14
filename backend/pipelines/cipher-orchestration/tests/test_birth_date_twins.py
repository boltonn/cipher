from cipher.orchestration.identity_document_links import _drops_given_names, _names_agree

SURNAMES = frozenset({"wexley"})


def test_first_given_name_dropped() -> None:
    assert _drops_given_names("GREGORY ALAN WEXLEY", "Thomas Gregory Alan Wexley")
    assert _drops_given_names("Wexley, Thomas Gregory", "Thomas Gregory Alan Wexley")


def test_initials_and_truncation() -> None:
    assert _drops_given_names("Gregory A Wexley", "Thomas Gregory Alan Wexley")
    assert _drops_given_names("THOMAS GREGORY AL WEXLEY", "Thomas Gregory Alan Wexley") is False  # 2-letter fragment


def test_different_people_stay_apart() -> None:
    assert not _drops_given_names("Edwin Wexley", "Thomas Gregory Alan Wexley")
    assert not _drops_given_names("Gregory Wexler", "Thomas Gregory Wexley")
    assert not _drops_given_names("Alan Gregory Wexley", "Thomas Gregory Alan Wexley")  # order matters


def test_any_keeper_alias_agrees() -> None:
    assert _names_agree(
        "GREGORY ALAN WEXLEY", ["Thomas G. Wexley", "Thomas Gregory Alan Wexley"], surname_words=SURNAMES
    )
    assert not _names_agree("Edwin Wexley", ["Thomas G. Wexley"], surname_words=SURNAMES)


async def _person(session, name: str, *, born: str | None, sex: str | None = None, verified: bool = True) -> str:
    from datetime import date
    from uuid import uuid4

    from cipher.datastores.postgres.tables.entity import EntityTable
    from cipher.datastores.postgres.tables.person import PersonTable
    from cipher.schemas.graph.ontology import EntityType

    entity_id = str(uuid4())
    session.add(EntityTable(id=entity_id, entity_type=EntityType.PERSON, display_name=name, is_verified=verified))
    await session.flush()
    session.add(PersonTable(id=entity_id, date_of_birth=date.fromisoformat(born) if born else None, sex=sex))
    (await session.get(EntityTable, entity_id)).person_id = entity_id
    await session.flush()
    return entity_id


async def test_verified_people_with_same_birth_date_and_agreeing_names_are_suggested() -> None:
    """What twins never merges (both verified) is suggested; a different name, date or sex is not."""
    from cipher.datastores.postgres.testing import rolled_back_session
    from cipher.orchestration.identity_document_links import birth_date_matches
    from cipher.schemas._base.common import Sex

    async with rolled_back_session() as session:
        passport = await _person(session, "Thomas Gregory Wexley", born="1961-02-03", sex=Sex.MALE)
        licence = await _person(session, "Thomas G Wexley", born="1961-02-03", sex=Sex.MALE)
        nickname = await _person(session, "Gregory Wexley", born="1961-02-03")
        await _person(session, "Priya Wexley", born="1961-02-03")
        await _person(session, "Thomas Wexley", born="1961-02-03", sex=Sex.FEMALE)
        await _person(session, "Thomas Gregory Wexley", born="1962-02-03", sex=Sex.MALE)
        assert set(await birth_date_matches(session, passport)) == {licence, nickname}
        assert passport in await birth_date_matches(session, nickname)
        assert await birth_date_matches(session, await _person(session, "Thomas Wexley", born=None)) == []
