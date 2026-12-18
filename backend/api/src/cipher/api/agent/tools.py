"""Tools the chat agent can call to retrieve and cite from the triaged data.

Each tool is a plain async function taking `RunContext[ChatDeps]`; `core.py`
registers them on the agent. They are named by what they search (`search_text`,
`search_files`, `search_entity`, `search_graph`, `search_events`, `search_images`) or
open (`read_file`, `read_entity`); results carry `ChatCitation` wire dicts the frontend
renders as source cards, plus fields the model chains into follow-up calls.
"""

import re
from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
from typing import Annotated, Literal

from PIL import Image as PILImage
from pydantic import BaseModel, BeforeValidator, Field
from pydantic_ai import CallDeferred, ModelRetry, RunContext
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_core import to_jsonable_python
from pyselectors.extract import extract_selectors

from cipher.api.agent.attachments import attachment_content, attachments_in, text_from
from cipher.api.agent.citations import (
    chunk_citation,
    connection_citation,
    email_count_citation,
    entity_citation,
    event_citation,
    face_citation,
    file_citation,
    file_summary_citation,
    image_citation,
    mention_citation,
    merge_proposal_citation,
    profile_entity_citation,
    selector_link_proposal_citation,
    top_chunk,
)
from cipher.api.agent.deps import Attachment, ChatDeps
from cipher.api.services.global_search import images_matching_text
from cipher.names import AddressAgreement, Level, address_name_agreement, compare_names, is_role_address
from cipher.schemas._base.common import SortOrder
from cipher.schemas._base.review import ReviewStatus
from cipher.schemas.content.email import EmailCategory, EmailCountGroupBy, EmailCountRequest, MessageState
from cipher.schemas.content.image import ImageSimilaritySearchRequest
from cipher.schemas.content.results import CaptureMonths
from cipher.schemas.content.search import ChunkFilters, ChunkSortField, GraphExpand, RetrievalMode, RetrievalQuery
from cipher.schemas.graph.entity import (
    Entity,
    EntitySearchResult,
    RelatedEntitySearchParameters,
    RelatedEntitySort,
    entity_label,
)
from cipher.schemas.graph.entity_match import EntityMatchCreate, EntityMatchMethod
from cipher.schemas.graph.entity_relationship import TopConnectionsRequest, TraversalDirection
from cipher.schemas.graph.event import Event, EventSearchParameters, EventType
from cipher.schemas.graph.ontology import EntityType, RelationshipType, SelectorType, WeightedRelationshipType
from cipher.schemas.identity.face import DEFAULT_FACE_SIMILARITY, FaceSimilarityResult, FaceSimilaritySearchRequest
from cipher.schemas.ingestion.dataset import DatasetsRequest
from cipher.schemas.interaction.chat import ChatAutonomy, CitationCopy

_MAX_FILE_CHARS = 6000
_MAX_HOPS = 3
# Each passage carries a ~700-char excerpt; more per call crowds a small model's context.
_MAX_PASSAGES = 12
# Left out of searches by default. Not Gmail's "updates" tab: it also files bills, itineraries and security codes.
PROMOTION_SOURCE_TAGS = (EmailCategory.PROMOTIONS, EmailCategory.SOCIAL, EmailCategory.FORUMS)
SPAM_MESSAGE_STATES = (MessageState.SPAM,)
STOP_REPEATING = "STOP searching"
CHECK_IN = "Check in"
CHECK_IN_FILES = 50


def _selector_candidates(value: str) -> list[str]:
    """`value` as typed plus every normalized selector pyselectors finds in it."""
    return list(dict.fromkeys([value.strip(), *(s.normalized_value for s in extract_selectors(value))]))


async def _entity_ref(ctx: RunContext[ChatDeps], ref: str) -> str:
    """An entity id, or the id of the selector entity for a raw email / phone / handle."""
    if await ctx.deps.entities.get_entity(ref) is not None:
        return ref
    for candidate in _selector_candidates(ref):
        entity = await ctx.deps.entities.search_by_selector(dataset_id=ctx.deps.dataset_id, normalized_value=candidate)
        if entity is not None:
            return entity.id
    raise ModelRetry(f"{ref!r} is not a known entity id or selector value. Look it up with `search_entity` first.")


async def _entity_refs(ctx: RunContext[ChatDeps], refs: list[str] | None) -> list[str] | None:
    return [await _entity_ref(ctx, r) for r in refs] if refs else None


_CHART_NOTE = (
    "The chart is shown to the user above your answer with every number in it: do not list the numbers; "
    "give the two or three things it shows (peaks, gaps, who stands out) in a few sentences."
)


async def _copies(ctx: RunContext[ChatDeps], text_ids: list[str]) -> dict[str, list[CitationCopy]]:
    """Per text, the files holding it that this chat can read, earliest first, with their dataset names."""
    readable = ctx.deps.access.scope(None)
    cards = await ctx.deps.extracted_text.get_copy_cards(
        text_ids=sorted(set(text_ids)), dataset_ids=None if readable is None else frozenset(readable)
    )
    names: dict[str, str | None] = {}
    for dataset_id in {card.dataset_id for copies in cards.values() for card in copies}:
        dataset = await ctx.deps.datasets.get_dataset_by_id(dataset_id)
        names[dataset_id] = dataset.name if dataset else None
    return {
        text_id: [
            CitationCopy(
                file_id=card.file_id,
                display_name=card.display_name,
                dataset_name=names[card.dataset_id],
                date=card.date,
            )
            for card in copies
        ]
        for text_id, copies in cards.items()
    }


async def _names(ctx: RunContext[ChatDeps], entity_ids: list[str]) -> str:
    entities = [await ctx.deps.entities.get_entity(entity_id) for entity_id in entity_ids]
    return ", ".join(
        entity_label(entity.display_name) if entity else entity_id
        for entity, entity_id in zip(entities, entity_ids, strict=True)
    )


async def _chart(
    ctx: RunContext[ChatDeps],
    *,
    title: str,
    kind: Literal["time", "ranking"],
    unit: str,
    people: list[str] | None = None,
    sent_from: list[str] | None = None,
    sent_to: list[str] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    """The caption of a chart the browser draws from a tool's counts: what was counted, and over what."""
    scope = []
    for label, refs in (("with", people), ("from", sent_from), ("to", sent_to)):
        if refs:
            scope.append(f"{label} {await _names(ctx, refs)}")
    if date_from or date_to:
        scope.append(f"{date_from or 'start'} to {date_to or 'latest'}")
    datasets = await ctx.deps.datasets.get_datasets(
        DatasetsRequest(limit=100), accessible_ids=ctx.deps.access.dataset_ids
    )
    names = [dataset.name for dataset in datasets.data if dataset.has_access]
    more = f" +{len(names) - 3} more" if len(names) > 3 else ""
    scope.append(f"{'dataset' if len(names) == 1 else 'datasets'}: {', '.join(names[:3])}{more}")
    return {"title": title, "scope": " · ".join(scope), "kind": kind, "unit": unit}


async def search_text(
    ctx: RunContext[ChatDeps],
    query: str = "",
    mode: RetrievalMode = RetrievalMode.HYBRID,
    entity_ids: list[str] | None = None,
    names: list[str] | None = None,
    connected_hops: int = 0,
    selector_type: SelectorType | None = None,
    sent_from: list[str] | None = None,
    sent_to: list[str] | None = None,
    participants: list[str] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    filetype_group: Literal["document", "email", "image", "table", "code"] | None = None,
    tags: list[str] | None = None,
    include_promotions_and_spam: bool = False,
    sort_by: ChunkSortField = ChunkSortField.SCORE,
    limit: int = 8,
) -> dict:
    """Search what documents and emails say: rank passages by `query`, narrow by people, addresses, dates and tags.

    All filters combine (AND). Returns `searched`, the number of matching files (`total`) and the
    best passages as `citations` (long `snippet`s; `read_file` one for its full text).

    - `query` -- words that would appear in the answer: the topic and synonyms ("loan owe pay back
      borrowed"), not a person's name (filter people instead). Empty = browse what the filters
      match, newest first ("latest emails from X").
    - `mode` -- "keyword" (exact words, names, codes, ids), "semantic" (the idea, paraphrase),
      "hybrid" (both; default). `sort_by="date_created"` = newest first even with a `query`.
    - `entity_ids` -- ONE person/org/place/selector (id from search_entity, or a raw email/phone) plus
      addresses the user confirmed are theirs: text naming it, or mail it sent/received.
    - `names` -- search_entity's `nameGroup.value`; matches the name as written, resolved or not.
    - `connected_hops` (0-3) -- widen `entity_ids` to everyone within N relationship hops.
    - `selector_type` -- only text containing that kind of identifier (phone, crypto_address...).
    - `sent_from` / `sent_to` (to/cc/bcc) / `participants` (all of them on the email) -- entity
      ids or raw addresses. `date_from` / `date_to` -- inclusive YYYY-MM-DD, sent or authored.
    - `filetype_group` -- "email", "document", "image" (text read off it, or its AI summary), "table" or "code"
      (source code: found through its AI summary); `tags` -- files labelled with any of these.
    - `include_promotions_and_spam` -- promotions / social / forums mail and spam are left out unless true: set
      it for questions about marketing, vendors, newsletters or spam, or when nothing else turns up.

    Passages, not totals: "who most" -> search_graph; activity over time -> timeline.
    """
    seed_ids = await _entity_refs(ctx, entity_ids) or []
    text = query.strip()
    if text:
        text = await _without_filtered_names(ctx, text=text, names=names or [], entity_ids=seed_ids)
    if repeats := _earlier_identical_calls(ctx):
        return {
            "note": f"{STOP_REPEATING}: you have run this exact search before. Answer now from the results you "
            "already have (say what you couldn't find)."
            if repeats > 1
            else "You already ran this exact search. Change the words or mode, drop a filter, or read_file a "
            "promising hit -- or answer if you have enough."
        }
    filters = ChunkFilters(
        dataset_ids=ctx.deps.dataset_ids,
        selector_types=[selector_type] if selector_type else None,
        sent_from=await _entity_refs(ctx, sent_from),
        sent_to=await _entity_refs(ctx, sent_to),
        participants=await _entity_refs(ctx, participants),
        date_from=date_from,
        date_to=date_to,
        filetype_groups=[filetype_group] if filetype_group else None,
        tags=tags or None,
        exclude_source_tags=None if include_promotions_and_spam else list(PROMOTION_SOURCE_TAGS),
        exclude_message_states=None if include_promotions_and_spam else list(SPAM_MESSAGE_STATES),
    )
    graph_expand = None
    if seed_ids or names:
        hops = max(0, min(connected_hops, _MAX_HOPS - 1))
        # The first hop always crosses `has_selector` (a person -> their addresses/phones),
        # so hop 0 = the identity itself; each further hop follows any meaningful edge.
        graph_expand = GraphExpand(
            seed_entity_ids=seed_ids,
            seed_names=names or [],
            max_depth=hops + 1,
            relationship_types=[RelationshipType.HAS_SELECTOR] if hops == 0 else None,
        )
    # No words to rank by: a browse of what the filters match, newest first.
    sort_by = sort_by if text else ChunkSortField.DATE

    embedding = None
    if text and mode != RetrievalMode.KEYWORD:
        try:
            embedding = await ctx.deps.embedding_model.infer(text=text, task="retrieval")
        except Exception as exc:  # noqa: BLE001 -- degrade to keyword rather than fail the turn
            raise ModelRetry(f"Semantic search failed ({type(exc).__name__}); retry with mode='keyword'.") from exc
        if embedding is None:
            raise ModelRetry("The embedding model is unavailable; retry with mode='keyword'.")
    try:
        result = await ctx.deps.chunks.search(
            RetrievalQuery(
                mode=mode,
                text=text or None,
                embedding=embedding,
                filters=ctx.deps.access.scoped(filters),
                graph_expand=graph_expand,
                sort_by=sort_by,
                limit=max(1, min(limit, _MAX_PASSAGES)),
            )
        )
    except ValueError as exc:
        raise ModelRetry(str(exc)) from exc
    chunks = [top_chunk(r) for r in result.data]
    copies = await _copies(ctx, [chunk.text_id for chunk in chunks if chunk.text_id and chunk.copy_count > 1])
    out: dict = {
        "searched": {
            "query": text or None,
            "mode": mode.value if text else "browse",
            "sortBy": sort_by.value,
            "promotionsAndSpamHidden": not include_promotions_and_spam,
        },
        "total": result.total,
        "citations": [
            chunk_citation(chunk, copies=copies.get(chunk.text_id) if chunk.text_id else None) for chunk in chunks
        ],
        "openAll": await _open_all(ctx, text=text, mode=mode, filters=filters, graph_expand=graph_expand),
    }
    if not result.data:
        out["note"] = (
            "Nothing matched. Try other words or mode, or drop a filter -- people are often named "
            "differently (first name, nickname, address) or not at all in their own emails."
            + (
                ""
                if include_promotions_and_spam
                else " Promotions and spam were left out; include_promotions_and_spam=true searches them too."
            )
        )
    elif result.total > CHECK_IN_FILES and ctx.deps.autonomy == ChatAutonomy.GUIDED and not _checked_in(ctx):
        out["note"] = (
            f"{CHECK_IN}: {result.total} files match -- more than you can read, so the analyst decides how to go "
            "on. Call plan now (other tools are paused until they answer) with 2-4 narrower searches drawn from "
            "these results: a sharper angle, or the words of a period, person, sender or subject you see in them. "
            "They can approve, edit or drop each one, and can also open the full list below your answer."
        )
    return out


def this_turn(ctx: RunContext[ChatDeps]) -> list[ModelMessage]:
    """The messages since the analyst's latest prompt."""
    starts = [
        index
        for index, message in enumerate(ctx.messages)
        if isinstance(message, ModelRequest) and any(isinstance(part, UserPromptPart) for part in message.parts)
    ]
    return ctx.messages[starts[-1] :] if starts else ctx.messages


def awaiting_check_in(ctx: RunContext[ChatDeps]) -> bool:
    """Whether the agent was told to check in this turn and the analyst hasn't been asked yet."""
    messages = this_turn(ctx)
    rejected = {
        part.tool_call_id
        for message in messages
        for part in message.parts
        if isinstance(part, ToolReturnPart) and part.outcome == "retried"
    }
    raised = asked = False
    for message in messages:
        for part in message.parts:
            raised |= (
                isinstance(part, ToolReturnPart) and part.outcome == "success" and CHECK_IN in part.model_response_str()
            )
            asked |= (
                raised
                and isinstance(part, ToolCallPart)
                and part.tool_name in ("ask_user", "plan")
                and part.tool_call_id not in rejected
            )
    return raised and not asked


def _checked_in(ctx: RunContext[ChatDeps]) -> bool:
    """Whether this turn already asked the analyst, or was already told to (one check-in per turn)."""
    return any(
        (isinstance(part, ToolCallPart) and part.tool_name in ("ask_user", "plan"))
        or (isinstance(part, ToolReturnPart) and CHECK_IN in part.model_response_str())
        for message in this_turn(ctx)
        for part in message.parts
    )


async def _open_all(
    ctx: RunContext[ChatDeps],
    *,
    text: str,
    mode: RetrievalMode,
    filters: ChunkFilters,
    graph_expand: GraphExpand | None,
) -> dict:
    """The search as the text-search page runs it, so the user can open every match, not just these few."""
    labels = []
    for entity_id in graph_expand.seed_entity_ids if graph_expand else []:
        entity = await ctx.deps.entities.get_entity(entity_id)
        labels.append(entity_label(entity.display_name) if entity else entity_id)
    labels += graph_expand.seed_names if graph_expand else []
    dataset_ids = ctx.deps.access.dataset_ids
    return {
        "query": text,
        "mode": mode.value,
        "datasetIds": sorted(dataset_ids) if dataset_ids is not None else None,
        "filters": filters.model_dump(mode="json", by_alias=True, exclude_none=True, exclude={"dataset_id"}),
        "graphExpand": graph_expand.model_dump(mode="json", by_alias=True) if graph_expand else None,
        "graphExpandLabel": ", ".join(labels) or None,
    }


def _earlier_identical_calls(ctx: RunContext[ChatDeps]) -> int:
    """How many earlier calls to this tool had exactly these arguments -- small models loop on one search."""
    calls = [
        part
        for message in ctx.messages
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ToolCallPart) and part.tool_name == ctx.tool_name
    ]
    current = next((part for part in calls if part.tool_call_id == ctx.tool_call_id), None)
    if current is None:
        return 0
    return sum(
        part.args_as_dict() == current.args_as_dict() for part in calls if part.tool_call_id != current.tool_call_id
    )


async def _without_filtered_names(
    ctx: RunContext[ChatDeps], *, text: str, names: list[str], entity_ids: list[str]
) -> str:
    """`text` minus the names already applied as filters -- a name in every hit's text drowns out the topic."""
    filtered = list(names)
    for entity_id in entity_ids:
        if (entity := await ctx.deps.entities.get_entity(entity_id)) is not None and entity.display_name:
            filtered.append(entity.display_name)
    tokens = {token for name in filtered for token in re.findall(r"\w+", name.lower()) if len(token) > 1}
    if not tokens:
        return text
    pattern = rf"\b(?:{'|'.join(map(re.escape, sorted(tokens, key=len, reverse=True)))})(?:'s)?\b"
    stripped = " ".join(re.sub(pattern, " ", text, flags=re.IGNORECASE).split())
    return stripped if re.search(r"\w", stripped) else text


def _span(first: datetime | date | str | None, last: datetime | date | str | None) -> str | None:
    """`first → last` as days (months stay as given); a single value when both are the same."""
    days = [
        d.date().isoformat() if isinstance(d, datetime) else d if isinstance(d, str) else d.isoformat()
        for d in (first, last)
        if d
    ]
    return " → ".join(dict.fromkeys(days)) or None


def _day_range(date_from: date | None, date_to: date | None) -> tuple[datetime | None, datetime | None]:
    """Inclusive days as UTC datetimes, `to` exclusive (the start of the day after `date_to`)."""
    start = datetime.combine(date_from, time.min, tzinfo=UTC) if date_from else None
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC) if date_to else None
    return start, end


async def describe_data(ctx: RunContext[ChatDeps]) -> dict:
    """What this collection holds: datasets, kinds of files, what can't be searched, dates, people, places, mail flows.

    Dates are both when content was written or sent and when photos were taken.
    Call it first for broad questions ("what is this", "where do I start", "who matters") or when you
    don't yet know whether the data is mail, documents, photos or a mix. The collection may be one
    person's account, many mailboxes from a server, a hard drive or a document share -- describe it
    from these facts, never assume an owner. `notSearchable` lists files text search can't reach
    (neither extracted text nor an AI summary: archives, audio, unsummarized code or images...). For how files are organised, use
    `search_files` with no arguments.
    """
    profile = await ctx.deps.dataset_profiles.get_merged(dataset_ids=ctx.deps.dataset_ids)
    coverage, event_count = await ctx.deps.contents()
    photos = (
        await ctx.deps.images.capture_months(datasets=ctx.deps.dataset_ids)
        if await ctx.deps.file_count("image")
        else CaptureMonths()
    )
    datasets = await ctx.deps.datasets.get_datasets(
        DatasetsRequest(limit=100), accessible_ids=ctx.deps.access.dataset_ids
    )
    months = sorted(profile.date_histogram, key=lambda bucket: -bucket.files)
    out: dict = {
        "datasets": [dataset.name for dataset in datasets.data if dataset.has_access],
        "files": {group.filetype_group: group.file_count for group in coverage},
        "notSearchable": [
            f"{group.file_count - group.searchable_count} of {group.file_count} {group.filetype_group} files"
            for group in coverage
            if group.searchable_count < group.file_count
        ],
        "contentDates": _span(
            *(
                (profile.date_histogram[0].month, profile.date_histogram[-1].month)
                if profile.date_histogram
                else (None, None)
            )
        ),
        "busiestMonths": [f"{bucket.month}: {bucket.files} files" for bucket in months[:6]],
        "events": event_count,
        "photosTaken": {
            "span": _span(photos.months[0].month, photos.months[-1].month),
            "busiestMonths": [f"{m.month}: {m.files}" for m in sorted(photos.months, key=lambda m: -m.files)[:6]],
            "withoutCaptureDate": photos.undated,
        }
        if photos.months
        else None,
        "topMailFlows": [f"{c.src_name} -> {c.dst_name}: {c.emails} emails" for c in profile.top_correspondents[:10]],
        "topPlaces": [f"{p.display_name} ({p.files} files)" for p in profile.top_places[:8]],
        "topIdentifiers": [f"{s.display_name} ({s.files} files)" for s in profile.top_selectors[:8]],
        "citations": [profile_entity_citation(entity) for entity in profile.top_people_orgs[:12]],
        "note": "People and orgs are ranked in `citations` (snippet = files mentioning them, promotions and spam excluded). "
        "Don't call anyone the owner; say whose data it appears to be only from evidence such as most mail "
        "being sent from one address. Mention what can't be searched if it matters to the question.",
    }
    if profile.unprofiled_dataset_ids:
        out["note"] += (
            f" {len(profile.unprofiled_dataset_ids)} dataset(s) have no profile yet, so the lists are partial."
        )
    return out


async def _folders(ctx: RunContext[ChatDeps], path: str | None) -> dict:
    """The subfolders of `path`, largest first; from the top, skips lone folders down to where the files branch."""
    current = await ctx.deps.absolute(path or "/")
    for _ in range(16):
        listing = await ctx.deps.files.folder_summary(dataset_ids=ctx.deps.dataset_ids, path=current)
        folders, folder_count, loose = listing.folders, listing.folder_count, listing.loose_files
        if path or folder_count != 1 or loose:
            break
        current = folders[0].path
    out: dict = {
        "path": await ctx.deps.relative(current.rstrip("/") + "/"),
        "folders": [
            {
                "path": await ctx.deps.relative(folder.path),
                "files": folder.file_count,
                "kinds": folder.filetype_group_counts,
                "fileDates": _span(folder.date_first, folder.date_last),
            }
            for folder in folders
        ],
        "filesDirectlyHere": loose,
    }
    if folder_count > len(folders):
        out["foldersNote"] = f"Showing the {len(folders)} largest of {folder_count} folders."
    return out


async def search_files(
    ctx: RunContext[ChatDeps],
    name: str | None = None,
    folder: str | None = None,
    filetype_group: str | None = None,
    extensions: list[str] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 15,
) -> dict:
    """Search files by what they are, not what they say: name, folder, kind or extension, and file date.

    - `name` -- text anywhere in the filename or folder path ("lease", "passport", "backup", "password").
    - `folder` -- only files under this folder (a path from `folders`, starting at "/").
    - `filetype_group` -- e.g. "document", "email", "image", "table", "archive", "video", "audio", "code".
    - `extensions` -- e.g. ["xlsx", "csv"], ["kdbx"], ["pst", "ost"].
    - `date_from` / `date_to` -- the file's own timestamp (YYYY-MM-DD, inclusive), not when an email was sent.
    Returns how many match (`total`) and the newest as `citations` (`fileId` works with `read_file` when
    the file has text). With a `folder`, or no arguments at all, it also lists that folder's subfolders
    (`folders`, largest first): folder names often say what a collection is (a mailbox per person,
    "Taxes", a phone's DCIM, a trash folder). Paths start at the collection's top folder ("/"). To search
    what files say, use `search_text`.
    """
    start, end = _day_range(date_from, date_to)
    found = await ctx.deps.files.find_files(
        dataset_ids=ctx.deps.dataset_ids,
        name=name.strip() if name else None,
        path_prefix=await ctx.deps.absolute(folder) if folder else None,
        filetype_groups=[filetype_group] if filetype_group else None,
        filetypes=[extension.lstrip(".") for extension in extensions] if extensions else None,
        date_from=start,
        date_to=end,
        limit=max(1, min(limit, 30)),
    )
    out: dict = {
        "total": found.total,
        "citations": [
            file_citation(file, path=await ctx.deps.relative(file.path or file.filename)) for file in found.data
        ],
    }
    if folder or not (name or filetype_group or extensions or date_from or date_to):
        out |= await _folders(ctx, folder)
    if not found.data:
        out["note"] = "No files matched. Try a shorter name, another spelling, a folder from the top, or drop a filter."
    return out


async def search_entity(
    ctx: RunContext[ChatDeps],
    name: str | None = None,
    selector_value: str | None = None,
    entity_type: EntityType | None = None,
    limit: int = 5,
) -> dict:
    """Search people, organizations, places and identifiers by name or value.

    `name` fuzzy-matches display names and aliases. `selector_value` is an email / phone / handle /
    crypto address / passport / ... as written -- it is normalized for you (phones match best in
    +E.164). Each `citations` item's `targetId` is the entity id for the other tools' `entity_ids`,
    `sent_from`, `sent_to` and for `read_entity` / `search_graph`. For "who is X", follow with
    `read_entity` on the best match: these results are only names and types.

    For a `name`, `nameGroup` is how that name is written across the data, resolved or not:
    `value` (pass it to search_text's `names`), `mentions`, `files`, `unresolvedMentions`, and
    `pendingCandidates` (entities the resolver proposed, still awaiting review). `otherAddresses`
    lists addresses seen in headers under a similar name that don't belong to the best match
    (`entityId`, `address`, `names`, `emailCount`, `linkedTo`). When several different entities
    match the name, `choices` are ready to pass to `ask_user`; when one entity looks split in two
    (nearly the same name twice), `sameEntityIds` lists them to use together.
    """
    if not name and not selector_value:
        raise ModelRetry("Provide either `name` or `selector_value`.")
    dataset_id = ctx.deps.dataset_id
    found: list[Entity] = []
    for candidate in _selector_candidates(selector_value) if selector_value else []:
        entity = await ctx.deps.entities.search_by_selector(dataset_id=dataset_id, normalized_value=candidate)
        if entity is not None:
            found.append(entity)
    if name:
        for r in await ctx.deps.entities.search_by_name(
            dataset_id=dataset_id, query=name, limit=limit, entity_type=entity_type
        ):
            full = await ctx.deps.entities.get_entity(r.id)
            if full is not None:
                found.append(full)

    unique = list({entity.id: entity for entity in found}.values())[:limit]
    other_addresses = (
        await ctx.deps.mentions.header_addresses_for_name(
            name=name, dataset_id=dataset_id, exclude_owner=unique[0].id if unique else None
        )
        if name
        else []
    )
    # An address that spells someone else ("gwexley04" for Theodore) isn't a lead for this name, nor is a
    # shared mailbox that sends under the recipient's name ("Greg Wexley <info@cvent.com>").
    other_addresses = [
        row
        for row in other_addresses
        if not is_role_address(row.address)
        and address_name_agreement(row.address, [n for n in (name, *(e.display_name for e in unique[:1])) if n])
        != AddressAgreement.CONFLICT
    ]
    name_group = await ctx.deps.mentions.name_group(name=name, dataset_id=dataset_id) if name else None
    out: dict = {
        "citations": [entity_citation(entity) for entity in unique],
        "nameGroup": to_jsonable_python(name_group, by_alias=True),
        "otherAddresses": to_jsonable_python(other_addresses, by_alias=True),
    }
    # Small models follow an in-result hint far more reliably than the system prompt.
    notes = []
    groups = _same_name_groups(name, unique) if name else []
    if len(groups) >= 2:
        out["choices"] = await _choices(ctx, [entity for group in groups for entity in group])
        if ctx.deps.autonomy == ChatAutonomy.GUIDED and not _checked_in(ctx):
            notes.append(
                f"{CHECK_IN}: {len(groups)} different entities are named {name!r}. Unless the question already says "
                "which, call ask_user now with these `choices` as the options (multiple=true if the analyst might "
                "mean more than one); other tools are paused until they answer."
            )
        else:
            notes.append(
                f"{len(groups)} different entities are named {name!r}. If the question doesn't say which, answer for "
                "the best match and name the others, or ask_user with these `choices` if the answer would differ."
            )
    elif groups and len(same := await _with_split_entries(ctx, groups[0])) > 1:
        groups[0] = same
        out["sameEntityIds"] = [entity.id for entity in groups[0]]
        kind = groups[0][0].entity_type
        if ctx.deps.autonomy == ChatAutonomy.GUIDED and not _checked_in(ctx):
            out["choices"] = await _choices(ctx, groups[0])
            notes.append(
                f"{CHECK_IN}: {len(groups[0])} entries carry nearly the same name -- probably one {kind} split "
                "across them. Call ask_user now with these `choices` (multiple=true), asking which are the same "
                f"{kind}; other tools are paused until they answer. Then use all the picked ids together."
            )
        else:
            notes.append(
                f"{len(groups[0])} entities carry nearly the same name -- probably one {kind} split across them. "
                "Pass all of `sameEntityIds` together as the filter, and after answering offer to "
                "propose(change='merge') them."
            )
    if name_group and name_group.unresolved_mentions:
        notes.append(
            f"{name_group.unresolved_mentions} mentions of {name_group.value!r} aren't resolved to one entity "
            "yet. Don't wait on that: search with names=[nameGroup.value] (plus the best entity and any addresses "
            "that are clearly theirs). Mention afterwards that the name group is pending review."
        )
    if other_addresses:
        notes.append(
            "If the user already said which addresses belong to whom, just do that -- don't ask about these. "
            "Otherwise answer first, then list otherAddresses (address, email count, linked to) and offer to include "
            "them; flag any linked to a different person as a possible resolution error. If the user says one is "
            "theirs for good, use propose(change='link_addresses') (it only proposes)."
        )
    if notes:
        out["note"] = " ".join(notes)
    return out


async def _with_split_entries(ctx: RunContext[ChatDeps], group: list[Entity]) -> list[Entity]:
    """`group` plus entries whose names agree strongly with its first ("Wexley, Greg" for "Greg T. Wexley")."""
    known = {entity.id for entity in group}
    more = [
        await ctx.deps.entities.get_entity(entry["entityId"])
        for entry in await _split_entries(ctx, group[0])
        if entry["entityId"] not in known
    ]
    return [*group, *(entity for entity in more if entity)]


def _same_name_groups(name: str, entities: list[Entity]) -> list[list[Entity]]:
    """People/orgs carrying every word of `name`, grouped by how strongly their names agree.

    Names that agree strongly ("Greg T. Wexley" / "Greg T Wexley": likely one entity split in two) share a
    group; different groups are different names.
    """
    words = set(re.findall(r"\w+", name.lower()))
    groups: list[list[Entity]] = []
    for entity in entities:
        if entity.entity_type not in (EntityType.PERSON, EntityType.ORGANIZATION) or not entity.display_name:
            continue
        if not words <= set(re.findall(r"\w+", " ".join([entity.display_name, *entity.aliases]).lower())):
            continue
        group = next(
            (
                g
                for g in groups
                if g[0].entity_type == entity.entity_type
                and compare_names(g[0].display_name or "", entity.display_name).level >= Level.STRONG
            ),
            None,
        )
        if group is None:
            groups.append([entity])
        else:
            group.append(entity)
    return groups


async def _choices(ctx: RunContext[ChatDeps], entities: list[Entity]) -> list[dict]:
    """Ask-ready options: each entity's name with its type, a couple of addresses and aliases."""
    addresses: dict[str, list[str]] = {}
    for owned in await ctx.deps.entities.owned_selectors([entity.id for entity in entities]):
        addresses.setdefault(owned.owner_id, []).append(owned.display_name)
    return [
        {
            "id": entity.id,
            "href": f"/entities/{entity.id}",
            "label": entity.display_name,
            "detail": " · ".join(
                part
                for part in (
                    str(entity.entity_type),
                    ", ".join(addresses.get(entity.id, [])[:2]),
                    ", ".join(entity.aliases[:2]),
                )
                if part
            ),
        }
        for entity in entities
    ]


async def search_graph(
    ctx: RunContext[ChatDeps],
    entity_ids: list[str],
    relationship_type: RelationshipType | None = None,
    direction: TraversalDirection = TraversalDirection.BOTH,
    date_from: date | None = None,
    date_to: date | None = None,
    depth: int = 1,
    limit: int = 15,
    show_chart: bool = False,
) -> dict:
    """Search the knowledge graph from some entities: who/what they connect to, strongest first.

    `entity_ids`: ids from `search_entity`, or raw emails / phones / handles -- it works before entity
    resolution, and a person includes their resolved addresses.
    - Who someone emails / talks to / deals with most: leave `relationship_type` empty to rank every
      kind of link, or pick one (the ontology in your instructions marks each with what its [weight]
      counts and whether it is directed ->). `direction` for directed links: "out" = the seeds are
      the source (who X emails), "in" = the target (who emails X), "both" = either.
    - With `date_from` / `date_to` (YYYY-MM-DD) it ranks by emails in that period instead of all-time
      totals (`relationship_type` emailed or empty).
    - Links without a weight (employed_by, member_of, participant_in, ...) come back as `nodes` and
      `edges`; `depth` 2-3 walks further out (participant_in with depth 2 = everyone at the same events, for
      events an analyst added to the graph; use search_events for the rest).
    Ranked results are `citations` (`score` = weight or email count). For activity over time use `timeline`.
    `show_chart`: also draw the ranking as a bar chart for the analyst (when they ask for a chart, graph,
    visual or something for a report). The chart is drawn from these counts; don't repeat every number.
    """
    seeds = await _entity_refs(ctx, entity_ids) or []
    if not seeds:
        raise ModelRetry("Pass at least one entity id or address in `entity_ids`.")
    limit = max(1, min(limit, 100))
    if (date_from or date_to) and relationship_type in (None, RelationshipType.EMAILED):
        group_by, people = {
            TraversalDirection.OUT: (EmailCountGroupBy.RECIPIENT, {"sent_from": seeds}),
            TraversalDirection.IN: (EmailCountGroupBy.SENDER, {"sent_to": seeds}),
            TraversalDirection.BOTH: (EmailCountGroupBy.CORRESPONDENT, {"participants": seeds}),
        }[direction]
        counts = await ctx.deps.mentions.count_emails(
            ctx.deps.access.scoped(
                EmailCountRequest(
                    dataset_id=ctx.deps.dataset_id,
                    date_from=date_from,
                    date_to=date_to,
                    group_by=group_by,
                    limit=limit,
                    **people,
                )
            )
        )
        out = {
            "totalEmails": counts.total_emails,
            "citations": [email_count_citation(bucket) for bucket in counts.buckets],
            "note": "Answer with the top 3-5 as a ranked list: name -- email count (date span). Each message "
            "is counted once even if it is in several mailboxes.",
        }
        if show_chart:
            title = {
                TraversalDirection.OUT: "Who {} emailed most",
                TraversalDirection.IN: "Who emailed {} most",
                TraversalDirection.BOTH: "Who {} exchanged most emails with",
            }[direction].format(await _names(ctx, seeds))
            out["chart"] = await _chart(
                ctx, title=title, kind="ranking", unit="emails", date_from=date_from, date_to=date_to
            )
            out["note"] = _CHART_NOTE
        return to_jsonable_python(out)
    if relationship_type is None or relationship_type in set(WeightedRelationshipType):
        result = await ctx.deps.graph.top_connections(
            TopConnectionsRequest(
                entity_ids=seeds,
                relationship_types=[relationship_type] if relationship_type else None,
                direction=direction,
                dataset_id=ctx.deps.dataset_id,
                limit=limit,
            )
        )
        out = {
            "seeds": [seed.display_name for seed in result.seeds],
            "citations": [connection_citation(connection) for connection in result.connections],
            "edgesWithoutDirection": result.edges_without_direction,
            "note": "Answer with the top few as a ranked list: name -- weight. Weights are all-time totals.",
        }
        if show_chart:
            seed_names = ", ".join(entity_label(seed.display_name) for seed in result.seeds)
            emailed = relationship_type == RelationshipType.EMAILED
            title = (
                f"Who {seed_names} emails most, all time"
                if emailed
                else f"Strongest connections of {seed_names}"
                + (f" ({relationship_type.value.replace('_', ' ')})" if relationship_type else "")
                + ", all time"
            )
            out["chart"] = await _chart(ctx, title=title, kind="ranking", unit="emails" if emailed else "weight")
            out["note"] = _CHART_NOTE
        return to_jsonable_python(out)
    depth = max(1, min(depth, _MAX_HOPS))
    graphs = [
        await ctx.deps.graph.neighbors(entity_id=seed, relationship_types=[relationship_type])
        if depth == 1
        else await ctx.deps.graph.traverse(
            start_entity_id=seed, max_depth=depth, relationship_types=[relationship_type]
        )
        for seed in seeds
    ]
    nodes = {node.id: node for graph in graphs for node in graph.nodes}
    edges = {edge.id: edge for graph in graphs for edge in graph.edges}
    return to_jsonable_python(
        {"nodes": list(nodes.values())[: limit * 4], "edges": list(edges.values())}, by_alias=True
    )


async def search_events(
    ctx: RunContext[ChatDeps],
    query: str | None = None,
    entity_ids: list[str] | None = None,
    names: list[str] | None = None,
    event_type: EventType | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 15,
) -> dict:
    """Search dated events extracted from the data (trips, bookings, meetings, gatherings, deliveries), in date order.

    For "what happened when", trips and who met whom. `query` matches words in the title;
    `entity_ids` / `names` keep events a person or org took part in; `event_type` is one of travel,
    lodging, reservation, meeting, gathering, delivery, other. Events were extracted by a model and
    are incomplete: back them up with `search_text`. Their source files show as cards under your answer;
    never write ids in it.
    """
    start, end = _day_range(date_from, date_to)
    result = await ctx.deps.events.list_events(
        EventSearchParameters(
            dataset_ids=ctx.deps.dataset_ids,
            query=query or None,
            participant_entity_ids=await _entity_refs(ctx, entity_ids),
            participant_names=names or None,
            event_type=event_type,
            date_from=start,
            date_to=end,
            sort_order=SortOrder.ASC,
            limit=max(1, min(limit, 30)),
        )
    )
    out: dict = {"total": result.total, "citations": [event_citation(event) for event in result.data]}
    if not result.data:
        out["note"] = "No extracted events matched -- that doesn't mean nothing happened. Search the text too."
    return out


async def search_images(
    ctx: RunContext[ChatDeps],
    query: str | None = None,
    attachment: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    tags: list[str] | None = None,
    limit: int = 12,
) -> dict:
    """Search photos and images by what they show ("a boat", "a passport", "a receipt", "people at a beach").

    `query` describes the picture in plain English. Matches the pictures themselves and their AI summaries
    and OCR text; only images that clearly match come back, so an empty result means nothing looked like it. `attachment` is the number of an image the analyst
    attached instead: it finds look-alike pictures (same scene, same document, near copies); for the
    people in it use search_faces. `date_from` / `date_to` filter on when the photo was taken; `tags` on labels
    an analyst or model gave. Each citation's snippet has its tags, camera and GPS when known.
    """
    if attachment is not None:
        return await _images_like_attachment(ctx, attached=_attached_image(ctx, attachment), limit=limit)
    if not query:
        raise ModelRetry("Give `query` (what the picture shows) or `attachment` (an attached image's number).")
    start, end = _day_range(date_from, date_to)
    images = await images_matching_text(
        text=query,
        images=ctx.deps.images,
        image_model=ctx.deps.image_model,
        dataset_ids=ctx.deps.dataset_ids,
        date_from=start,
        date_to=end,
        tags=tags or None,
    )
    citations = [image_citation(image) for image in (images or [])[: max(1, limit)]]
    seen = {citation["targetId"] for citation in citations} | {citation.get("fileId") for citation in citations}
    described = [
        citation
        for citation in await _images_described(ctx, text=query, tags=tags, limit=limit)
        if citation["targetId"] not in seen and citation.get("fileId") not in seen
    ]
    citations = (citations + described)[: max(1, limit)]
    out: dict = {"total": len(citations), "citations": citations}
    if images is None:
        out["note"] = "Picture matching is unavailable right now (the image model isn't loaded); these matched by text."
    elif not citations:
        out["note"] = "No image clearly showed that, and no image's text or AI summary mentions it. Try simpler words."
    return out


async def _images_described(ctx: RunContext[ChatDeps], *, text: str, tags: list[str] | None, limit: int) -> list[dict]:
    """Images whose AI summary or OCR text has the words of `text` -- what picture matching alone misses.

    Keyword only: semantic ranking always returns the nearest images, and this should return clear matches.
    """
    result = await ctx.deps.chunks.search(
        RetrievalQuery(
            mode=RetrievalMode.KEYWORD,
            text=text,
            filters=ctx.deps.access.scoped(
                ChunkFilters(dataset_ids=ctx.deps.dataset_ids, filetype_groups=["image"], tags=tags or None)
            ),
            limit=max(1, limit),
        )
    )
    return [chunk_citation(top_chunk(r)) for r in result.data]


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)

# CLIP image-to-image similarity above which two pictures look alike (same scene, same document, a near copy).
LOOK_ALIKE_SIMILARITY = 0.8


def _attached_image(ctx: RunContext[ChatDeps], number: int) -> Attachment:
    attachments = ctx.deps.attachments or attachments_in(ctx.messages)
    attached = next((a for a in attachments if a.number == number), None)
    if attached is None or not attached.is_image:
        images = [a.number for a in attachments if a.is_image]
        raise ModelRetry(f"Attachment {number} isn't an image. Attached images: {images or 'none'}.")
    return attached


async def _images_like_attachment(ctx: RunContext[ChatDeps], *, attached: Attachment, limit: int) -> dict:
    """Look-alike images in the chat's datasets for an attached image."""
    embedding = await ctx.deps.image_model.infer_image(image_bytes=attached.data)
    if embedding is None:
        return {"note": "Image search is unavailable right now (the image model isn't loaded)."}
    similar = await ctx.deps.images.search_similar_images(
        ImageSimilaritySearchRequest(
            embedding=embedding,
            datasets=ctx.deps.dataset_ids,
            min_similarity=LOOK_ALIKE_SIMILARITY,
            limit=max(1, min(limit, 30)),
        )
    )
    out: dict = {"total": len(similar.data), "citations": [image_citation(image) for image in similar.data]}
    if not similar.data:
        out["note"] = "No look-alike image in the selected datasets."
    return out


async def search_faces(ctx: RunContext[ChatDeps], attachment: int, face: int | None = None, limit: int = 8) -> dict:
    """Find the people in an attached photo: each face in it is matched against the faces in the data.

    Faces are numbered left to right. Each face is searched on its own, and its matches stay under
    it, so several people in one photo are never mixed up. `face` searches just that one. With
    several faces and no `face`, every face is searched; if the question is about one person, ask the
    analyst which face (one option per face: its number, position and best match). A matched
    person's `entityId` opens them with read_entity.
    """
    attached = _attached_image(ctx, attachment)
    if ctx.deps.face_model is None or ctx.deps.faces is None:
        return {"note": "Face search is unavailable (the face model isn't loaded)."}
    picture = PILImage.open(BytesIO(attached.data)).convert("RGB")
    detected = sorted(await ctx.deps.face_model.infer_async(picture), key=lambda f: f["bbox"]["xmin"])
    if not detected:
        return {"faces": [], "note": "No face found in the attached image."}
    if face is not None and not 1 <= face <= len(detected):
        raise ModelRetry(f"The attached image has {len(detected)} face(s); `face` is 1-{len(detected)}.")
    chosen = [face] if face is not None else range(1, len(detected) + 1)
    faces, citations = [], []
    for number in chosen:
        embedding = detected[number - 1]["embedding"]
        matches = await _face_matches(ctx, embedding=embedding, limit=limit) if embedding is not None else []
        people: dict[str, dict] = {}
        for match in matches:
            if match.person_id and match.person_id not in people:
                people[match.person_id] = {"name": match.person_name or "unnamed person", "entityId": match.person_id}
        faces.append(
            {
                "face": number,
                "position": _position(number, count=len(detected)),
                "photosWithThisFace": len(matches),
                "people": list(people.values()),
            }
        )
        for match in matches:
            files = [
                file
                for file in await ctx.deps.images.get_files_for_image(match.image_id)
                if ctx.deps.access.allows(file.dataset_id)
            ]
            citations.append(face_citation(match, face_number=number, file_id=files[0].id if files else None))
    return {"facesInAttachment": len(detected), "faces": faces, "citations": citations}


async def _face_matches(ctx: RunContext[ChatDeps], *, embedding: list[float], limit: int) -> list[FaceSimilarityResult]:
    """This face's matches in the chat's datasets, one per image (closest first)."""
    if ctx.deps.faces is None:
        return []
    result = await ctx.deps.faces.search_similar_faces(
        FaceSimilaritySearchRequest(
            embedding=embedding, datasets=ctx.deps.dataset_ids, min_similarity=DEFAULT_FACE_SIMILARITY, limit=limit
        )
    )
    best: dict[str, FaceSimilarityResult] = {}
    for match in result.data:
        best.setdefault(match.image_id, match)
    return list(best.values())


def _position(number: int, *, count: int) -> str:
    """Where face `number` (numbered left to right) sits among the photo's `count` faces."""
    if count == 1:
        return "the only face"
    if number == 1:
        return "leftmost"
    if number == count:
        return "rightmost"
    return f"{number}{'nd' if number == 2 else 'rd' if number == 3 else 'th'} from the left"


async def read_file(
    ctx: RunContext[ChatDeps],
    file_id: str,
    start_offset: int | None = None,
    end_offset: int | None = None,
) -> dict:
    """Read a file's extracted text, optionally just the span [start_offset, end_offset); without text, its AI summary.

    Use after a search or a mention citation to see the full surrounding context
    rather than only the retrieved snippet. Long reads are truncated.
    """
    # Notes rather than ModelRetry: a turn that runs out of retries on one bad read loses everything else.
    if _earlier_identical_calls(ctx):
        return {"note": "You already read this exact span above. Use what you learned, read another span, or answer."}
    file = await ctx.deps.files.get_file_by_id(file_id=file_id)
    if file is None or not ctx.deps.access.allows(file.dataset_id):
        return {"note": f"No file {file_id!r} in the datasets this chat can read. Use a `fileId` from a result."}
    extracted = await ctx.deps.extracted_text.get_by_file_id(file_id) if file.text_id else None
    if extracted is None:
        summary = await ctx.deps.chunks.summary_for(content_key=file.text_id or file.sha256)
        if summary is None:
            return {"note": f"File {file_id!r} has no extracted text or AI summary (an archive, binary...). Skip it."}
        return {
            "fileId": file_id,
            "note": "It has no extracted text; this is its AI summary (what it is or shows, written by a model).",
            "summary": summary.text,
            "citations": [file_summary_citation(file, summary=summary.text)],
        }
    content = extracted.content
    span_start = start_offset if start_offset is not None else 0
    span_end = end_offset if end_offset is not None else len(content)
    text = content[span_start:span_end]
    truncated = len(text) > _MAX_FILE_CHARS
    return {
        "fileId": file_id,
        "startOffset": span_start,
        "endOffset": min(span_end, span_start + _MAX_FILE_CHARS),
        "totalChars": len(content),
        "truncated": truncated,
        "text": text[:_MAX_FILE_CHARS],
    }


async def read_attachment(ctx: RunContext[ChatDeps], number: int, start_offset: int = 0) -> dict:
    """Read on in an attached file: the message showed only its first part.

    `number` is the attachment's number, `start_offset` where to go on from (the message says where its part
    ended). A table's header rows lead each part.
    """
    attachments = ctx.deps.attachments or attachments_in(ctx.messages)
    attached = next((a for a in attachments if a.number == number), None)
    if attached is None:
        return {"note": f"No attachment {number}. Attached: {[a.number for a in attachments] or 'none'}."}
    content = await attachment_content(attached)
    if start_offset >= len(content.text):
        return {"note": f"Attachment {number} ends at character {len(content.text):,}: there is nothing after it."}
    start, text = text_from(content.text, start_offset)
    end = start + min(len(text), _MAX_FILE_CHARS)
    return {
        "number": number,
        "name": attached.name,
        "startOffset": start,
        "endOffset": min(end, len(content.text)),
        "totalChars": len(content.text),
        "text": text[:_MAX_FILE_CHARS],
    }


async def read_entity(ctx: RunContext[ChatDeps], entity_id: str) -> dict:
    """Open one entity: attributes, linked identifiers, mention counts, direct relationships and top mentions.

    Each `topMentions` item cites the file it was found in.
    """
    if not _UUID.fullmatch(entity_id.strip()):
        raise ModelRetry(
            f"{entity_id!r} isn't an entity id (an image or file id?). Entity ids come from `search_entity`, "
            "or from `people` in a search_faces result."
        )
    profile = await ctx.deps.entities.get_profile(entity_id.strip())
    if profile is None:
        raise ModelRetry(f"No entity found with id {entity_id!r}. Use `search_entity` to look one up.")
    visible = [m for m in profile.top_mentions if ctx.deps.access.accessible(m.dataset_ids)]
    copies = await _copies(ctx, [m.mentioned_id for m in visible if m.file_id is None])
    top_mentions = [c for m in visible if (c := mention_citation(m, copies=copies.get(m.mentioned_id)))]
    # Face ids are for the profile page, not the model (it has no face tool): a count, not 100+ uuids.
    out = to_jsonable_python(
        profile.model_copy(update={"top_mentions": [], "face_ids": []}), by_alias=True, exclude_none=True
    ) | {
        # The entity itself first, so the answer always links to what was opened.
        "citations": [entity_citation(profile.entity), *top_mentions],
        "faceCount": len(profile.face_ids),
    }
    if split := await _split_entries(ctx, profile.entity):
        out["sameNameEntries"] = [{"name": e["name"], "entityId": e["entityId"]} for e in split]
        # In the list the model reads anyway: a note alone is easy for a small model to skip.
        out["selectors"] = [
            *out.get("selectors", []),
            *({"displayName": value, "inOtherEntry": e["name"]} for e in split for value in e["selectors"]),
        ]
        entries = [
            profile.entity,
            *[e for e in [await ctx.deps.entities.get_entity(x["entityId"]) for x in split] if e],
        ]
        out["choices"] = await _choices(ctx, entries)
        # The other entries' selectors are in the answer, so the entries themselves are sources too.
        out["citations"] += [entity_citation(entry) for entry in entries[1:]]
        if ctx.deps.autonomy == ChatAutonomy.GUIDED and not _checked_in(ctx):
            out["note"] = (
                f"{CHECK_IN}: this {profile.entity.entity_type} looks split across {len(entries)} entries. Call ask_user "
                "now with these `choices` (multiple=true), asking which entries are the same "
                f"{profile.entity.entity_type}; other tools are paused until they answer. Then answer from the "
                "picked entries only: their `selectors` (marked `inOtherEntry`) and, for searches, all picked ids."
            )
        else:
            out["note"] = (
                f"{len(split)} other entr{'y' if len(split) == 1 else 'ies'} carry nearly the same name -- probably "
                f"this {profile.entity.entity_type} split across entries. Unless a name clearly belongs to someone "
                "else, count the `selectors` marked `inOtherEntry` as this one's too (say they're in separate "
                "entries), and offer to propose(change='merge')."
            )
    return out


def _picked_ids(ctx: RunContext[ChatDeps]) -> set[str] | None:
    """The ids the analyst ticked in this turn's question, if they answered one with picks."""
    for message in reversed(this_turn(ctx)):
        for part in message.parts:
            if (
                isinstance(part, ToolReturnPart)
                and part.tool_name == "ask_user"
                and isinstance(part.content, dict)
                and (ids := part.content.get("ids"))
            ):
                return set(ids)
    return None


async def _split_entries(ctx: RunContext[ChatDeps], entity: Entity) -> list[dict]:
    """Other people/organizations whose name agrees strongly with `entity`'s ("Wexley, Greg" for "Greg T. Wexley").

    Once the analyst has ticked which entries they mean, only those.
    """
    if entity.entity_type not in (EntityType.PERSON, EntityType.ORGANIZATION):
        return []
    if (picked := _picked_ids(ctx)) is not None:
        others = [await ctx.deps.entities.get_entity(entity_id) for entity_id in picked - {entity.id}]
        return [
            {"name": other.display_name, "entityId": other.id, "selectors": await _selector_names(ctx, other.id)}
            for other in others
            if other
        ]
    found: dict[str, EntitySearchResult] = {}
    for word in dict.fromkeys(re.findall(r"\w{3,}", entity.display_name or "")):
        for other in await ctx.deps.entities.search_by_name(
            dataset_id=ctx.deps.dataset_id, query=word, limit=25, entity_type=entity.entity_type
        ):
            found.setdefault(other.id, other)
    names = [name for name in [entity.display_name, *entity.aliases] if name]
    levels = {
        other.id: max(compare_names(name, other.display_name).level for name in names)
        for other in found.values()
        if other.id != entity.id and names
    }
    strong = sorted((i for i, level in levels.items() if level >= Level.STRONG), key=lambda i: -levels[i])
    entries = []
    for other_id in strong[:12]:
        entries.append(
            {
                "name": found[other_id].display_name,
                "entityId": other_id,
                "selectors": await _selector_names(ctx, other_id),
            }
        )
    return entries


async def _selector_names(ctx: RunContext[ChatDeps], entity_id: str) -> list[str]:
    """Up to 12 of the entity's selectors (addresses, numbers), by name."""
    selectors = await ctx.deps.entities.list_related(
        entity_id,
        RelatedEntitySearchParameters(entity_type=EntityType.SELECTOR, sort=RelatedEntitySort.NAME, limit=12, page=1),
    )
    return [related.entity.display_name for related in selectors.data if related.entity.display_name]


TimelineOf = Literal["emails", "events"]
TimelinePeriod = Literal["day", "month", "year"]


def _period_key(moment: datetime, period: TimelinePeriod) -> str:
    return {"day": moment.date().isoformat(), "month": moment.strftime("%Y-%m"), "year": str(moment.year)}[period]


async def timeline(
    ctx: RunContext[ChatDeps],
    of: TimelineOf = "emails",
    period: TimelinePeriod = "month",
    people: list[str] | None = None,
    sent_from: list[str] | None = None,
    sent_to: list[str] | None = None,
    event_type: EventType | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    show_chart: bool = False,
) -> dict:
    """Activity over time: how many emails or events per day, month or year.

    For "when", "how often", "busiest", "did it stop" and trends. `people` keeps emails a person is on
    (any of from/to/cc) or events they took part in; `sent_from` / `sent_to` narrow emails by direction;
    `event_type` narrows events. Ids from `search_entity`, or raw addresses. `date_from` / `date_to` are
    inclusive YYYY-MM-DD. Returns `periods` (`period`, `count`) in date order and the overall `total`.
    `show_chart`: also draw it as a bar chart for the analyst (when they ask for a chart, graph, visual or
    something for a report). The chart is drawn from these counts; don't repeat every number.
    """
    if of == "emails":
        counts = await ctx.deps.mentions.count_emails(
            ctx.deps.access.scoped(
                EmailCountRequest(
                    dataset_id=ctx.deps.dataset_id,
                    sent_from=await _entity_refs(ctx, sent_from),
                    sent_to=await _entity_refs(ctx, sent_to),
                    participants=await _entity_refs(ctx, people),
                    date_from=date_from,
                    date_to=date_to,
                    group_by=EmailCountGroupBy(period),
                    limit=500,
                )
            )
        )
        periods = sorted(((bucket.key, bucket.email_count) for bucket in counts.buckets), key=lambda kv: kv[0])
        total, capped = counts.total_emails, len(periods) >= 500
    else:
        start, end = _day_range(date_from, date_to)
        events: list[Event] = await ctx.deps.events.calendar_events(
            EventSearchParameters(
                dataset_ids=ctx.deps.dataset_ids,
                participant_entity_ids=await _entity_refs(ctx, people),
                event_type=event_type,
                date_from=start,
                date_to=end,
            )
        )
        tally: dict[str, int] = {}
        for event in events:
            key = _period_key(event.date_start, period)
            tally[key] = tally.get(key, 0) + 1
        periods, total, capped = sorted(tally.items()), len(events), len(events) >= 2000
    out: dict = {
        "of": of,
        "period": period,
        "total": total,
        "periods": [{"period": key, "count": count} for key, count in periods],
    }
    if show_chart and periods:
        what = f"{event_type.value.replace('_', ' ')} events" if of == "events" and event_type else of
        out["chart"] = await _chart(
            ctx,
            title=f"{what.capitalize()} per {period}",
            kind="time",
            unit=of,
            people=await _entity_refs(ctx, people),
            sent_from=await _entity_refs(ctx, sent_from),
            sent_to=await _entity_refs(ctx, sent_to),
            date_from=date_from,
            date_to=date_to,
        )
        out["note"] = _CHART_NOTE
    if not periods:
        out["note"] = f"No {of} matched these filters."
    elif capped:
        out["note"] = (
            "Only the first 2000 events were counted" if of == "events" else "Only the first 500 periods are listed"
        ) + "; narrow the dates (or use a longer period) for the full picture."
    return out


async def propose(
    ctx: RunContext[ChatDeps],
    change: Literal["merge", "link_addresses"],
    entity_id: str,
    other_ids: list[str],
    reason: str,
) -> dict:
    """Suggest a correction for the analyst to review. Changes NOTHING.

    - change="merge": `entity_id` and the one entity in `other_ids` are the same real person/org. The
      curated one (verified or a Persons record) is kept and the other folds into it.
    - change="link_addresses": the addresses in `other_ids` (address entity ids, or raw addresses --
      e.g. `otherAddresses` from search_entity) belong to the person/org `entity_id`.
    `reason` is one sentence of evidence for the analyst. Use it when the user says two are the same, or
    agrees an address is someone's / is wrongly linked. Returns a review button for the analyst.
    """
    if change == "merge":
        if len(other_ids) != 1:
            raise ModelRetry("A merge takes exactly one entity in `other_ids`.")
        return await _propose_merge(ctx, entity_a=entity_id, entity_b=other_ids[0], reason=reason)
    return await _propose_address_links(ctx, entity_id=entity_id, address_ids=other_ids, reason=reason)


async def _propose_address_links(
    ctx: RunContext[ChatDeps], *, entity_id: str, address_ids: list[str], reason: str
) -> dict:
    """File the selector-link suggestion: a review link to the entity's page, nothing changed."""
    entity = await ctx.deps.entities.get_entity(await _entity_ref(ctx, entity_id))
    if entity is None:
        raise ModelRetry(f"No entity {entity_id!r}. Look it up with `search_entity` first.")
    if entity.entity_type not in (EntityType.PERSON, EntityType.ORGANIZATION):
        raise ModelRetry(
            f"`entity_id` must be the person or organization that owns the addresses, not a "
            f"{entity.entity_type} ({entity.display_name}). Find the owner with search_entity(name=...) first."
        )
    selector_ids = await _entity_refs(ctx, address_ids) or []
    if not selector_ids:
        raise ModelRetry("Pass at least one address id in `other_ids`.")
    return {
        "citations": [selector_link_proposal_citation(entity, selector_ids, reason)],
        "note": "Nothing has been changed. Tell the user to use the 'Review & confirm' button below your "
        "answer to confirm or dismiss each address. Don't write the link or any URL yourself.",
    }


def _is_curated(entity: Entity) -> bool:
    """An analyst-curated identity (canonical / verified) -- the one that survives a merge."""
    return bool(not entity.is_provisional or entity.is_verified)


async def _propose_merge(ctx: RunContext[ChatDeps], *, entity_a: str, entity_b: str, reason: str) -> dict:
    """File (or find) a pending merge match: a review link to the duplicate's page, nothing changed."""
    a = await ctx.deps.entities.get_entity(await _entity_ref(ctx, entity_a))
    b = await ctx.deps.entities.get_entity(await _entity_ref(ctx, entity_b))
    if a is None or b is None:
        raise ModelRetry("Both entities must exist -- look them up with `search_entity` first.")
    if a.id == b.id:
        raise ModelRetry("Those are the same entity already.")
    if a.entity_type != b.entity_type or a.entity_type not in (EntityType.PERSON, EntityType.ORGANIZATION):
        raise ModelRetry("Only two people or two organizations can be merged.")
    if _is_curated(a) and _is_curated(b):
        return {
            "note": f"{a.display_name} and {b.display_name} are both curated identities; merging would delete "
            "one. Tell the user to combine them in Persons instead -- nothing was proposed."
        }
    keep, duplicate = (a, b) if _is_curated(a) or not _is_curated(b) else (b, a)
    dataset_id = (
        ctx.deps.dataset_id
        if ctx.deps.dataset_id in duplicate.dataset_ids
        else next(iter(duplicate.dataset_ids), ctx.deps.dataset_id)
    )
    if dataset_id is None:
        raise ModelRetry("Select a dataset first -- merge proposals are reviewed per dataset.")

    existing = next(
        (m for m in await ctx.deps.entity_matches.list_for_provisional(provisional_entity_id=duplicate.id)
         if m.entity_id == keep.id),
        None,
    )  # fmt: skip
    if existing is None:
        await ctx.deps.entity_matches.create_merge_match(
            EntityMatchCreate(
                dataset_id=dataset_id,
                entity_id=keep.id,
                provisional_entity_id=duplicate.id,
                similarity_score=0.5,
                match_method=EntityMatchMethod.ASSISTANT,
            )
        )
    elif existing.status != ReviewStatus.PENDING:
        return {
            "note": f"An analyst already {existing.status} merging {duplicate.display_name} into "
            f"{keep.display_name}. Tell the user; nothing was proposed."
        }
    return {
        "citations": [merge_proposal_citation(duplicate, keep, reason)],
        "note": "Nothing has been changed. Tell the user to use the 'Review & confirm' button below your answer "
        "to merge or keep them separate. Don't write the link or any URL yourself.",
    }


class PlannedSearch(BaseModel):
    """One search_text search the agent means to run, for the analyst to approve or edit first."""

    query: str = Field(min_length=1, description="Plain words, exactly as you will search them (no AND/OR, no quotes)")
    names: Annotated[list[str] | None, BeforeValidator(lambda value: [value] if isinstance(value, str) else value)] = (
        None
    )
    filetype_group: Literal["document", "email"] | None = None
    date_from: date | None = None
    date_to: date | None = None
    why: str | None = Field(default=None, description="A few words on what it should turn up")


async def plan(ctx: RunContext[ChatDeps], goal: str, searches: list[PlannedSearch | str]) -> dict:
    """Propose the search_text searches you mean to run and wait for the analyst to approve or edit them.

    Call it when a question needs two or more searches, or when a search result says to check
    in; skip it for a single lookup. 2-5 searches, in the order you'll run them, each written as
    the search_text arguments you'll use. The result is `{"searches": [...], "instead": "..."}`:
    run exactly the approved searches with their words and filters (the analyst may have edited
    or dropped some); when `instead` is set, do that instead.
    """
    if not 2 <= len(searches) <= 5:
        raise ModelRetry("Propose 2-5 searches, or skip plan and search directly.")
    if any(not (search if isinstance(search, str) else search.query).strip() for search in searches):
        raise ModelRetry("Every search needs its words in `query`; drop the ones you have no words for.")
    raise CallDeferred


class AskChoice(BaseModel):
    """One option the analyst can pick, e.g. one of several entities with the same name."""

    label: str = Field(description="What the analyst sees, e.g. a name")
    detail: str | None = Field(default=None, description="A short line that tells it apart from the others")
    id: str | None = Field(
        default=None, description="Only an entity or file id from a tool result (else leave empty); returned in `ids`"
    )
    href: str | None = Field(
        default=None, description="Copied from the tool result's choice, so the analyst can open it"
    )


async def ask_user(
    ctx: RunContext[ChatDeps], question: str, options: list[AskChoice | str], multiple: bool = False
) -> dict:
    """Ask the analyst to pick from options (or type their own) and wait for the answer.

    When the answer would be wrong without their choice (several entities share a name -- pass
    search_entity's `choices` as the options), or when a tool result says to check in. Otherwise
    answer with your best reading and say what you assumed. 2-12 options: plain strings for next
    steps, or {label, detail, id} for things to pick. `multiple=true` lets them pick several. The
    result is `{"answer": "...", "ids": [...]}` (`ids` = the picked options' ids).
    """
    if not 2 <= len(options) <= 12:
        raise ModelRetry("Give 2-12 options.")
    if all(isinstance(option, str) for option in options) and _offered_choices(ctx):
        raise ModelRetry(
            "Pass the `choices` from the last result as the options, unchanged ({label, detail, id} objects): the "
            "analyst needs their details to tell the entries apart, and you need their ids back."
        )
    raise CallDeferred


def _offered_choices(ctx: RunContext[ChatDeps]) -> bool:
    """Whether a tool result this turn prepared `choices` for ask_user."""
    return any(
        isinstance(part, ToolReturnPart) and isinstance(part.content, dict) and part.content.get("choices")
        for message in this_turn(ctx)
        for part in message.parts
    )


ALL_TOOLS = (
    plan,
    describe_data,
    search_text,
    search_files,
    search_entity,
    search_graph,
    search_events,
    search_images,
    search_faces,
    read_file,
    read_entity,
    timeline,
    propose,
)
