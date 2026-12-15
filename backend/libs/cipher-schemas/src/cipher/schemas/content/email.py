from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Literal, TypedDict

from pydantic import Field, field_validator

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas.content.search import CorrespondenceFilters, MentionSpan, TextChunk
from cipher.schemas.ingestion.file import FileBase


class EmailClient(StrEnum):
    """Which mailbox export produced this .eml -- each has its own status/label convention.

    Detected from characteristic headers rather than trusted metadata, since
    nothing in an .eml file self-identifies its exporting client. Add a new
    member (plus a header fingerprint in `detect` and a mapping in
    `MessageState`) once a real sample confirms that client's convention --
    guessing at unseen header formats (e.g. Yahoo/Yandex, not yet observed
    in any sample data) risks silently mis-tagging state.
    """

    GMAIL = "gmail"
    OUTLOOK = "outlook"
    UNKNOWN = "unknown"

    @classmethod
    def detect(cls, headers: dict[str, str]) -> EmailClient:
        """Identify the exporting client from a lowercased header-name dict."""
        if "x-gmail-labels" in headers or "x-gm-thrid" in headers:
            return cls.GMAIL
        if "x-folder" in headers or "x-origin" in headers:
            return cls.OUTLOOK
        return cls.UNKNOWN


def _normalized_labels(labels: list[str]) -> set[str]:
    r"""Lowercased labels with folded-header whitespace collapsed (`Category\n Updates` -> `category updates`)."""
    return {" ".join(label.split()).lower() for label in labels}


class MessageState(StrEnum):
    """Uniform status vocabulary for a message (email now; SMS / chat apps later), as its source recorded it.

    Each source client exposes status through completely different headers
    (Outlook/Exchange: a single `X-Folder` path; Gmail: a comma-separated
    `X-Gmail-Labels` list where several labels can apply at once) -- these
    values are what a UI actually filters/displays on, independent of which
    client produced the message.
    """

    ARCHIVED = "archived"
    DELETED = "deleted"
    DRAFT = "draft"
    FLAGGED = "flagged"
    SENT = "sent"
    SPAM = "spam"
    STARRED = "starred"

    @classmethod
    def from_folder(cls, folder: str | None) -> MessageState | None:
        r"""Outlook/Exchange: infer state from an `X-Folder` path, e.g. ``\Sent Items``."""
        if not folder:
            return None
        lower = folder.lower()
        _mapping: dict[str, MessageState] = {
            "archive": cls.ARCHIVED,
            "deleted": cls.DELETED,
            "trash": cls.DELETED,
            "draft": cls.DRAFT,
            "flag": cls.FLAGGED,
            "important": cls.FLAGGED,
            "sent": cls.SENT,
            "spam": cls.SPAM,
            "junk": cls.SPAM,
            "star": cls.STARRED,
        }
        return next((v for k, v in _mapping.items() if k in lower), None)

    @classmethod
    def all_from_gmail_labels(cls, labels: list[str]) -> list[MessageState]:
        """Gmail: every state its `X-Gmail-Labels` carry, most definitive first.

        A location label (trash/spam/draft/sent) ranks above a flag label
        (starred/important), and `Archived` (Gmail's "All Mail, no Inbox label")
        is last. `Sent Messages` / `Deleted Messages` are IMAP folders synced in as labels.
        """
        lowered = _normalized_labels(labels)
        _priority: list[tuple[set[str], MessageState]] = [
            ({"trash", "deleted messages"}, cls.DELETED),
            ({"spam"}, cls.SPAM),
            ({"draft", "drafts"}, cls.DRAFT),
            ({"sent", "sent messages"}, cls.SENT),
            ({"starred"}, cls.STARRED),
            ({"important"}, cls.FLAGGED),
            ({"archived"}, cls.ARCHIVED),
        ]
        return [state for names, state in _priority if names & lowered]

    @classmethod
    def from_gmail_labels(cls, labels: list[str]) -> MessageState | None:
        """Gmail: the single most definitive state (see `all_from_gmail_labels`); None for plain `Inbox`."""
        return next(iter(cls.all_from_gmail_labels(labels)), None)


class EmailCategory(StrEnum):
    """Uniform inbox-category vocabulary (the mail client's own classifier) every `EmailClient` maps onto.

    Gmail tabs messages with `Category *` labels; other clients' conventions get a
    mapper here once a real sample confirms them (see `EmailClient`). Several can
    apply at once (Gmail tags an order receipt both Purchases and Updates). Stored
    on the file as **source tags**.
    """

    PERSONAL = "personal"
    SOCIAL = "social"
    PROMOTIONS = "promotions"
    UPDATES = "updates"
    FORUMS = "forums"
    PURCHASES = "purchases"
    TRAVEL = "travel"
    BILLS = "bills"

    @classmethod
    def from_gmail_labels(cls, labels: list[str]) -> list[EmailCategory]:
        """Gmail: `Category Promotions` etc. in `X-Gmail-Labels`."""
        lowered = _normalized_labels(labels)
        return [category for category in cls if f"category {category.value}" in lowered]

    @classmethod
    def for_email(cls, client: EmailClient, labels: list[str]) -> list[EmailCategory]:
        """The client's categories for an email in the common vocabulary; empty when the client has none."""
        if client == EmailClient.GMAIL:
            return cls.from_gmail_labels(labels)
        return []


class ParticipantType(StrEnum):
    """What kind of contact string a `Participant.value` holds."""

    EMAIL = "email"
    PHONE = "phone"


class NamedParticipant(BaseModel):
    """A named party identified by a single, typed contact string.

    Shared shape for "who" fields across content sources -- an email's
    sender/recipient (`type=email`) or, eventually, a message's
    sender/recipient (`type=phone`) -- self-describing rather than implied
    by which field it's sitting in, since participants from different
    sources can end up merged in one search result.
    """

    name: str | None = Field(default=None, description="Display name, when one was given")
    type: ParticipantType = Field(description="Kind of contact string (email, phone)")
    value: str = Field(description="The contact string: an email address or phone number")

    @field_validator("name", mode="before")
    @classmethod
    def _clean_name(cls, name: str | None) -> str | None:
        """Strip wrapping quotes (Outlook's `'Greg Wexley'`); none when the name is just an address.

        `"wexley213@yahoo.com" <wexley213@yahoo.com>` carries no name.
        """
        name = " ".join((name or "").split()).strip("'\"`").strip()
        return None if not name or ("@" in name and " " not in name) else name


class EmailAddress(NamedParticipant):
    """A participant whose contact string is an email address.

    This subclass exists to support a `value` field with a more specific
    type than the generic `Participant.value` -- a `str` that passes
    `email_validator.validate_email`.
    """

    type: Literal[ParticipantType.EMAIL] = Field(
        default=ParticipantType.EMAIL, description="Kind of contact string: always email"
    )


class NamedParticipantDict(TypedDict, total=False):
    name: str | None
    value: str


class MeaningfulHashSource(StrEnum):
    """What an email's meaningful hash was computed from."""

    MESSAGE_ID = "message_id"
    CONTENT = "content"


class QuoteKind(StrEnum):
    """How an earlier message came to sit inside this email's text."""

    REPLY = "reply"
    FORWARD = "forward"


class QuotedBlock(BaseModel):
    """An earlier message carried inside this email's text -- a reply's quoted history or a forward.

    Offsets index the extracted text; the block runs from its attribution
    ("On Mon, Diane <m@x.com> wrote:", "-----Original Message-----", "От: ...")
    to where the next quoted message starts or the quote ends.
    """

    start_offset: int = Field(description="Where the quote starts in the email's text")
    end_offset: int = Field(description="Where it ends")
    kind: QuoteKind
    attribution: str | None = Field(default=None, description="The line(s) introducing the quote, as written")
    from_name: str | None = Field(default=None, description="Sender name of the quoted message")
    from_address: str | None = Field(default=None, description="Sender address of the quoted message")
    date_sent: datetime | None = Field(
        default=None, description="Parsed only when the attribution writes it in English/RFC form"
    )


_ANGLE_RE = re.compile(r"<([^>]+)>")
_MAILING_LIST_RE = re.compile(r"list\s+([^\s;]+@[^\s;]+)", re.IGNORECASE)
_GOOGLE_GROUPS = ".googlegroups.com"
_REPLY_TOKEN_RE = re.compile(r"^(no-?)?reply[+-]", re.IGNORECASE)


_VIA_RE = re.compile(r"^(?P<poster>.+?)\s+via\s+(?P<service>.+)$", re.IGNORECASE)
_PAREN_SUFFIX_RE = re.compile(r"^(?P<poster>.+?)\s*\((?P<service>[^()]+)\)$")


RELAYED_SUFFIX = ".relayed"
"""Appended to a header field path (`header.from.relayed`) on the poster's name mention of a relayed sender."""


def _names_domain(service: str, *, address: str) -> bool:
    word = re.sub(r"[^a-z0-9]", "", service.lower())
    labels = address.rpartition("@")[2].lower().split(".")
    return bool(word) and word in labels


_EMBEDDED_ADDRESS_RE = re.compile(r"[\(<\[]?\s*(?:mailto:)?[^\s@<>()\[\]]+@[^\s@<>()\[\]]+\.[^\s@<>()\[\]]+\s*[\)>\]]?")


def display_name_without_address(name: str) -> str | None:
    """A header display name with any email address in it removed; `None` when nothing else is left.

    Mail clients often put the address itself in the display name (`"ann@firm.com" <ann@firm.com>`)
    or append it (`"Ann Lee (ann@firm.com)"`). An address is a selector, never a name, so
    `"Ann Lee (ann@firm.com)"` keeps `Ann Lee` and `"ann@firm.com"` gives `None`.
    `"Ann @ Corner Shop"` has no address and is returned as is.
    """
    stripped = " ".join(_EMBEDDED_ADDRESS_RE.sub(" ", name).split()).strip("'\" ,;:-")
    return stripped if any(ch.isalnum() for ch in stripped) else None


def split_relayed_name(name: str, *, address: str) -> tuple[str, str] | None:
    """`(poster, service)` when a display name says someone else's message was relayed.

    Services that send on a person's behalf put the person in the display name and their own
    address in the header: `"Jamie Keller via Tidewater Sports" <mailer@leagueapps.com>`,
    `"Simon Ashby (Meetup)" <list@email.meetup.com>`. A parenthetical counts only when it
    is a label of the sending domain, so `"Ann Lee (Legal)" <ann@firm.com>` and
    `"Amazon Web Services (AWS)" <aws@amazon.com>` stay plain names. The
    address belongs to the service, never to the poster.
    """
    name = " ".join(name.split()).strip("'\" ")
    match = _VIA_RE.match(name) or _PAREN_SUFFIX_RE.match(name)
    if not match or (match.re is _PAREN_SUFFIX_RE and not _names_domain(match["service"], address=address)):
        return None
    return match["poster"].strip(), match["service"].strip()


class MailingList(BaseModel):
    """The discussion list an email went through, from its List-* / Mailing-List headers.

    Only lists people can post to (a `List-Post: <mailto:...>` or Google Groups headers);
    newsletters also send `List-Id` but have no post address, so they are left out.
    """

    list_id: str | None = Field(default=None, description="The id inside List-Id's <...>")
    name: str | None = Field(default=None, description="List-Id's display text")
    address: str | None = Field(default=None, description="Where members post (List-Post / Mailing-List)")

    @property
    def key(self) -> str:
        """Stable identity of the list: its List-Id (`a@b` and `a.b` spellings folded), else its post address.

        Not the address first: some lists (GitHub) give every thread its own reply address.
        """
        if self.list_id:
            return self.list_id.lower().replace("@", ".")
        return (self.address or "").lower()

    @classmethod
    def from_headers(cls, headers: Mapping[str, str]) -> MailingList | None:
        """The list an email went through, from lower-cased, unfolded headers; None unless members can post to it."""
        list_id_raw = headers.get("list-id", "")
        match = _ANGLE_RE.search(list_id_raw)
        list_id = (match.group(1) if match else list_id_raw).strip() or None
        name = list_id_raw[: match.start()].strip().strip('"') if match else None
        address = next(
            (
                url[len("mailto:") :].split("?")[0]
                for url in _ANGLE_RE.findall(headers.get("list-post", ""))
                if url.lower().startswith("mailto:")
            ),
            None,
        )
        if not address and (found := _MAILING_LIST_RE.search(headers.get("mailing-list", ""))):
            address = found.group(1)
        if not address and list_id and list_id.lower().endswith(_GOOGLE_GROUPS):
            address = f"{list_id[: -len(_GOOGLE_GROUPS)]}@googlegroups.com"
        found = cls(list_id=list_id, name=name or None, address=address.strip().lower()) if address else None
        return found if found and found.is_posting_list else None

    @property
    def is_posting_list(self) -> bool:
        """False for a per-message reply token (`reply+abc…@reply.github.com`): a notification feed, not a list."""
        local = (self.address or "").partition("@")[0]
        return bool(self.address) and not _REPLY_TOKEN_RE.match(local)


class EmailMetadata(BaseModel):
    """Email-specific metadata, denormalized onto every chunk of that email."""

    title: str | None = Field(default=None, description="Subject line")
    sender: EmailAddress | None = Field(default=None, description="Sender if email is sent on behalf of someone else.")
    sent_from: EmailAddress | None = Field(
        default=None,
        alias="from",
        description="Sender, if this email has one -- some system-generated records "
        "(e.g. Lotus Notes organizer/calendar entries swept into an export) have no From header at all.",
    )
    sent_to: list[EmailAddress] = Field(default_factory=list, alias="to")
    cc: list[EmailAddress] = Field(default_factory=list)
    bcc: list[EmailAddress] = Field(default_factory=list)
    date_sent: datetime | None = Field(default=None, description="When the email was sent (Date header)")
    conversation_id: str | None = Field(
        default=None,
        description="The client's thread id (Gmail/Outlook), else the thread's root Message-ID from References/In-Reply-To",
    )
    in_reply_to: str | None = Field(default=None, description="Message-ID of the email this one replies to")
    references: list[str] = Field(default_factory=list, description="Message-IDs of the thread so far, oldest first")
    quoted_blocks: list[QuotedBlock] = Field(default_factory=list)
    email_client: EmailClient = Field(
        default=EmailClient.UNKNOWN, description="Mailbox export this email's status/label headers follow"
    )
    state: MessageState | None = None
    message_id: str | None = Field(default=None, description="The email's Message-ID header")
    meaningful_hash: str | None = Field(
        default=None,
        description="Same for every copy of one message (an inbox and a Sent folder, two mailboxes): "
        "from the Message-ID, else from sender, To/Cc, date, subject and opening text",
    )
    meaningful_hash_source: MeaningfulHashSource | None = Field(default=None)
    labels: list[str] = Field(default_factory=list, description="Labels or folders associated with the email")
    categories: list[EmailCategory] = Field(
        default_factory=list, description="The mail client's inbox categories (promotions, social, ...)"
    )
    mailing_list: MailingList | None = Field(default=None, description="The discussion list it went through")

    model_config = {"populate_by_name": True}

    def client_categories(self) -> list[EmailCategory]:
        """`categories`, or derived from `labels` for emails parsed before categories were stored."""
        return self.categories or EmailCategory.for_email(self.email_client, self.labels)

    def message_states(self) -> list[MessageState]:
        """Every state the source recorded (Gmail labels can carry several), plus the parsed `state`."""
        states = MessageState.all_from_gmail_labels(self.labels) if self.email_client == EmailClient.GMAIL else []
        return states if not self.state or self.state in states else [self.state, *states]


class EmailBase(BaseModel):
    """Parsed representation of a single RFC 2822 email message.

    Has no ``id`` of its own -- this is a computed view derived on demand
    from an ingested ``File``'s bytes, not a persisted entity, so its
    identity is that ``File``'s id. Callers that need to correlate a parse
    result back to a file already have that file's id in scope.
    """

    plain: str | None = None
    html: str | None = None
    metadata: EmailMetadata
    is_encrypted: bool = Field(
        default=False,
        description="Its body needs a key (S/MIME encrypted, IPM.Note.SMIME); its headers were still read",
    )

    attachments: list[FileBase] = Field(
        default_factory=list,
        description="True attachments, as the parser's sink returned them (path / uri set when stored); "
        "not the images the body shows inline",
    )

    raw_header: dict[str, str] | None = None

    model_config = {"populate_by_name": True}


class ConversationSource(StrEnum):
    """How a conversation's emails were found."""

    HEADERS = "headers"  # `conversation_id` from the client's thread id / References / In-Reply-To
    QUOTED_TEXT = "quoted_text"  # also emails the headers miss: same subject, within 30 days, one quotes the other


class ConversationEmail(BaseModel):
    """One email in a conversation, as listed beside the open email."""

    file_id: str
    title: str | None = None
    from_name: str | None = None
    from_address: str | None = None
    date_sent: datetime | None = Field(default=None, description="When the email was sent (Date header)")
    preview: str = Field(default="", description="Opening of the text this email adds, quoted history excluded")


class ConversationEmailText(BaseModel):
    """An email in a conversation with the opening of its text, for quote matching (not sent to clients)."""

    email: ConversationEmail
    text: str = ""


class EmailConversation(BaseModel):
    """The emails of one conversation in `date_sent` order, copies of one message listed once."""

    conversation_id: str | None = None
    source: ConversationSource = ConversationSource.HEADERS
    emails: list[ConversationEmail] = Field(default_factory=list)


class EmailTextChunk(EmailMetadata, TextChunk):
    """Searchable chunk of an email, inheriting metadata for filtering.

    `filetype_group` discriminates document vs. email chunks living side by
    side in the same unified `text_chunks` index/search surface.
    """

    filetype_group: Literal["email"] = "email"


class ScoredEmailTextChunk(EmailTextChunk):
    """An `EmailTextChunk` decorated with its Elasticsearch retrieval score."""

    score: float = Field(..., description="Retrieval score from Elasticsearch")
    highlights: list[str] = Field(
        default_factory=list,
        description="Matched words/phrases from Elasticsearch highlighting; empty for pure kNN results",
    )
    mention_spans: list[MentionSpan] = Field(
        default_factory=list, description="Mentions of the filtered entities inside this chunk"
    )


class EmailCountGroupBy(StrEnum):
    """How `EmailCountRequest` buckets the matching emails."""

    SENDER = "sender"
    RECIPIENT = "recipient"
    CORRESPONDENT = "correspondent"
    DAY = "day"
    MONTH = "month"
    YEAR = "year"


class EmailCountRequest(CorrespondenceFilters):
    """Count emails matching correspondence filters, grouped by a party or a period.

    Emails are counted once per message (`message_id`, else content hash), so
    the same message in several mailboxes isn't double counted. Party buckets
    exclude the filtered entities themselves -- `sent_from=[x]` grouped by
    `recipient` is "who does x email the most".
    """

    dataset_id: str | None = None
    dataset_ids: list[str] | None = Field(
        default=None, description="Restrict to any of these datasets (set server-side to the caller's access)"
    )
    group_by: EmailCountGroupBy = EmailCountGroupBy.CORRESPONDENT
    limit: int = Field(default=20, ge=1, le=500)


class EmailCountBucket(BaseModel):
    """One party or period and how many emails fall in it."""

    key: str = Field(description="Entity id for a party bucket; 'YYYY', 'YYYY-MM' or 'YYYY-MM-DD' for a period")
    label: str = Field(description="Entity display name or the period")
    entity_type: str | None = None
    addresses: list[str] = Field(default_factory=list, description="Email addresses this party used in these emails")
    email_count: int
    date_first: datetime | None = None
    date_last: datetime | None = None


class EmailCounts(BaseModel):
    total_emails: int = Field(description="Distinct emails matching the filters")
    group_by: EmailCountGroupBy
    buckets: list[EmailCountBucket] = Field(default_factory=list)
