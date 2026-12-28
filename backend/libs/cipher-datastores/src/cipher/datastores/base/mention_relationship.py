"""Mention-relationship reads and writes the API uses, independent of the backend that stores them.

The relationships drawn between two mentions (email signatures, memberships, an analyst's own), the evidence
behind an entity edge, and the email-signature review list. The helpers here turn fetched rows into the
response models, so every backend shapes them identically. See docs/datastores.md.
"""

from abc import ABC, abstractmethod
from typing import Protocol

from cipher.schemas.graph.mention import MANUAL_EXTRACTOR, Mention
from cipher.schemas.graph.mention_relationship import (
    EmailSignature,
    EmailSignatureSearchParameters,
    EvidenceSpan,
    MentionRelationshipDraft,
    MentionRelationshipUpdate,
    MentionRelationshipView,
    PaginatedEmailSignaturesResponse,
    RelationshipEvidence,
)
from cipher.schemas.graph.ontology import RelationshipType

SIGNATURE_EXTRACTOR = "signature"
SIGNATURE_REVIEW_EXTRACTORS = (SIGNATURE_EXTRACTOR, MANUAL_EXTRACTOR)
"""The email-signature review: what the reader proposed plus what analysts drew beside it."""
SNIPPET_PAD = 160


class _Span(Protocol):
    id: str
    surface_text: str
    start_offset: int | None
    end_offset: int | None
    context: str | None
    file_id: str | None


class _Relation(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def extractor(self) -> str | None: ...
    @property
    def confidence(self) -> float: ...
    @property
    def attributes(self) -> dict | None: ...
    @property
    def context(self) -> str | None: ...


def email_fields(metadata: dict | None) -> dict:
    """Subject / sender / date from an email copy's metadata (all None for non-email sources)."""
    metadata = metadata or {}
    sender = metadata.get("sent_from") or metadata.get("from") or metadata.get("sender") or {}
    label = " ".join(p for p in (sender.get("name"), f"<{sender['value']}>" if sender.get("value") else None) if p)
    return {"subject": metadata.get("title"), "sender": label or None, "date_sent": metadata.get("date_sent")}


def _span(mention: _Span) -> EvidenceSpan:
    return EvidenceSpan(
        mention_id=mention.id,
        surface_text=mention.surface_text,
        start_offset=mention.start_offset,
        end_offset=mention.end_offset,
    )


def relationship_evidence(
    relation: _Relation,
    src: _Span,
    dst: _Span,
    content: str | None,
    metadata: dict | None,
    *,
    file_id: str | None,
    dataset_id: str,
) -> RelationshipEvidence:
    """A relation's evidence row: both spans plus the text around them (or the stored context).

    `file_id` / `dataset_id` / `metadata` are the copy it is shown through (a text's earliest visible copy).
    """
    offsets = [o for o in (src.start_offset, src.end_offset, dst.start_offset, dst.end_offset) if o is not None]
    if content and offsets:
        start = max(0, min(offsets) - SNIPPET_PAD)
        snippet, snippet_offset = content[start : max(offsets) + SNIPPET_PAD], start
    else:
        snippet, snippet_offset = relation.context or src.context or "", 0
    return RelationshipEvidence(
        mention_relationship_id=relation.id,
        dataset_id=dataset_id,
        file_id=file_id,
        extractor=relation.extractor,
        confidence=relation.confidence,
        attributes=relation.attributes or {},
        src=_span(src),
        dst=_span(dst),
        snippet=snippet,
        snippet_offset=snippet_offset,
        **email_fields(metadata),
    )


def email_evidence(*, dataset_id: str, file_id: str, content: str, metadata: dict | None) -> RelationshipEvidence:
    """A whole email as evidence: the opening of its body."""
    return RelationshipEvidence(
        dataset_id=dataset_id,
        file_id=file_id,
        extractor="email header",
        confidence=1.0,
        snippet=content[: SNIPPET_PAD * 3],
        **email_fields(metadata),
    )


def twin_entities(pending: list[Mention], resolved: list[Mention]) -> dict[str, str]:
    """Entity of a resolved twin -- same text, same name key, overlapping span -- per unresolved mention id.

    `resolved` must be in preference order: an analyst's resolution first, then by mention id.
    """
    twins: dict[str, str] = {}
    for mention in pending:
        for other in resolved:
            start, end, other_start, other_end = (
                mention.start_offset,
                mention.end_offset,
                other.start_offset,
                other.end_offset,
            )
            if other.entity_id is None or start is None or end is None or other_start is None or other_end is None:
                continue
            overlaps = other_start < end and start < other_end
            same = other.mentioned_id == mention.mentioned_id and other.normalized_value == mention.normalized_value
            if same and overlaps:
                twins[mention.id] = other.entity_id
                break
    return twins


def twin_preference(mention: Mention) -> tuple[bool, str]:
    """Sort key for resolved twins: an analyst's resolution wins, then the lowest id."""
    return mention.extractor != MANUAL_EXTRACTOR, mention.id


def needs_twin(mention: Mention) -> bool:
    """An unresolved mention with a span and a name key, which a resolved twin may stand in for."""
    return mention.entity_id is None and mention.start_offset is not None and bool(mention.normalized_value)


def with_twin(mention: Mention, twins: dict[str, str]) -> Mention:
    """The mention, resolved through a resolved twin when it isn't itself."""
    return mention if mention.entity_id is not None else mention.model_copy(update={"entity_id": twins.get(mention.id)})


def signature_bounds(content: str, *, start: int, end: int) -> tuple[int, int]:
    """The whole lines covering `start`..`end`."""
    line_start = content.rfind("\n", 0, start) + 1
    line_end = content.find("\n", end)
    return line_start, len(content) if line_end < 0 else line_end


class MentionRelationshipRepository(ABC):
    """Relationships between mentions, and the evidence they give entity edges."""

    @abstractmethod
    async def evidence_for(
        self,
        *,
        src_entity_id: str | None = None,
        dst_entity_id: str | None = None,
        relationship_type: RelationshipType | None = None,
        mention_relationship_ids: list[str] | None = None,
        dataset_ids: list[str] | None = None,
        limit: int = 25,
    ) -> list[RelationshipEvidence]:
        """The mention relations behind an edge (either direction) or these relations, with a snippet each."""

    @abstractmethod
    async def emails_from(
        self, addresses: list[str], *, dataset_ids: list[str] | None = None, limit: int = 25
    ) -> list[RelationshipEvidence]:
        """Emails sent from `addresses`, newest first, as whole-email evidence."""

    @abstractmethod
    async def list_for_file(self, file_id: str) -> list[MentionRelationshipView]:
        """Every relationship drawn between two mentions of a file, with both mentions."""

    @abstractmethod
    async def get_view(self, relation_id: str) -> MentionRelationshipView | None:
        """One relationship with both of its mentions."""

    @abstractmethod
    async def list_email_signatures(self, params: EmailSignatureSearchParameters) -> PaginatedEmailSignaturesResponse:
        """Emails whose email signature was read, newest first, with how many relationships await review."""

    @abstractmethod
    async def get_email_signature(self, file_id: str) -> EmailSignature | None:
        """Where the email signature sits in a file's text: the lines its mentions cover."""

    @abstractmethod
    async def promote_to_candidates(self, dataset_id: str | None = None, *, entity_ids: list[str] | None = None) -> int:
        """Emit a `RelationshipCandidate` for every mention relation whose endpoints both resolved.

        `entity_ids` limits it to relations touching those entities, in every dataset they are in: run
        right after an analyst settles a name, so a link waiting on that name shows as a suggestion at once.

        Reads mention relations where both the src and dst mention now carry an
        `entity_id`, validates the endpoint entity types against the ontology
        (flipping a symmetric edge if that is what makes it legal), and inserts
        the resulting candidates. Idempotent -- the candidate triple constraint
        drops repeats, so this is safe to run after every resolution sweep.
        Returns the number of candidate rows offered for insert.
        """

    @abstractmethod
    async def create_manual(self, draft: MentionRelationshipDraft) -> MentionRelationshipView:
        """Record an analyst-drawn relationship between two mentions of one text.

        Raises:
            ValueError: an end is missing, the mentions are in different texts, the ontology
                forbids the type between them, or the relationship already exists.
        """

    @abstractmethod
    async def update_relation(
        self, relation_id: str, patch: MentionRelationshipUpdate
    ) -> MentionRelationshipView | None:
        """Correct a pending relationship's type, attributes or direction.

        Raises:
            ValueError: it was already reviewed, or the ontology forbids the result.
        """

    @abstractmethod
    async def accept(self, relation_id: str, *, reviewed_by: str | None) -> MentionRelationshipView | None:
        """Turn a relationship into an entity edge (both ends must be resolved) and mark it accepted.

        Raises:
            ValueError: an end is not resolved to an entity yet, or the ontology forbids the edge.
        """

    @abstractmethod
    async def reject(self, relation_id: str, *, reviewed_by: str | None) -> MentionRelationshipView | None:
        """Mark a relationship rejected; it is never offered again."""

    @abstractmethod
    async def reopen(self, relation_id: str) -> MentionRelationshipView | None:
        """Back to pending; an accepted one's edge comes out again (an analyst-made one only)."""

    @abstractmethod
    async def delete_manual(self, relation_id: str) -> bool:
        """Delete an analyst-drawn relationship (extracted ones are rejected instead)."""
