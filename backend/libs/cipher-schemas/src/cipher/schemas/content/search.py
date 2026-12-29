import hashlib
from datetime import UTC, date, datetime
from typing import Annotated

from pydantic import Field, model_validator
from pydantic.alias_generators import to_camel

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas._base.common import PageParams
from cipher.schemas.graph.mention import MentionProvenance
from cipher.schemas.graph.ontology import EntityType, SelectorType

SUMMARY_CHUNK_INDEX = -1
"""A summary chunk's `chunk_index` (offsets 0..0): one per content key, never part of a text."""


def content_key(*, text_id: str | None, sha256: str | None) -> str:
    """What a file's chunks are keyed on: its text, else (a file without text, e.g. a photo or code) its bytes."""
    key = text_id or sha256
    if key is None:
        raise ValueError("a content key needs a text id or a sha256")
    return key


class FileSummary(BaseModel):
    """A file's AI summary: the summary chunk of its text, or of its bytes when it has no text (every copy shares it)."""

    chunk_id: str
    text_id: str | None = Field(default=None, description="The text summarized; None for a file without text")
    sha256: str | None = Field(default=None, description="The bytes summarized, for a file without text")
    text: str
    generated_by: str | None = Field(default=None)
    date_created: datetime = Field(description="When the record was created")

    model_config = {
        "json_schema_extra": {
            "example": {
                "chunk_id": "4b1f7c93e2a80d56b9c4e71f03a5d82c6e90b7f14d3a28c5f6091e7b2d84a3cf",
                "text_id": "40b53ac7a07e8a686a590b97c3ae7d7e2e834508557a1ae8592bbb84ef7ee699",
                "sha256": None,
                "text": "Greg Wexley of Corvane Freight tells Dana he will visit the Larkfield depot on 14 May at 09:00.",
                "generated_by": "google/gemma-4-E4B-it",
                "date_created": "2026-05-15T08:30:00Z",
            },
        },
    }


def chunk_id_for(*, text_id: str, chunk_index: int, start_offset: int) -> str:
    """Deterministic chunk id -- stable across re-embeds so `mention.chunk_id` survives.

    Keyed on the text, not the file or dataset: every copy of a text, in any dataset, shares its chunks,
    and re-embedding with the same chunking upserts. The value doubles as the retrieval store's
    document id (Elasticsearch `_id` / `chunk.id`).
    """
    return hashlib.sha256(f"{text_id}:{chunk_index}:{start_offset}".encode()).hexdigest()


class TextChunk(BaseModel):
    """A contiguous, embedded slice of an extracted text, shared by every file and dataset holding the text.

    A summary chunk of a file without text (a photo, code) hangs on the file's bytes (`sha256`) instead:
    `content_key` is whichever is set, and is what search groups results by.

    Shared base for chunk types across content sources (documents, emails,
    and eventually messages) via composition with source-specific metadata
    mixins, e.g. `DocumentTextChunk(DocumentMetadata, TextChunk)` -- keeps
    storage/search concerns common to every chunk (offsets for highlighting,
    dataset/file scoping) in one place.
    """

    id: str = Field(
        default="",
        description="Deterministic id from `chunk_id_for(text_id, chunk_index, start_offset)`; "
        "filled on validation when left blank. Passed explicitly only when reconstructing a chunk "
        "read back from the store.",
    )
    text_id: str | None = Field(default=None, description="The extracted text this slice comes from")
    sha256: str | None = Field(
        default=None, description="For a summary of a file without text: the bytes it describes (else None)"
    )
    dataset_ids: list[str] = Field(default_factory=list, description="Every dataset holding a copy of the text")
    filetype_groups: list[str] = Field(
        default_factory=list, description="The `filetype_group`s of the files holding the text"
    )
    file_id: str | None = Field(
        default=None, description="The copy shown: the earliest file holding the text that the reader can see"
    )
    filetype: str | None = Field(default=None, description="That copy's file type, e.g. 'pdf', 'docx', 'eml'")
    copy_count: int = Field(default=1, description="Files holding the text that the reader can see")
    dataset_count: int = Field(default=1, description="Datasets holding the text that the reader can see")
    chunk_index: int = Field(description="0-based position of this chunk within its parent's extracted text")
    start_offset: int = Field(description="Start character offset within the parent's extracted text")
    end_offset: int = Field(description="End character offset within the parent's extracted text")
    text: str
    is_summary: bool = Field(
        default=False,
        description="A generated description of the whole file (AI summary; later image captions), not a slice of its text",
    )
    generated_by: str | None = Field(default=None, description="Model that wrote a `summary` chunk")
    language: str | None = Field(
        default=None, description="ISO 639-1 language of the text (`cipher detect-language`); None when unknown"
    )
    text_translated: str | None = Field(
        default=None,
        description="The chunk's paragraphs in English, where any were translated (a copy of their `translation` "
        "rows, kept for keyword search); None when nothing in it needed translating or it isn't translated yet",
    )
    embedding: Annotated[
        list[float],
        Field(
            default_factory=list,
            description="Vector embedding of the chunk text. Populated when indexing; "
            "empty when read back, since the `text_chunks` index excludes it from "
            "`_source` (large, and never needed by a caller that already has the chunk).",
        ),
    ]
    tags: Annotated[
        list[str],
        Field(
            default_factory=list,
            description="Tags copied in at indexing time (may be stale) -- read `FileSearchResult.tags` for current ones",
        ),
    ]
    keywords: Annotated[
        list[str],
        Field(
            default_factory=list,
            description="Optional keywords extracted from the chunk",
        ),
    ]
    date_created: datetime = Field(default_factory=lambda: datetime.now(UTC))

    # Unused: the Elasticsearch denormalization that filled these (`sync-chunk-entities`)
    # was retired; entity filters resolve live from `mention.chunk_id` instead.
    entity_ids: list[str] = Field(default_factory=list, description="Resolved entities mentioned in this chunk's span")
    entity_types: list[str] = Field(default_factory=list, description="Distinct entity types mentioned here")
    selector_types: list[str] = Field(default_factory=list, description="Distinct selector types mentioned here")
    selector_subtypes: list[str] = Field(
        default_factory=list, description="Distinct selector subtypes (telegram, btc_address, ...)"
    )
    mention_count: int = Field(default=0, description="Total mentions anchored in this chunk")

    @property
    def content_key(self) -> str:
        """The text, else the bytes, this chunk belongs to: what search groups by."""
        return content_key(text_id=self.text_id, sha256=self.sha256)

    @model_validator(mode="after")
    def _fill_deterministic_id(self) -> "TextChunk":
        if (self.text_id is None) == (self.sha256 is None):
            raise ValueError("a chunk belongs to a text or (a summary of a file without text) to bytes, not both")
        if not self.id:
            self.id = chunk_id_for(
                text_id=self.content_key, chunk_index=self.chunk_index, start_offset=self.start_offset
            )
        return self


class SourceValueCount(BaseModel):
    """One value the data itself carries and how many files carry it."""

    value: str
    file_count: int


class MentionMatch(StrEnum):
    """How several `entity_ids` / `mention_values` combine: every one of them, or any of them."""

    ALL = "all"
    ANY = "any"


class MentionTypeFacet(BaseModel):
    """An entity type (a selector type within `selector`) written in the text, and how many texts mention one."""

    entity_type: EntityType
    selector_type: SelectorType | None = None
    text_count: int


class FiletypeFacet(BaseModel):
    """One filetype within its group, and how many files of it there are."""

    filetype_group: str
    filetype: str
    file_count: int


class SourceFacets(BaseModel):
    """What the data itself says about its files, for the search filters (not user or model tags)."""

    source_tags: list[SourceValueCount] = Field(default_factory=list)
    message_states: list[SourceValueCount] = Field(default_factory=list)


class RetrievalConfigInfo(BaseModel):
    """What backs chunk search in this deployment right now -- `GET /search/config`.

    `text_ranker_effective` is what will actually run given which Postgres
    extensions are installed; it may be a downgrade from the configured
    `text_ranker` (see docs/search.md).
    """

    backend: str = Field(description="'postgres' | 'elasticsearch'")
    text_ranker: str = Field(description="Configured keyword ranker (postgres backend)")
    text_ranker_effective: str = Field(description="Ranker that will actually run given installed extensions")
    installed_extensions: list[str] = Field(default_factory=list, description="Full-text-relevant extensions present")
    graph_expand_entity_cap: int = Field(description="Max entities a graph_expand fans out to before truncation")


class FoundIn(StrEnum):
    """Where a file was found: loose, attached to or inline in an email, inside an archive or a document."""

    TOP_LEVEL = "top_level"
    EMAIL_ATTACHMENT = "email_attachment"
    EMAIL_INLINE = "email_inline"
    ARCHIVE_MEMBER = "archive_member"
    IN_DOCUMENT = "in_document"


class ChunkSortField(StrEnum):
    DATE = "date_created"
    # Covers both BM25 relevance and kNN similarity -- callers shouldn't need
    # to know which underlying ES ranking a given endpoint uses to ask for
    # "sort by how well it matches".
    SCORE = "score"


class MentionSpan(BaseModel):
    """Where a filtered entity or mention value occurs, in extracted-text offsets."""

    entity_id: str | None = Field(default=None, description="Set when the span matched an `entity_ids` filter")
    normalized_value: str | None = Field(default=None, description="Set when it matched a `mention_values` filter")
    start_offset: int
    end_offset: int


class CorrespondenceFilters(BaseModel):
    """Who-sent-what-to-whom-when filters, matched against email header mentions.

    Each id is an entity id -- a person/organization or an email-address
    selector. A person also matches through the addresses it `has_selector`
    and through its resolved header display name. `sent_from` / `sent_to` match
    ANY of their ids (pass a person plus extra addresses confirmed to be theirs);
    `participants` requires ALL of its ids, so `participants=[a, b]` means
    "emails between a and b". Dates are inclusive days, compared against the
    email's `date_sent` (or a document's `date_content_created`).
    """

    sent_from: list[str] | None = Field(default=None, description="Sender (header from / sender) -- any of")
    sent_to: list[str] | None = Field(default=None, description="Recipient (header to / cc / bcc) -- any of")
    participants: list[str] | None = Field(default=None, description="All of these in any header role")
    date_from: date | None = Field(default=None, description="Sent / authored on or after this day")
    date_to: date | None = Field(default=None, description="Sent / authored on or before this day")

    def has_correspondence_filter(self) -> bool:
        """Whether any sender / recipient / participant / date filter is set."""
        return bool(self.sent_from or self.sent_to or self.participants or self.date_from or self.date_to)


class ChunkFilters(CorrespondenceFilters):
    """Reusable filter set for the unified document+email chunk search index.

    A hit is a text, shared by every copy (file) holding it. The copy-level filters -- correspondence,
    dates, `tags`, `source_tags`, `message_states`, filetypes, attachments and their excludes -- must all
    hold on one copy the reader can see, which is the copy the hit shows.
    """

    @model_validator(mode="before")
    @classmethod
    def _legacy_single_values(cls, data: object) -> object:
        """Saved searches and links from before the lists: `filetype_group`, `filetype`, `dataset_id` as one-item lists."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        for old, new in (("filetype_group", "filetype_groups"), ("filetype", "filetypes")):
            for key in {old, to_camel(old)} & data.keys():
                value = data.pop(key)
                if value and not (data.get(new) or data.get(to_camel(new))):
                    data[new] = [value]
        for key in {"dataset_id", "datasetId"} & data.keys():
            value = data.pop(key)
            if value:
                data.pop("datasetIds", None)
                data["dataset_ids"] = [value]
        return data

    dataset_ids: list[str] | None = Field(
        default=None, description="Restrict to any of these datasets (set server-side to the caller's access)"
    )
    file_id: str | None = Field(default=None, description="Only this file's text (shared by all its copies)")
    tags: list[str] | None = None
    source_tags: list[str] | None = Field(
        default=None, description="Only files the data itself tagged with any of these (e.g. Gmail's `updates`)"
    )
    exclude_source_tags: list[str] | None = Field(
        default=None, description="Drop texts whose every copy the data tagged with any of these (e.g. `promotions`)"
    )
    message_states: list[str] | None = Field(
        default=None, description="Only messages whose source recorded any of these states (e.g. `sent`)"
    )
    exclude_message_states: list[str] | None = Field(
        default=None,
        description="Drop texts whose every copy the source recorded in any of these states (e.g. `spam`)",
    )
    filetype_groups: list[str] | None = Field(
        default=None,
        description="Files of any of these filetype groups (an image's text is its OCR), or of any of `filetypes`",
    )
    filetypes: list[str] | None = Field(
        default=None, description="Files of any of these filetypes (e.g. `pdf`), or of any of `filetype_groups`"
    )
    has_attachments: bool | None = Field(
        default=None,
        description="Only emails with (True) or files without (False) true attachments; inline body images don't count",
    )
    attachment_filetype_groups: list[str] | None = Field(
        default=None,
        description="With `has_attachments`: an attachment of any of these filetype groups, or of `attachment_filetypes`",
    )
    attachment_filetypes: list[str] | None = Field(
        default=None, description="With `has_attachments`: an attachment of any of these filetypes (e.g. `pdf`)"
    )
    found_in: list[FoundIn] | None = Field(
        default=None, description="Only files found any of these ways; omit for anywhere"
    )
    languages: list[str] | None = Field(
        default=None, description="Only passages detected as any of these ISO 639-1 languages (e.g. `ru`, `fa`)"
    )
    is_mentions_checked: bool | None = Field(
        default=None,
        description="Only texts an analyst marked mentions checked (True) or texts not yet checked (False)",
    )
    # Entity-aware filters (composable with a text/kNN query; resolved from `mention.chunk_id`).
    entity_ids: list[str] | None = Field(
        default=None, description="Only chunks that mention every one of these resolved entities"
    )
    entity_groups: list[list[str]] | None = Field(
        default=None,
        description="Each group is one person/thing under several entities (spellings, auto-created stubs, "
        "addresses): the file must mention at least one entity of every group -- file-level, so email header "
        "mentions count",
    )
    mention_values: list[str] | None = Field(
        default=None,
        description="Only files with a mention of every one of these `normalized_value`s, resolved or not "
        "(an IP, a name group) -- file-level, so email header mentions count",
    )
    mention_match: MentionMatch = Field(
        default=MentionMatch.ALL,
        description="`all`: every one of `entity_ids` and `mention_values` (entities in one passage); `any`: a "
        "file mentioning any of them, anywhere in it",
    )
    exclude_entity_ids: list[str] | None = Field(
        default=None, description="Drop files mentioning any of these entities (in the text or an email header)"
    )
    exclude_mention_values: list[str] | None = Field(
        default=None, description="Drop files with a mention of any of these `normalized_value`s"
    )
    exclude_sent_from: list[str] | None = Field(
        default=None, description="Not sent by any of these (the shown copy; a file sent only by them is dropped)"
    )
    exclude_sent_to: list[str] | None = Field(
        default=None, description="Not sent to any of these (the shown copy; a file sent only to them is dropped)"
    )
    mention_provenance: list[MentionProvenance] | None = Field(
        default=None,
        description="Where a `mention_values` hit must be found: `text`/`pattern` (written in the body) vs "
        "`email_header` / `metadata` fields; omit for anywhere",
    )
    entity_types: list[str] | None = Field(
        default=None,
        description="Only chunks mentioning an entity of any of these types, or of any `selector_types` (any of both)",
    )
    selector_types: list[str] | None = Field(
        default=None, description="Only chunks mentioning one of these selector types (any of, with `entity_types`)"
    )
    selector_subtypes: list[str] | None = Field(
        default=None, description="Only chunks mentioning one of these subtypes"
    )


class GraphExpand(BaseModel):
    """Multi-hop graph-RAG expansion spec.

    Walk the entity graph out from the seeds, then keep only chunks from files that
    mention some entity in that expansion -- in the text, or as an email's sender /
    recipient (header participation).
    """

    seed_entity_ids: list[str] = Field(
        default_factory=list,
        description="One identity to expand from: an entity plus any extra ids (e.g. addresses) "
        "confirmed to be the same person",
    )
    seed_names: list[str] = Field(
        default_factory=list,
        description="Names of that same identity matched as written, resolved or not (a name group still "
        "under review); their files join the expansion but aren't walked",
    )
    max_depth: int = Field(1, ge=1, le=3, description="Relationship hops out from the seed")
    min_weight: float = Field(0.0, description="Ignore edges below this weight")
    relationship_types: list[str] | None = Field(
        default=None, description="Restrict the walk to these relationship types; None = all"
    )

    @model_validator(mode="after")
    def _has_seed(self) -> "GraphExpand":
        if not self.seed_entity_ids and not self.seed_names:
            raise ValueError("graph_expand needs seed_entity_ids or seed_names")
        return self


class BaseChunkSearchParameters(PageParams):
    """Base parameters shared across document/email chunk search and list endpoints."""

    filters: ChunkFilters = Field(default_factory=ChunkFilters)
    limit: int = Field(10, ge=1, le=100, description="Number of results to return")
    sort_by: ChunkSortField = Field(ChunkSortField.DATE)


class ChunkTextSearchRequest(BaseChunkSearchParameters):
    """BM25 full-text search over chunk text.

    `min_similarity` is only meaningful for the semantic/hybrid endpoints
    (which convert this same request body into a `ChunkSemanticSearchRequest`/
    `ChunkHybridSearchRequest` server-side) -- BM25 scores aren't a bounded
    similarity, so there's no equivalent cutoff for plain text search, and
    the field is ignored there. Pagination for text search instead relies on
    BM25 only ever matching chunks containing a query term, so it naturally
    runs out on its own.
    """

    query: str = Field(..., description="Text to search for")
    exact_match: bool = Field(
        default=False, description="Only chunks containing `query` as an exact phrase (keyword ranking only)"
    )
    graph_expand: GraphExpand | None = Field(
        default=None, description="Also restrict to a person/thing and what it links to (e.g. their addresses)"
    )
    sort_by: ChunkSortField = Field(ChunkSortField.SCORE)
    min_similarity: float | None = Field(
        None,
        ge=0.0,
        le=1.0,
        description="Minimum similarity threshold for the semantic/hybrid endpoints; ignored for BM25 text search",
    )


class ChunkSemanticSearchRequest(BaseChunkSearchParameters):
    """kNN search over chunk embeddings using a pre-computed query embedding."""

    embedding: Annotated[list[float], Field(description="Query embedding vector")]
    num_candidates: int = Field(100, ge=10, le=10_000, description="ES kNN candidate pool size")
    min_similarity: float | None = Field(
        None,
        ge=0.0,
        le=1.0,
        description="Minimum similarity threshold -- unlike BM25, kNN always returns its "
        "requested candidate count regardless of relevance, so this is what gives semantic/"
        "hybrid pagination a real stopping point once nothing left clears the bar",
    )
    graph_expand: GraphExpand | None = Field(
        default=None, description="Also restrict to a person/thing and what it links to (e.g. their addresses)"
    )
    sort_by: ChunkSortField = Field(ChunkSortField.SCORE)


class ChunkHybridSearchRequest(ChunkSemanticSearchRequest):
    """Hybrid RRF search combining BM25 text matching and kNN embedding similarity."""

    query: str = Field(..., description="Text query for the BM25 leg")
    sort_by: ChunkSortField = Field(ChunkSortField.SCORE)


class RetrievalMode(StrEnum):
    KEYWORD = "keyword"
    SEMANTIC = "semantic"
    HYBRID = "hybrid"


class RetrievalQuery(BaseChunkSearchParameters):
    """One query for the unified `ChunkRetrievalRepository.search()`.

    Composes keyword / semantic / entity / graph filtering in a single call
    (docs/search.md). Entity restrictions live on `filters`
    (`entity_ids`, `entity_types`, `selector_types`, `selector_subtypes`). `text`
    may be empty when an entity or `graph_expand` filter is set -- that's a
    browse, ranked by recency. The legacy `Chunk{Text,Semantic,Hybrid}SearchRequest`
    models are thin constructors over this.
    """

    mode: RetrievalMode = RetrievalMode.HYBRID
    text: str | None = Field(default=None, description="Keyword / hybrid query string")
    exact_match: bool = Field(
        default=False, description="Only chunks containing `text` as an exact phrase (keyword ranking only)"
    )
    embedding: list[float] | None = Field(default=None, description="Pre-computed query vector for semantic / hybrid")
    query_language: str | None = Field(
        default=None, description="Language of `text`; picks the FTS config for the `core` keyword ranker"
    )
    graph_expand: GraphExpand | None = None
    min_similarity: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Semantic / hybrid relevance cutoff for pagination"
    )
    sort_by: ChunkSortField = Field(ChunkSortField.SCORE)
    include_shape: bool = Field(default=False, description="Also return the candidate pool's `ResultShape`")
