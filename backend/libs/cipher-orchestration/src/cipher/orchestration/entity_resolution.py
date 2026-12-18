"""Fellegi-Sunter scorer for entity resolution.

Pure functions. Given a mention and a blocked candidate (plus the pre-fetched
selectors / attributes / neighbours each side needs), `score_candidate` produces
a `ResolutionFeature` list whose match weights sum -- with a provenance-based
prior -- to a log-odds, then a `[0, 1]` score. `decide` bands the ranked
candidates into auto / review / (nothing -> provisional). `build_explanation`
packages the waterfall stored on `entity_match.explanation`.

The R3 sweep builds the `*ScoringInput`s and persists the result; this module
does no I/O and imports no repository.
"""

from dataclasses import dataclass, field
from math import log2

from cipher.names import (
    AddressAgreement,
    Culture,
    address_name_agreement,
    compare_names,
    compare_org_names,
    fold,
    phonetic_key,
    to_latin,
)
from cipher.names.compare import Level
from cipher.names.merge import merge_rule as name_merge_rule
from cipher.schemas.graph.entity_match import EntityMatchMethod
from cipher.schemas.graph.entity_resolution import (
    EntityResolutionConfig,
    FeatureLevel,
    ResolutionBand,
    ResolutionExplanation,
    ResolutionFeature,
)
from cipher.schemas.graph.ontology import EntityType, guess_actor_type
from cipher.schemas.identity.face import DEFAULT_FACE_SIMILARITY

_LEVEL_FROM_COMPARE = {
    Level.CONFLICT: FeatureLevel.CONFLICT,
    Level.NONE: FeatureLevel.NONE,
    Level.WEAK: FeatureLevel.WEAK,
    Level.MODERATE: FeatureLevel.MODERATE,
    Level.STRONG: FeatureLevel.STRONG,
    Level.EXACT: FeatureLevel.EXACT,
}
_EVIDENCE_FILES = 5
_NAME_FEATURES = frozenset({"name_exact", "name_translit", "name_phonetic", "name_trigram", "name_structure"})
_METHOD_FROM_FEATURE = {
    "selector_overlap": EntityMatchMethod.SELECTOR_BLOCKING,
    "name_exact": EntityMatchMethod.NAME_EXACT,
    "name_translit": EntityMatchMethod.NAME_TRANSLIT,
    "name_phonetic": EntityMatchMethod.NAME_PHONETIC,
    "name_structure": EntityMatchMethod.NAME_STRUCTURE,
    "name_trigram": EntityMatchMethod.NAME_FUZZY,
}


@dataclass(frozen=True, slots=True)
class MentionScoringInput:
    """Everything the scorer needs about the unresolved mention (or name group)."""

    name: str
    normalized_name: str
    entity_type: EntityType | None
    provenance: str  # 'email_header' | 'metadata' | 'pattern' | 'text' | 'image'
    culture: str | None = None
    selector_values: frozenset[str] = frozenset()
    selector_files: dict[str, frozenset[str]] = field(
        default_factory=dict
    )  # selector -> files where it sits next to the name
    attributes: dict[str, str] = field(default_factory=dict)  # date_of_birth | nationality | place_of_birth | employer
    neighbor_entity_ids: frozenset[str] = frozenset()
    addresses: dict[str, bool] = field(default_factory=dict)  # home address entity -> linked / only suggested
    name_df: int = 1  # entities sharing this normalized name in scope (term-frequency)
    surname_words: frozenset[str] = frozenset()  # words the dataset uses as surnames (`Wexley` alone)


@dataclass(frozen=True, slots=True)
class CandidateScoringInput:
    """Everything the scorer needs about one blocked candidate entity."""

    entity_id: str
    entity_type: EntityType
    display_name: str
    aliases: tuple[str, ...] = ()
    selector_values: frozenset[str] = frozenset()
    attributes: dict[str, str] = field(default_factory=dict)
    neighbor_entity_ids: frozenset[str] = frozenset()
    trigram_score: float | None = None
    blocked_by: tuple[str, ...] = ()
    face_similarity: float | None = None  # best cosine between the two people's faces; None without faces
    addresses: dict[str, bool] = field(default_factory=dict)  # home address entity -> linked / only suggested


@dataclass(slots=True)
class ScoredCandidate:
    """A candidate after scoring. `band` is filled by `decide`."""

    entity_id: str
    score: float
    vetoed: bool
    features: list[ResolutionFeature]
    match_method: EntityMatchMethod
    blocked_by: tuple[str, ...]
    band: ResolutionBand | None = None


def _match_weight(config: EntityResolutionConfig, feature: str, level: FeatureLevel) -> float:
    return config.weights.get(feature, {}).get(level.value, 0.0)


def _tf_scale(name_df: int) -> float:
    """Down-weight name evidence for common names. df=1 -> 1.0, df=16 -> ~0.2."""
    return 1.0 / (1.0 + log2(max(1, name_df)))


def _logistic(log_odds: float) -> float:
    log_odds = max(-40.0, min(40.0, log_odds))
    return 1.0 / (1.0 + 2.0 ** (-log_odds))


def _names(candidate: CandidateScoringInput) -> list[str]:
    return [candidate.display_name, *(a for a in candidate.aliases if a and a.strip())]


def _culture(value: str | None) -> Culture | None:
    if not value:
        return None
    try:
        return Culture(value)
    except ValueError:
        return None


# --- individual features -------------------------------------------------------


def _f_type_agreement(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    mt = m.entity_type or guess_actor_type(m.name)
    if mt is None:
        return FeatureLevel.NONE, "mention type unknown"
    if mt == c.entity_type:
        return FeatureLevel.EXACT, f"both {c.entity_type.value}"
    return FeatureLevel.CONFLICT, f"{mt.value} vs {c.entity_type.value}"


def _f_selector_overlap(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    shared = sorted(m.selector_values & c.selector_values)
    if not shared:
        return FeatureLevel.NONE, ""
    files = _selector_evidence_files(m, c)
    seen = f" -- next to this name in {len(files)} email header{'s' if len(files) != 1 else ''}" if files else ""
    return FeatureLevel.EXACT, "shared " + ", ".join(shared[:3]) + seen


def _selector_evidence_files(m: MentionScoringInput, c: CandidateScoringInput) -> list[str]:
    """Files where the name sits next to an identifier the candidate owns, so a reviewer can open them."""
    return sorted(set().union(*(m.selector_files.get(v, frozenset()) for v in m.selector_values & c.selector_values)))


def _f_name_exact(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    mf = fold(m.name)
    for name in _names(c):
        if mf and fold(name) == mf:
            return FeatureLevel.EXACT, f"{m.name!r} and {name!r} match ignoring case and accents"
    return FeatureLevel.NONE, ""


def _f_name_translit(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    ml = fold(to_latin(m.name))
    for name in _names(c):
        if ml and fold(to_latin(name)) == ml:
            return FeatureLevel.EXACT, f"{m.name!r} and {name!r} match once written in Latin letters"
    return FeatureLevel.NONE, ""


def _f_name_phonetic(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    mp = phonetic_key(m.name)
    for name in _names(c):
        if mp and phonetic_key(name) == mp:
            return FeatureLevel.EXACT, f"{m.name!r} sounds like {name!r}"
    return FeatureLevel.NONE, ""


def _f_name_trigram(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    s = c.trigram_score
    if s is None:
        return FeatureLevel.NONE, ""
    if s >= 0.85:
        return FeatureLevel.STRONG, f"similarity {s:.2f}"
    if s >= 0.55:
        return FeatureLevel.MODERATE, f"similarity {s:.2f}"
    if s >= 0.35:
        return FeatureLevel.WEAK, f"similarity {s:.2f}"
    return FeatureLevel.NONE, f"similarity {s:.2f}"


def _comparable_names(m: MentionScoringInput, c: CandidateScoringInput) -> list[str]:
    """The candidate's names to compare a full name against: one-word aliases (`Nick`) only when it has no other.

    A bare given name has no surname to disagree with, so it would cancel the conflict between two
    different full names (`Marta Quillon` vs `Theodore Wexley`, alias `Theo`).
    """
    names = _names(c)
    if len(m.name.split()) < 2:
        return names
    return [name for name in names if len(name.split()) >= 2] or names


def _possible_alias(
    m: MentionScoringInput, c: CandidateScoringInput, *, min_files: int = 2, min_share: float = 0.5
) -> str | None:
    """Why a different name on a shared address may be an alias (a burner account), or None.

    The name must sit next to the candidate's address in `min_files`+ email headers and in at least
    `min_share` of the headers it appears in at all -- a one-off pairing (spam addressed to the wrong
    name) doesn't count -- and share no surname with the candidate (that is a relative on a family mailbox).
    """
    shared = _selector_evidence_files(m, c)
    seen = set().union(*m.selector_files.values())
    if len(shared) < min_files or len(shared) < min_share * len(seen):
        return None
    culture = _culture(m.culture)
    for name in _comparable_names(m, c):
        cmp = compare_names(m.name, name, culture=culture, surname_words=m.surname_words)
        if cmp.components.get("surname") in ("exact", "gendered"):
            return None
    return (
        f"a different name, but used with the shared address in {len(shared)} of {len(seen)} email headers "
        "-- possibly the same person under another name, so kept for review"
    )


def _f_name_structure(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    # given/surname structure means nothing for a company: `Amazon Web Services, Inc` would
    # read as surname + given `Inc` and "match" every other `..., Inc`
    if c.entity_type == EntityType.ORGANIZATION:
        cmp = max((compare_org_names(m.name, name) for name in _names(c)), key=lambda r: r.level)
        return _LEVEL_FROM_COMPARE[cmp.level], cmp.explanation
    best = Level.CONFLICT
    detail = ""
    given_conflict = given_agrees = False
    culture = _culture(m.culture)
    for name in _comparable_names(m, c):
        cmp = compare_names(m.name, name, culture=culture, surname_words=m.surname_words)
        if cmp.level > best:
            best, detail = cmp.level, cmp.explanation
        # Two fully-spelled, unrelated first names under the same surname = a
        # different person (a relative, a shared mailbox) -- not a weak match --
        # unless another of the candidate's names agrees (an alias by middle name).
        if cmp.components.get("surname") in ("exact", "gendered"):
            given = cmp.components.get("given")
            given_conflict |= given == "differ"
            given_agrees |= given not in ("differ", "unknown", None)
    if given_conflict and not given_agrees and best <= Level.MODERATE:
        return FeatureLevel.CONFLICT, "same surname but a different first name -- likely a different person"
    return _LEVEL_FROM_COMPARE[best], detail


def _f_address_name(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    """An email address on one side that spells the other side's name (or someone else's)."""
    pairs = [(a, _names(c)) for a in m.selector_values if "@" in a] + [
        (a, [m.name]) for a in c.selector_values if "@" in a
    ]
    found = {address: address_name_agreement(address, names) for address, names in pairs}
    if match := next((a for a, v in found.items() if v == AddressAgreement.MATCH), None):
        return FeatureLevel.STRONG, f"the email address {match} spells this name"
    if conflict := next((a for a, v in found.items() if v == AddressAgreement.CONFLICT), None):
        return FeatureLevel.WEAK, f"the email address {conflict} spells someone else's name"
    return FeatureLevel.NONE, ""


def _f_attribute_agreement(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    md, cd = m.attributes.get("date_of_birth"), c.attributes.get("date_of_birth")
    if md and cd and md != cd:
        return FeatureLevel.CONFLICT, f"DOB {md} vs {cd}"
    if md and cd and md == cd:
        return FeatureLevel.STRONG, f"DOB {md}"
    # Agreement only: a different place of birth is often the same place at another level (city vs state).
    for key in ("nationality", "place_of_birth", "employer"):
        mv, cv = m.attributes.get(key), c.attributes.get(key)
        if mv and cv and fold(mv) == fold(cv):
            return FeatureLevel.MODERATE, f"{key.replace('_', ' ')} {mv}"
    return FeatureLevel.NONE, ""


def _f_shared_address(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    """Both people live at one address: strong when both links are settled, moderate when one is suggested.

    Relatives share a home too, so this only counts next to names that agree (a different given name
    already vetoes the pair through `name_structure`).
    """
    shared = m.addresses.keys() & c.addresses.keys()
    if not shared:
        return FeatureLevel.NONE, ""
    if any(m.addresses[a] and c.addresses[a] for a in shared):
        return FeatureLevel.STRONG, "same home address"
    return FeatureLevel.MODERATE, "same address printed under both names"


FACE_MODERATE_SIMILARITY = 0.45


def _f_face_similarity(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    """The two people's faces look alike. Faces that don't never count against: photos vary too much.

    Different people's faces almost never reach 0.45 (0.1% of pairs at 0.40) while half of one person's
    faces score under the 0.61 "same face" line, so a moderate score is still real evidence next to a name.
    """
    if c.face_similarity is None:
        return FeatureLevel.NONE, ""
    if c.face_similarity >= DEFAULT_FACE_SIMILARITY:
        return FeatureLevel.STRONG, f"faces match ({c.face_similarity:.2f})"
    if c.face_similarity >= FACE_MODERATE_SIMILARITY:
        return FeatureLevel.MODERATE, f"faces look alike ({c.face_similarity:.2f})"
    return FeatureLevel.NONE, ""


def _f_co_mention_prior(m: MentionScoringInput, c: CandidateScoringInput) -> tuple[FeatureLevel, str]:
    overlap = len(m.neighbor_entity_ids & c.neighbor_entity_ids)
    if overlap >= 2:
        return FeatureLevel.STRONG, f"{overlap} shared neighbours"
    if overlap == 1:
        return FeatureLevel.MODERATE, "1 shared neighbour"
    return FeatureLevel.NONE, ""


_FEATURES = (
    ("type_agreement", _f_type_agreement),
    ("selector_overlap", _f_selector_overlap),
    ("address_name", _f_address_name),
    ("name_exact", _f_name_exact),
    ("name_translit", _f_name_translit),
    ("name_phonetic", _f_name_phonetic),
    ("name_trigram", _f_name_trigram),
    ("name_structure", _f_name_structure),
    ("attribute_agreement", _f_attribute_agreement),
    ("co_mention_prior", _f_co_mention_prior),
    ("face_similarity", _f_face_similarity),
    ("shared_address", _f_shared_address),
)


def score_candidate(
    mention: MentionScoringInput, candidate: CandidateScoringInput, config: EntityResolutionConfig
) -> ScoredCandidate:
    """Grade one candidate. A `conflict` on any feature vetoes it (score 0)."""
    tf = _tf_scale(mention.name_df)
    features: list[ResolutionFeature] = []
    exact_name_hit = False
    soft_conflict = False  # a possible alias: the name conflict shows, but doesn't veto

    for name, fn in _FEATURES:
        level, detail = fn(mention, candidate)
        # Don't pay the translit / phonetic weight when the stronger name_exact
        # already fired -- they're the same evidence.
        if name in ("name_translit", "name_phonetic") and exact_name_hit and level == FeatureLevel.EXACT:
            level = FeatureLevel.NONE
        if name == "name_exact" and level == FeatureLevel.EXACT:
            exact_name_hit = True

        alias = None
        if name == "name_structure" and level == FeatureLevel.CONFLICT:
            alias = _possible_alias(mention, candidate)
            soft_conflict, detail = alias is not None, alias or detail

        weight = _match_weight(config, name, level)
        contribution = 0.0 if alias else weight * tf if (name in _NAME_FEATURES and weight > 0) else weight
        evidence = _selector_evidence_files(mention, candidate) if name == "selector_overlap" or alias else []
        features.append(
            ResolutionFeature(
                name=name,
                level=level,
                weight=round(weight, 3),
                contribution=round(contribution, 3),
                detail=detail or None,
                file_ids=evidence[:_EVIDENCE_FILES],
            )
        )

    vetoed = any(
        f.level == FeatureLevel.CONFLICT and not (soft_conflict and f.name == "name_structure") for f in features
    )
    prior = config.base_prior.get(mention.provenance, -3.5)
    total = prior + sum(f.contribution for f in features)
    score = 0.0 if vetoed else _logistic(total)
    no_name_signal = (FeatureLevel.NONE, FeatureLevel.CONFLICT)
    if not vetoed and not any(f.name in _NAME_FEATURES and f.level not in no_name_signal for f in features):
        score = min(score, config.no_name_evidence_cap)

    positive = [f for f in features if f.contribution > 0]
    method = (
        _METHOD_FROM_FEATURE.get(max(positive, key=lambda f: f.contribution).name, EntityMatchMethod.NAME_FUZZY)
        if positive
        else EntityMatchMethod.NAME_FUZZY
    )
    return ScoredCandidate(
        entity_id=candidate.entity_id,
        score=round(score, 4),
        vetoed=vetoed,
        features=features,
        match_method=method,
        blocked_by=candidate.blocked_by,
    )


_LEVEL_RANK = {
    FeatureLevel.CONFLICT: -1,
    FeatureLevel.NONE: 0,
    FeatureLevel.WEAK: 1,
    FeatureLevel.MODERATE: 2,
    FeatureLevel.STRONG: 3,
    FeatureLevel.EXACT: 4,
}


def _name_agrees(by_name: dict[str, FeatureLevel]) -> bool:
    """A real name match: any name_* at EXACT, or name_structure/name_trigram at STRONG+.

    A bare `name_structure:moderate` -- "surname exact, given differs (same family?)" -- does
    not count, so a shared family mailbox can't auto-resolve one relative onto another.
    """
    if any(by_name.get(f) == FeatureLevel.EXACT for f in ("name_exact", "name_translit", "name_phonetic")):
        return True
    return (
        _LEVEL_RANK.get(by_name.get("name_structure", FeatureLevel.NONE), 0) >= 3
        or _LEVEL_RANK.get(by_name.get("name_trigram", FeatureLevel.NONE), 0) >= 3
    )


def _auto_eligible(sc: ScoredCandidate, config: EntityResolutionConfig) -> str | None:
    """Return the auto-rule name if this candidate may auto-resolve, else None."""
    if sc.vetoed or not (set(sc.blocked_by) & set(config.auto_methods)):
        return None
    by_name = {f.name: f.level for f in sc.features}
    if (
        "selector" in sc.blocked_by
        and by_name.get("selector_overlap") == FeatureLevel.EXACT
        and by_name.get("type_agreement") != FeatureLevel.CONFLICT
        and (not config.require_name_agreement_for_auto or _name_agrees(by_name))
    ):
        return "exact selector on structured field"
    return None


_CORROBORATING_FEATURES = frozenset(
    {"selector_overlap", "address_name", "attribute_agreement", "face_similarity", "shared_address"}
)


def merge_rule(name: str, other: str, *, entity_type: EntityType, sc: ScoredCandidate) -> str | None:
    """The merge rule (`cipher.names.merge_rule`) that makes a scored pair one entity, unless the scorer vetoed it.

    "Other evidence agrees" is a strong or exact address, selector, attribute or face feature.
    """
    if sc.vetoed:
        return None
    evidence = any(
        f.name in _CORROBORATING_FEATURES and f.level in (FeatureLevel.STRONG, FeatureLevel.EXACT) for f in sc.features
    )
    return name_merge_rule(name, other, is_person=entity_type == EntityType.PERSON, evidence=evidence)


def decide(scored: list[ScoredCandidate], config: EntityResolutionConfig) -> list[ScoredCandidate]:
    """Band the ranked candidates in place. Empty / all-vetoed -> nothing auto or review."""
    live = sorted((s for s in scored if not s.vetoed), key=lambda s: s.score, reverse=True)
    for i, sc in enumerate(live):
        runner_up = live[i + 1].score if i + 1 < len(live) else 0.0
        if (
            i == 0
            and sc.score >= config.auto_threshold
            and (sc.score - runner_up) >= config.min_margin
            and _auto_eligible(sc, config)
        ):
            sc.band = ResolutionBand.AUTO
        elif sc.score >= config.review_low:
            sc.band = ResolutionBand.REVIEW
        else:
            sc.band = None
    return scored


def dominant_method(sc: ScoredCandidate) -> EntityMatchMethod:
    """The match method to stamp on the `entity_match` row."""
    return sc.match_method


def build_explanation(
    sc: ScoredCandidate,
    *,
    candidates_considered: int,
    runner_up_score: float | None,
    config: EntityResolutionConfig,
) -> ResolutionExplanation:
    """Package one scored candidate's waterfall for `entity_match.explanation`."""
    band = sc.band or ResolutionBand.PROVISIONAL
    return ResolutionExplanation(
        score=sc.score,
        band=band,
        auto_rule=_auto_eligible(sc, config) if band == ResolutionBand.AUTO else None,
        blocking=list(sc.blocked_by),
        candidates_considered=candidates_considered,
        runner_up_score=runner_up_score,
        features=[f for f in sc.features if f.level != FeatureLevel.NONE],
    )
