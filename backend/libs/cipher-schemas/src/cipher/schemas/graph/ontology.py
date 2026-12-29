"""Code-first ontology registry for the entity layer.

This module is the single extension point for the knowledge graph. Adding a
new entity type, selector kind, or relationship type is an enum member plus a
spec entry here -- no schema migration is required unless a new *structured*
filter/sort column is wanted on a detail table.

The registry also feeds the chat agent: `ontology_summary_for_llm` renders a
compact catalog that is injected into the agent instructions so the model
knows which types and relationships exist.
"""

import re
from dataclasses import dataclass, field

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas.graph.event_participant import EventParticipantRole, RsvpStatus


class EntityType(StrEnum):
    """Top-level kind of a graph node."""

    PERSON = "person"
    ORGANIZATION = "organization"
    LOCATION = "location"
    SELECTOR = "selector"
    GROUP = "group"
    """People who belong together without being a formal organization: a mailing list, chat group,
    channel, shared mailbox, a named team, club or committee, or a set an analyst saved. An organization is a kind of
    group, stored separately."""
    PRODUCT = "product"
    """A named product, service or offering beyond its maker's own name ("Google Cloud", "Amazon Alexa"). The
    company's own name ("your Venmo account") is the organization."""
    VEHICLE = "vehicle"
    """A car, truck, boat or aircraft; identified by its plate (a selector) or VIN."""
    EVENT = "event"
    """An event an analyst added to the graph. The event itself stays in the `event` table (shared id,
    `entity.event_id`); no extraction step creates one, so events are graph nodes only when chosen."""


class EntitySource(StrEnum):
    """How an entity node came to exist."""

    EXTRACTION = "extraction"
    MANUAL = "manual"
    IMPORT = "import"
    FACE_CLUSTERING = "face_clustering"


class MentionSource(StrEnum):
    """What found a mention (`mention.extractor`): an extraction step, a model, or an analyst."""

    NERD = "nerd"
    GLINER = "gliner"
    LLM = "llm"
    MEMBERSHIP = "membership"
    ALPR = "alpr"
    SELECTORS = "selectors"
    EMAIL_HEADERS = "email_headers"
    SIGNATURE = "signature"
    IDDOC = "iddoc"
    CONTACTS = "contacts"
    TABULAR = "tabular"
    ICS = "ics"
    MANUAL = "manual"


class SelectorType(StrEnum):
    """The broad family of a selector -- always present on a selector row.

    The specific provider / network (Telegram, Instagram, BTC, ETH, ...) is the
    optional ``SelectorSubtype``. Query one axis or the other:
    ``selector_type == CRYPTO_ADDRESS`` for all crypto, ``selector_subtype ==
    TELEGRAM`` for one platform.
    """

    PHONE = "phone"
    EMAIL = "email"
    IP = "ip"
    IBAN = "iban"
    BANK_CARD = "bank_card"
    PASSPORT = "passport"
    NATIONAL_ID = "national_id"
    IMEI = "imei"
    IMSI = "imsi"
    MAC_ADDRESS = "mac_address"  # a network interface's hardware address (Wi-Fi BSSID, device MAC)
    SOCIAL_HANDLE = "social_handle"
    CRYPTO_ADDRESS = "crypto_address"
    LICENSE_PLATE = "license_plate"
    DRIVING_LICENCE = "driving_licence"  # the number on a driving licence (not a vehicle's plate)
    DOMAIN = "domain"  # a website's registrable domain (`target.com`); an organization's, never a name


class SelectorSubtype(StrEnum):
    """The specific provider / network / scheme within a ``SelectorType``. Optional."""

    # social_handle
    TELEGRAM = "telegram"
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    WHATSAPP = "whatsapp"
    SIGNAL = "signal"
    TWITTER = "twitter"
    TIKTOK = "tiktok"
    VK = "vk"
    ODNOKLASSNIKI = "odnoklassniki"
    WECHAT = "wechat"
    QQ = "qq"
    WEIBO = "weibo"
    DOUYIN = "douyin"
    SOROUSH = "soroush"
    BALE = "bale"
    RUBIKA = "rubika"
    EITAA = "eitaa"
    SKYPE = "skype"
    LINKEDIN = "linkedin"
    YOUTUBE = "youtube"
    SNAPCHAT = "snapchat"
    DISCORD = "discord"
    AIM = "aim"
    ICQ = "icq"

    # crypto_address
    BTC_ADDRESS = "btc_address"
    ETH_ADDRESS = "eth_address"
    XMR_ADDRESS = "xmr_address"
    TRON_ADDRESS = "tron_address"

    # national_id
    RU_INN = "ru_inn"
    RU_SNILS = "ru_snils"
    CN_RIC = "cn_ric"
    IR_CODE_MELLI = "ir_code_melli"
    US_SSN = "us_ssn"


SELECTOR_SUBTYPES: dict[SelectorType, frozenset[SelectorSubtype]] = {
    SelectorType.SOCIAL_HANDLE: frozenset(
        {
            SelectorSubtype.TELEGRAM,
            SelectorSubtype.INSTAGRAM,
            SelectorSubtype.FACEBOOK,
            SelectorSubtype.WHATSAPP,
            SelectorSubtype.SIGNAL,
            SelectorSubtype.TWITTER,
            SelectorSubtype.TIKTOK,
            SelectorSubtype.VK,
            SelectorSubtype.ODNOKLASSNIKI,
            SelectorSubtype.WECHAT,
            SelectorSubtype.QQ,
            SelectorSubtype.WEIBO,
            SelectorSubtype.DOUYIN,
            SelectorSubtype.SOROUSH,
            SelectorSubtype.BALE,
            SelectorSubtype.RUBIKA,
            SelectorSubtype.EITAA,
            SelectorSubtype.SKYPE,
            SelectorSubtype.LINKEDIN,
            SelectorSubtype.YOUTUBE,
            SelectorSubtype.SNAPCHAT,
            SelectorSubtype.DISCORD,
            SelectorSubtype.AIM,
            SelectorSubtype.ICQ,
        }
    ),
    SelectorType.CRYPTO_ADDRESS: frozenset(
        {
            SelectorSubtype.BTC_ADDRESS,
            SelectorSubtype.ETH_ADDRESS,
            SelectorSubtype.XMR_ADDRESS,
            SelectorSubtype.TRON_ADDRESS,
        }
    ),
    SelectorType.NATIONAL_ID: frozenset(
        {
            SelectorSubtype.RU_INN,
            SelectorSubtype.RU_SNILS,
            SelectorSubtype.CN_RIC,
            SelectorSubtype.IR_CODE_MELLI,
            SelectorSubtype.US_SSN,
        }
    ),
}

SUBTYPE_TO_TYPE: dict[SelectorSubtype, SelectorType] = {
    sub: typ for typ, subs in SELECTOR_SUBTYPES.items() for sub in subs
}


def selector_type_of(subtype: SelectorSubtype) -> SelectorType:
    """The ``SelectorType`` a subtype rolls up to."""
    return SUBTYPE_TO_TYPE[subtype]


class LocationSource(StrEnum):
    """Where a location's coordinates/address came from."""

    NAME_MENTION = "name_mention"
    COORDINATE_MENTION = "coordinate_mention"
    EXIF = "exif"
    GEOCODED = "geocoded"
    DEVICE_GPS = "device_gps"
    ADDRESS = "address"  # a street address read from a document or text; no coordinates
    CELL_TOWER = "cell_tower"  # a cell site a phone connected to (carrier records, device logs)


class RelationshipType(StrEnum):
    """A typed edge between two entity nodes."""

    HAS_SELECTOR = "has_selector"
    MEMBER_OF = "member_of"
    EMPLOYED_BY = "employed_by"
    SUB_ORG_OF = "sub_org_of"
    LOCATED_IN = "located_in"
    LIVES_AT = "lives_at"
    EMAILED = "emailed"
    CALLED = "called"
    MESSAGED = "messaged"
    PAID = "paid"
    FAMILY_OF = "family_of"
    APPEARS_IN_PHOTO_WITH = "appears_in_photo_with"
    CO_MENTION_OF = "co_mention_of"
    OWNS = "owns"
    USES = "uses"
    PARTICIPANT_IN = "participant_in"


GraphNodeType = EntityType
"""A graph node's kind. Every node is an entity; an event is one only once an analyst adds it to the graph."""


class RelationshipSource(StrEnum):
    """How a confirmed edge was established."""

    MANUAL = "manual"
    EXTRACTION = "extraction"
    SELECTOR_INFERENCE = "selector_inference"
    CO_MENTION = "co_mention"
    FACE_COOCCURRENCE = "face_cooccurrence"
    IMPORT = "import"


@dataclass(frozen=True)
class SourceSpec:
    """How an entity or edge came to exist, in the UI's words."""

    label: str
    description: str
    is_model_output: bool


ENTITY_SOURCES: dict[EntitySource, SourceSpec] = {
    EntitySource.EXTRACTION: SourceSpec("Entity recognition", "Found by name recognition in text", True),
    EntitySource.FACE_CLUSTERING: SourceSpec("Face clustering", "Grouped from look-alike faces in photos", True),
    EntitySource.MANUAL: SourceSpec("Added manually", "Created by an analyst", False),
    EntitySource.IMPORT: SourceSpec("Imported", "Loaded from a structured record", False),
}


@dataclass(frozen=True)
class MentionSourceSpec(SourceSpec):
    """A mention source, and whether its evidence is a span in a file's body text (opens as a text search)."""

    is_in_body_text: bool = False


MENTION_SOURCES: dict[MentionSource, MentionSourceSpec] = {
    MentionSource.NERD: MentionSourceSpec("Named in text", "Name recognition read it in the text", True, True),
    MentionSource.GLINER: MentionSourceSpec("Named in text", "Name recognition read it in the text", True, True),
    MentionSource.LLM: MentionSourceSpec("LLM reading", "A language model read it in the text", True),
    MentionSource.MEMBERSHIP: MentionSourceSpec("LLM reading", "A language model read a membership email", True),
    MentionSource.ALPR: MentionSourceSpec("License plate", "Plate recognition read it in a photo", True),
    MentionSource.SELECTORS: MentionSourceSpec(
        "Pattern in text", "A phone, email or ID pattern in the text", False, True
    ),
    MentionSource.EMAIL_HEADERS: MentionSourceSpec("Email header", "An email's From, To, Cc or Bcc", False),
    MentionSource.SIGNATURE: MentionSourceSpec("Email signature", "Read from an email signature", False),
    MentionSource.IDDOC: MentionSourceSpec("Identity document", "Read from an identity document", False),
    MentionSource.CONTACTS: MentionSourceSpec("Contact card", "A contact card or address book entry", False),
    MentionSource.TABULAR: MentionSourceSpec("Table", "A column of a spreadsheet or table", False),
    MentionSource.ICS: MentionSourceSpec("Calendar invite", "A calendar file", False),
    MentionSource.MANUAL: MentionSourceSpec("Marked by analyst", "Drawn or corrected by an analyst", False),
}

RELATIONSHIP_SOURCES: dict[RelationshipSource, SourceSpec] = {
    RelationshipSource.EXTRACTION: SourceSpec("Extracted from text", "A model read it in the text", True),
    RelationshipSource.CO_MENTION: SourceSpec("Mentioned together", "Named in the same passage", True),
    RelationshipSource.FACE_COOCCURRENCE: SourceSpec(
        "Photographed together", "Their faces were recognized in the same photo", True
    ),
    RelationshipSource.SELECTOR_INFERENCE: SourceSpec(
        "Shared selector", "Linked through a phone, email or handle they share", False
    ),
    RelationshipSource.MANUAL: SourceSpec("Added manually", "Added by an analyst", False),
    RelationshipSource.IMPORT: SourceSpec("Imported", "Loaded from a structured record", False),
}


class PhoneKind(StrEnum):
    """What a person's phone is for, as the data labels it (`Home phone:`, `Cell`, `Fax`).

    Stored as ``attributes['phone_kind']`` on a person's ``has_selector`` edge to a phone; absent when no
    label says.
    """

    HOME = "home"
    WORK = "work"
    MOBILE = "mobile"
    FAX = "fax"


class GroupKind(StrEnum):
    """What kind of group; each kind is its own model in `schemas/graph/group.py` (what it needs, who can join).

    An organization is also a group but has its own entity type and table.
    """

    EMAIL_GROUP = "email_group"
    CHAT_GROUP = "chat_group"
    CLUB = "club"
    ANALYST_SET = "analyst_set"


class GroupRole(StrEnum):
    """A member's standing in a group, stored as ``attributes['role']`` on its ``member_of`` edge.

    The creator is the owner member; a group may have several admins. Absent = an ordinary member.
    """

    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


class FamilyRole(StrEnum):
    """How the source person stands to the target on a ``family_of`` edge.

    Stored as ``attributes['role']``; read "src is <role> of dst". Roles are
    gender-neutral (no father/son) -- the same real relationship is one edge, and
    the far end is rendered from ``FAMILY_ROLE_INVERSE`` rather than a second role.
    """

    PARENT = "parent"
    CHILD = "child"
    SIBLING = "sibling"
    SPOUSE = "spouse"
    GRANDPARENT = "grandparent"
    GRANDCHILD = "grandchild"
    AUNT_UNCLE = "aunt_uncle"
    NIECE_NEPHEW = "niece_nephew"
    COUSIN = "cousin"
    RELATIVE = "relative"


# The inverse role seen from the target's side of a family_of edge.
FAMILY_ROLE_INVERSE: dict[FamilyRole, FamilyRole] = {
    FamilyRole.PARENT: FamilyRole.CHILD,
    FamilyRole.CHILD: FamilyRole.PARENT,
    FamilyRole.GRANDPARENT: FamilyRole.GRANDCHILD,
    FamilyRole.GRANDCHILD: FamilyRole.GRANDPARENT,
    FamilyRole.AUNT_UNCLE: FamilyRole.NIECE_NEPHEW,
    FamilyRole.NIECE_NEPHEW: FamilyRole.AUNT_UNCLE,
    FamilyRole.SIBLING: FamilyRole.SIBLING,
    FamilyRole.SPOUSE: FamilyRole.SPOUSE,
    FamilyRole.COUSIN: FamilyRole.COUSIN,
    FamilyRole.RELATIVE: FamilyRole.RELATIVE,
}


@dataclass(frozen=True, slots=True)
class EdgeAttributeSpec:
    """A value an edge of one type may carry in ``attributes``; free text when ``values`` is None."""

    name: str
    label: str
    description: str
    values: type[StrEnum] | None = None


# What each relationship type may carry in ``attributes`` beyond provenance; absent = nothing.
EDGE_ATTRIBUTES: dict[RelationshipType, tuple[EdgeAttributeSpec, ...]] = {
    RelationshipType.HAS_SELECTOR: (
        EdgeAttributeSpec(
            name="phone_kind",
            label="Phone kind",
            description="What a person's phone is for, when the data labels it (`Cell:`, `Fax`)",
            values=PhoneKind,
        ),
    ),
    RelationshipType.MEMBER_OF: (
        EdgeAttributeSpec(
            name="role",
            label="Group role",
            description="The member's standing in a group; a membership of an organization takes none",
            values=GroupRole,
        ),
    ),
    RelationshipType.EMPLOYED_BY: (
        EdgeAttributeSpec(
            name="role",
            label="Job title",
            description="The person's title as written, e.g. read from their email signature",
        ),
    ),
    RelationshipType.FAMILY_OF: (
        EdgeAttributeSpec(
            name="role",
            label="Family role",
            description='How the source stands to the target: read "source is <role> of target"',
            values=FamilyRole,
        ),
    ),
}


def edge_attribute(*, relationship_type: RelationshipType, name: str) -> EdgeAttributeSpec | None:
    """The spec of one attribute an edge type carries, or None when it carries no such attribute."""
    return next((a for a in EDGE_ATTRIBUTES.get(relationship_type, ()) if a.name == name), None)


class ResolutionPolicy(StrEnum):
    """How a mention of a given (type, attribute) becomes -- or doesn't become -- an entity."""

    BY_VALUE = "by_value"  # selectors: normalize + dedupe on the value, always resolves
    BY_NAME_MATCH = "by_name_match"  # persons/orgs: match an existing entity by name; don't auto-create a bare one
    BY_GEOCODE = "by_geocode"  # addresses: resolve only once coordinates exist
    MANUAL_ONLY = (
        "manual_only"  # e.g. a facility name with no geolocation -- stays unresolved until an analyst or a later pass
    )


@dataclass(frozen=True, slots=True)
class TypeSpec:
    """Static description of one entity type."""

    entity_type: EntityType
    label_singular: str
    label_plural: str
    description: str
    allowed_selector_types: frozenset[SelectorType] = field(default_factory=frozenset)
    # Attributes a NER mention can fill for this type. A mention asserts
    # `entity.<attribute> = normalized_value`, grounded at a span.
    mention_attributes: frozenset[str] = field(default_factory=frozenset)
    # Of those, the ones a real entity has only one of: two values are a conflict (a misread, a typo in
    # the source, or two entities merged into one), not a list. The others may hold many values.
    one_value_attributes: frozenset[str] = field(default_factory=frozenset)
    # The pipeline steps that find this type in the data on their own; empty = none does yet.
    found_by: str = ""


@dataclass(frozen=True, slots=True)
class MentionTarget:
    """What a raw extractor label means: the entity attribute it fills, and how it resolves."""

    entity_type: EntityType
    attribute: str
    resolution: ResolutionPolicy
    selector_type: SelectorType | None = None


@dataclass(frozen=True, slots=True)
class RelationshipSpec:
    """Static description of one relationship type, including its endpoint constraints."""

    relationship_type: RelationshipType
    directed: bool
    symmetric: bool
    allowed_src: frozenset[EntityType]
    allowed_dst: frozenset[EntityType]
    description: str
    inverse_label: str | None = None
    weight: str | None = None
    """What the edge's `weight` counts; None = unweighted (so not rankable by weight)."""


_ACTOR_TYPES = frozenset({EntityType.PERSON, EntityType.ORGANIZATION})
# Communication is observed between selectors (address -> address, number -> number);
# the person view is a roll-up through `has_selector`, never a stored person -> person edge.
_COMMS_ENDPOINT_TYPES = frozenset({EntityType.SELECTOR})
# Who can take part in an event: people, organizations and groups (a team, club or mailing list).
_EVENT_PARTICIPANT_TYPES = _ACTOR_TYPES | {EntityType.GROUP}
_GROUP_TYPES = frozenset({EntityType.GROUP, EntityType.ORGANIZATION})
"""Things a person can be a member of: an organization is a kind of group."""
_ALL_TYPES = frozenset(EntityType)


ONTOLOGY: dict[EntityType, TypeSpec] = {
    EntityType.PERSON: TypeSpec(
        entity_type=EntityType.PERSON,
        label_singular="person",
        label_plural="people",
        found_by=(
            "Names in text (`extract-entities`), email From / To / Cc names (`extract-selectors`), email signatures (`extract-signatures`), contact cards (`extract-contact-entities`), identity documents (`read-identity-documents`) and mapped tables (`emit-tables`)."
        ),
        description="A real-world individual of interest.",
        allowed_selector_types=frozenset(
            {
                SelectorType.PHONE,
                SelectorType.EMAIL,
                SelectorType.SOCIAL_HANDLE,
                SelectorType.CRYPTO_ADDRESS,
                SelectorType.IBAN,
                SelectorType.BANK_CARD,
                SelectorType.PASSPORT,
                SelectorType.NATIONAL_ID,
                SelectorType.DRIVING_LICENCE,
            }
        ),
        mention_attributes=frozenset({"name", "date_of_birth", "nationality", "sex", "place_of_birth"}),
        one_value_attributes=frozenset({"date_of_birth", "sex", "place_of_birth"}),
    ),
    EntityType.ORGANIZATION: TypeSpec(
        entity_type=EntityType.ORGANIZATION,
        label_singular="organization",
        label_plural="organizations",
        found_by=(
            "Names in text (`extract-entities`), email signatures with their unit chain (`extract-signatures`), contact cards (`extract-contact-entities`), memberships the events LLM pass reads (`extract-events --llm`) and mapped tables (`emit-tables`)."
        ),
        description=(
            "A company, agency, or a unit of one. A division, branch, office or subsidiary is its own organization: "
            "its tags say which, and one `sub_org_of` edge points at the organization above it."
        ),
        allowed_selector_types=frozenset(
            {
                SelectorType.PHONE,
                SelectorType.EMAIL,
                SelectorType.SOCIAL_HANDLE,
                SelectorType.IBAN,
                SelectorType.BANK_CARD,
                SelectorType.IP,
                SelectorType.DOMAIN,
            }
        ),
        mention_attributes=frozenset({"name"}),
    ),
    EntityType.LOCATION: TypeSpec(
        entity_type=EntityType.LOCATION,
        label_singular="location",
        label_plural="locations",
        found_by=(
            "Place names in text (`extract-entities`), coordinates (`extract-selectors`), signature addresses and the city the gazetteer finds in them (`extract-signatures`), membership addresses (`extract-events --llm`) and mapped tables (`emit-tables`)."
        ),
        description="A place: an address, a named place, or a geolocation from text or EXIF.",
        mention_attributes=frozenset({"name", "address", "coordinate"}),
    ),
    EntityType.SELECTOR: TypeSpec(
        entity_type=EntityType.SELECTOR,
        label_singular="selector",
        label_plural="selectors",
        found_by=(
            "Phones, emails, websites, IBANs, ... in text and email headers (`extract-selectors`), email signatures (`extract-signatures`), contact cards (`extract-contact-entities`), document numbers (`read-identity-documents`), plates in photos (`detect-plates`) and mapped tables (`emit-tables`)."
        ),
        description="A strong typed identifier (phone, email, passport, IMEI, MAC, IBAN, plate, handle, ...).",
        # `selector_type` is the `.type` (phone/email/...); `normalized_value` is the `.value`.
        mention_attributes=frozenset({"value"}),
    ),
    EntityType.GROUP: TypeSpec(
        entity_type=EntityType.GROUP,
        label_singular="group",
        label_plural="groups",
        found_by=(
            "Mailing lists at least two people posted to, and addresses named like a distribution list (`dl-...@`), from email headers (`extract-relationships`); named teams, clubs and committees in text (`extract-entities`)."
        ),
        description=(
            "People who belong together without being a formal organization: a mailing list, chat group or "
            "channel, a shared mailbox, a rec sports team, a cooking club, or a set an analyst saved. It may have "
            "addresses or handles of its own, or none."
        ),
        allowed_selector_types=frozenset({SelectorType.EMAIL, SelectorType.PHONE, SelectorType.SOCIAL_HANDLE}),
        mention_attributes=frozenset({"name"}),
    ),
    EntityType.PRODUCT: TypeSpec(
        entity_type=EntityType.PRODUCT,
        label_singular="product",
        label_plural="products",
        found_by="Product names in text (`extract-entities`).",
        description=(
            'A named product, service or offering that is more than its maker\'s own name: "Google Cloud", '
            '"Amazon Alexa", "Razer Blade". The company\'s own name is the organization, wherever it appears '
            '("your Venmo account" names Venmo the organization).'
        ),
        mention_attributes=frozenset({"name"}),
    ),
    EntityType.VEHICLE: TypeSpec(
        entity_type=EntityType.VEHICLE,
        label_singular="vehicle",
        label_plural="vehicles",
        description=(
            "A car, truck, motorbike, boat or aircraft. Make, model, year, colour and VIN are on the vehicle; "
            "its plate is a `license_plate` selector it `has_selector`."
        ),
        allowed_selector_types=frozenset({SelectorType.LICENSE_PLATE}),
        mention_attributes=frozenset({"name"}),
    ),
    EntityType.EVENT: TypeSpec(
        entity_type=EntityType.EVENT,
        label_singular="event",
        label_plural="events",
        found_by=(
            "Events themselves are extracted from calendar files and emails (`extract-events`), but none becomes a graph node on its own."
        ),
        description=(
            "An event (meeting, trip, booking, delivery, ...) an analyst added to the graph to follow it. "
            "The event and its details stay in the events table; its resolved participants join it by "
            "`participant_in`. Extracted events are not graph nodes until added."
        ),
    ),
}


def attributes_for(entity_type: EntityType) -> frozenset[str]:
    """The set of attributes a mention can assert for an entity of this type."""
    spec = ONTOLOGY.get(entity_type)
    return spec.mention_attributes if spec else frozenset()


RELATIONSHIPS: dict[RelationshipType, RelationshipSpec] = {
    RelationshipType.HAS_SELECTOR: RelationshipSpec(
        relationship_type=RelationshipType.HAS_SELECTOR,
        directed=True,
        symmetric=False,
        allowed_src=_ACTOR_TYPES | {EntityType.GROUP, EntityType.VEHICLE},
        allowed_dst=frozenset({EntityType.SELECTOR}),
        inverse_label="selector_of",
        description=(
            "A person, organization or group uses this identifier: a phone number, email address, passport, bank "
            "account, social handle and so on. A group is reached at its list address, and a vehicle carries its "
            "plate. A phone is labelled home, work, mobile or fax when the data says which."
        ),
    ),
    RelationshipType.MEMBER_OF: RelationshipSpec(
        relationship_type=RelationshipType.MEMBER_OF,
        directed=True,
        symmetric=False,
        allowed_src=frozenset({EntityType.PERSON}),
        allowed_dst=_GROUP_TYPES,
        inverse_label="has_member",
        description=(
            "A person belongs to an organization or group without necessarily working for it: a club, association, "
            "union, party, board, gym or loyalty program, or a group such as a mailing list or chat group they post "
            "to. Also used when a contact card names a company but nothing shows the person works there. A group's "
            "members may also be addresses, phones or handles (an alias's inboxes, a chat's numbers), as its kind "
            "allows; in a group the role is owner, admin or member."
        ),
    ),
    RelationshipType.EMPLOYED_BY: RelationshipSpec(
        relationship_type=RelationshipType.EMPLOYED_BY,
        directed=True,
        symmetric=False,
        allowed_src=frozenset({EntityType.PERSON}),
        allowed_dst=frozenset({EntityType.ORGANIZATION}),
        inverse_label="employs",
        description=(
            "A person works for an organization or one of its units, as an email signature, staff list or similar "
            "record shows. Their job title is kept as the role."
        ),
    ),
    RelationshipType.SUB_ORG_OF: RelationshipSpec(
        relationship_type=RelationshipType.SUB_ORG_OF,
        directed=True,
        symmetric=False,
        allowed_src=frozenset({EntityType.ORGANIZATION}),
        allowed_dst=frozenset({EntityType.ORGANIZATION}),
        inverse_label="has_sub_org",
        description=(
            "A division, branch, office or subsidiary sits under its parent organization. Each organization has at "
            "most one parent."
        ),
    ),
    RelationshipType.LOCATED_IN: RelationshipSpec(
        relationship_type=RelationshipType.LOCATED_IN,
        directed=True,
        symmetric=False,
        allowed_src=frozenset({EntityType.PERSON, EntityType.ORGANIZATION, EntityType.LOCATION}),
        allowed_dst=frozenset({EntityType.LOCATION}),
        inverse_label="location_of",
        description=(
            "Something is at or inside a place: an organization at its office building, a building in a city, a city "
            "in a country."
        ),
    ),
    RelationshipType.LIVES_AT: RelationshipSpec(
        relationship_type=RelationshipType.LIVES_AT,
        directed=True,
        symmetric=False,
        allowed_src=frozenset({EntityType.PERSON}),
        allowed_dst=frozenset({EntityType.LOCATION}),
        inverse_label="home_of",
        description=(
            "A person's home address, from an identity document or an address printed under their name (a letter, "
            "an envelope, a form). The dates, when known, are when they lived there. A shared address counts as "
            "evidence when deciding whether two records are the same person."
        ),
    ),
    RelationshipType.EMAILED: RelationshipSpec(
        relationship_type=RelationshipType.EMAILED,
        directed=True,
        symmetric=False,
        allowed_src=_COMMS_ENDPOINT_TYPES,
        allowed_dst=_COMMS_ENDPOINT_TYPES,
        inverse_label="emailed_by",
        description=(
            "One email address sent email to another (to, cc or bcc); a reply is a separate link back. People "
            "connect to their own addresses through has selector."
        ),
        weight="emails sent source -> destination",
    ),
    RelationshipType.CALLED: RelationshipSpec(
        relationship_type=RelationshipType.CALLED,
        directed=True,
        symmetric=False,
        allowed_src=_COMMS_ENDPOINT_TYPES,
        allowed_dst=_COMMS_ENDPOINT_TYPES,
        inverse_label="called_by",
        description="One phone number called another, from call records.",
        weight="calls placed source -> destination",
    ),
    RelationshipType.MESSAGED: RelationshipSpec(
        relationship_type=RelationshipType.MESSAGED,
        directed=True,
        symmetric=False,
        allowed_src=_COMMS_ENDPOINT_TYPES,
        allowed_dst=_COMMS_ENDPOINT_TYPES,
        inverse_label="messaged_by",
        description="One phone number or account messaged another (SMS, chat).",
        weight="messages sent source -> destination",
    ),
    RelationshipType.PAID: RelationshipSpec(
        relationship_type=RelationshipType.PAID,
        directed=True,
        symmetric=False,
        allowed_src=_COMMS_ENDPOINT_TYPES,
        allowed_dst=_COMMS_ENDPOINT_TYPES,
        inverse_label="paid_by",
        description="One account (bank account, card, crypto wallet) paid another, from transaction records.",
        weight="payments source -> destination",
    ),
    RelationshipType.FAMILY_OF: RelationshipSpec(
        relationship_type=RelationshipType.FAMILY_OF,
        directed=False,
        symmetric=True,
        allowed_src=frozenset({EntityType.PERSON}),
        allowed_dst=frozenset({EntityType.PERSON}),
        description=(
            "Two people are family. The role says how the first stands to the second (parent, sibling, spouse, ...); "
            "the reverse is implied."
        ),
    ),
    RelationshipType.APPEARS_IN_PHOTO_WITH: RelationshipSpec(
        relationship_type=RelationshipType.APPEARS_IN_PHOTO_WITH,
        directed=False,
        symmetric=True,
        allowed_src=frozenset({EntityType.PERSON}),
        allowed_dst=frozenset({EntityType.PERSON}),
        description=(
            "Face recognition found both people in the same photo; either face may still be an unconfirmed match. "
            "Not followed by default when exploring the graph."
        ),
        weight="shared photos",
    ),
    RelationshipType.CO_MENTION_OF: RelationshipSpec(
        relationship_type=RelationshipType.CO_MENTION_OF,
        directed=False,
        symmetric=True,
        allowed_src=_ALL_TYPES,
        allowed_dst=_ALL_TYPES,
        description=(
            "Two entities are named in the same piece of text, optionally within a set distance of each other. "
            "It makes many links, so it is off by default when exploring the graph."
        ),
        weight="shared chunks",
    ),
    RelationshipType.OWNS: RelationshipSpec(
        relationship_type=RelationshipType.OWNS,
        directed=True,
        symmetric=False,
        allowed_src=_ACTOR_TYPES,
        allowed_dst=frozenset({EntityType.ORGANIZATION, EntityType.LOCATION, EntityType.VEHICLE}),
        inverse_label="owned_by",
        description=(
            "A person or organization owns a company, a property or a vehicle. Phone numbers and accounts someone "
            "uses are has selector, not owns."
        ),
    ),
    RelationshipType.USES: RelationshipSpec(
        relationship_type=RelationshipType.USES,
        directed=True,
        symmetric=False,
        allowed_src=_ACTOR_TYPES,
        allowed_dst=frozenset({EntityType.VEHICLE}),
        inverse_label="used_by",
        description="A person drives, or an organization runs, a vehicle it doesn't necessarily own (a company car, a rental).",
    ),
}

# `participant_in` is derived from `event_participant` rows at read time, never stored in
# `entity_relationship` -- so it is not in `RELATIONSHIPS` (the add-connection registry).
# It is drawn only to events an analyst added to the graph (`entity.event_id`).
PARTICIPANT_IN_DESCRIPTION = (
    "A person, organization or group takes part in an event an analyst added to the graph (a meeting, trip, call, ...). "
    "The role is organizer, attendee, traveler, host or guest, the RSVP status is their answer to the invite, and "
    "the dates are the event's. Go person -> event -> person to see who met whom. Events nobody added to the graph "
    "have no link; find those in the events search."
)
PARTICIPANT_IN_ATTRIBUTES = (
    EdgeAttributeSpec(
        name="role",
        label="Event role",
        description="How the participant stands to the event",
        values=EventParticipantRole,
    ),
    EdgeAttributeSpec(
        name="rsvp_status",
        label="RSVP status",
        description="Their answer to the invite, when there was one",
        values=RsvpStatus,
    ),
)

# Worked examples for the docs page and docs/ontology.md: (source, source type, destination, destination type, note).
_P, _O, _L, _S, _G, _V, _E = (
    GraphNodeType.PERSON,
    GraphNodeType.ORGANIZATION,
    GraphNodeType.LOCATION,
    GraphNodeType.SELECTOR,
    GraphNodeType.GROUP,
    GraphNodeType.VEHICLE,
    GraphNodeType.EVENT,
)
RELATIONSHIP_EXAMPLES: dict[RelationshipType, tuple[tuple[str, GraphNodeType, str, GraphNodeType, str | None], ...]] = {
    RelationshipType.HAS_SELECTOR: (
        ("Greg Wexley", _P, "gwexley04@gmail.com", _S, None),
        ("White Toyota Hilux", _V, "A123BC77", _S, "the plate it carries"),
        ("Acme Alumni", _G, "alumni@lists.acme.com", _S, "a mailing list is reached at its list address"),
    ),
    RelationshipType.MEMBER_OF: (("Greg Wexley", _P, "Acme Alumni", _G, "posts to the list"),),
    RelationshipType.EMPLOYED_BY: (("Sara Karim", _P, "Dell Technical Division", _O, "role: engineer"),),
    RelationshipType.SUB_ORG_OF: (
        ("Dell Technical Division", _O, "Dell", _O, "tagged #division"),
        ("Dell Financial Services LLC", _O, "Dell", _O, "tagged #subsidiary"),
    ),
    RelationshipType.LOCATED_IN: (
        ("Acme Finance Dubai", _O, "Acme HQ, Sheikh Zayed Rd", _L, "the branch works from this building"),
        ("Acme HQ, Sheikh Zayed Rd", _L, "Dubai", _L, None),
    ),
    RelationshipType.LIVES_AT: (("Greg Wexley", _P, "12 Quillfield Ln, Thistlebury, DE 19998", _L, "on his licence"),),
    RelationshipType.OWNS: (
        ("Acme Holdings", _O, "Acme HQ, Sheikh Zayed Rd", _L, "owns the building"),
        ("Greg Wexley", _P, "Wexley Consulting LLC", _O, "owns the company"),
        ("Sara Karim", _P, "Sara's Range Rover", _V, "registered owner"),
    ),
    RelationshipType.USES: (("Greg Wexley", _P, "White Toyota Hilux", _V, "drives the company car"),),
    RelationshipType.EMAILED: (("gwexley04@gmail.com", _S, "sara@dell.com", _S, "40 emails"),),
    RelationshipType.CALLED: (("+971 50 123 4567", _S, "+44 7700 900123", _S, "3 calls"),),
    RelationshipType.MESSAGED: (("@gwexley", _S, "@skarim", _S, "120 messages"),),
    RelationshipType.PAID: (
        ("DE89 3704 0044 0532 0130 00", _S, "AE07 0331 2345 6789 0123 456", _S, "2 payments, Mar–Apr 2024"),
    ),
    RelationshipType.FAMILY_OF: (("Greg Wexley", _P, "Priya Wexley", _P, "role: sibling"),),
    RelationshipType.APPEARS_IN_PHOTO_WITH: (("Greg Wexley", _P, "Sara Karim", _P, "12 shared photos"),),
    RelationshipType.CO_MENTION_OF: (("Acme", _O, "Dubai", _L, "mentioned together in 9 chunks"),),
    RelationshipType.PARTICIPANT_IN: (("Greg Wexley", _P, "Board meeting, 1 May 2024", _E, "role: attendee"),),
}

ENTITY_EXAMPLES: dict[EntityType, tuple[str, ...]] = {
    EntityType.PERSON: ("Greg Wexley", "Sara Karim"),
    EntityType.ORGANIZATION: ("Dell", "Dell Technical Division", "Dell Financial Services LLC"),
    EntityType.LOCATION: ("Acme HQ, Sheikh Zayed Rd", "Dubai", "25.197, 55.274"),
    EntityType.SELECTOR: ("gwexley04@gmail.com", "+971 50 123 4567", "DE89 3704 0044 0532 0130 00"),
    EntityType.GROUP: ("Acme Alumni mailing list", "Family WhatsApp group", "Tuesday night five-a-side team"),
    EntityType.PRODUCT: ("Google Cloud", "Amazon Alexa", "Razer Blade 16"),
    EntityType.VEHICLE: ("White Toyota Hilux", "Sara's Range Rover"),
    EntityType.EVENT: ("Board meeting, 1 May 2024", "Flight DXB-LHR, 3 Jun 2024"),
}

# Co-occurrence edges that should not be walked by default relationship traversal,
# because they make the graph dense and low-signal for multi-hop questions.
LOW_SIGNAL_RELATIONSHIPS: frozenset[RelationshipType] = frozenset(
    {RelationshipType.APPEARS_IN_PHOTO_WITH, RelationshipType.CO_MENTION_OF}
)


# The heart of NER resolution: a raw extractor label -> the entity attribute it
# fills and how that resolves. A mention asserts `entity.<attribute> = value`;
# `resolution` decides whether/when that mention becomes (or attaches to) an
# entity. Extend this alongside the enums so a new label flows through.
LABEL_TO_MENTION_TARGET: dict[str, MentionTarget] = {
    "person": MentionTarget(EntityType.PERSON, "name", ResolutionPolicy.BY_NAME_MATCH),
    "organization": MentionTarget(EntityType.ORGANIZATION, "name", ResolutionPolicy.BY_NAME_MATCH),
    "company": MentionTarget(EntityType.ORGANIZATION, "name", ResolutionPolicy.BY_NAME_MATCH),
    "product": MentionTarget(EntityType.PRODUCT, "name", ResolutionPolicy.BY_NAME_MATCH),
    "group": MentionTarget(EntityType.GROUP, "name", ResolutionPolicy.BY_NAME_MATCH),
    "location": MentionTarget(EntityType.LOCATION, "name", ResolutionPolicy.MANUAL_ONLY),
    "facility": MentionTarget(EntityType.LOCATION, "name", ResolutionPolicy.MANUAL_ONLY),
    "address": MentionTarget(EntityType.LOCATION, "address", ResolutionPolicy.BY_GEOCODE),
    "coordinate": MentionTarget(EntityType.LOCATION, "coordinate", ResolutionPolicy.BY_GEOCODE),
    "phone number": MentionTarget(EntityType.SELECTOR, "value", ResolutionPolicy.BY_VALUE, SelectorType.PHONE),
    "email address": MentionTarget(EntityType.SELECTOR, "value", ResolutionPolicy.BY_VALUE, SelectorType.EMAIL),
    "ip address": MentionTarget(EntityType.SELECTOR, "value", ResolutionPolicy.BY_VALUE, SelectorType.IP),
    "passport number": MentionTarget(EntityType.SELECTOR, "value", ResolutionPolicy.BY_VALUE, SelectorType.PASSPORT),
    "national id number": MentionTarget(
        EntityType.SELECTOR, "value", ResolutionPolicy.BY_VALUE, SelectorType.NATIONAL_ID
    ),
    "imsi": MentionTarget(EntityType.SELECTOR, "value", ResolutionPolicy.BY_VALUE, SelectorType.IMSI),
    "bank account number": MentionTarget(EntityType.SELECTOR, "value", ResolutionPolicy.BY_VALUE, SelectorType.IBAN),
    "payment card number": MentionTarget(
        EntityType.SELECTOR, "value", ResolutionPolicy.BY_VALUE, SelectorType.BANK_CARD
    ),
    "social media handle": MentionTarget(
        EntityType.SELECTOR, "value", ResolutionPolicy.BY_VALUE, SelectorType.SOCIAL_HANDLE
    ),
    "cryptocurrency address": MentionTarget(
        EntityType.SELECTOR, "value", ResolutionPolicy.BY_VALUE, SelectorType.CRYPTO_ADDRESS
    ),
}

# Derived views kept for callers that only need one axis.
NER_LABEL_TO_TYPE: dict[str, EntityType] = {label: t.entity_type for label, t in LABEL_TO_MENTION_TARGET.items()}
NER_LABEL_TO_SELECTOR_TYPE: dict[str, SelectorType] = {
    label: t.selector_type for label, t in LABEL_TO_MENTION_TARGET.items() if t.selector_type is not None
}

# Resolution policy for a schema-aligned ``<entity_type>.<attribute>`` label --
# the tagset the supervised ``analytics/nerd`` model emits (e.g. ``person.name``,
# ``location.address``). Absent (type, attr) pairs fall back to ``MANUAL_ONLY``.
RESOLUTION_BY_TYPE_ATTR: dict[tuple[EntityType, str], ResolutionPolicy] = {
    (EntityType.PERSON, "name"): ResolutionPolicy.BY_NAME_MATCH,
    (EntityType.PERSON, "date_of_birth"): ResolutionPolicy.BY_NAME_MATCH,
    (EntityType.PERSON, "nationality"): ResolutionPolicy.BY_NAME_MATCH,
    (EntityType.ORGANIZATION, "name"): ResolutionPolicy.BY_NAME_MATCH,
    (EntityType.PRODUCT, "name"): ResolutionPolicy.BY_NAME_MATCH,
    (EntityType.GROUP, "name"): ResolutionPolicy.BY_NAME_MATCH,
    (EntityType.LOCATION, "name"): ResolutionPolicy.MANUAL_ONLY,
    (EntityType.LOCATION, "address"): ResolutionPolicy.BY_GEOCODE,
}

# Raw type tokens other people's NER models emit (CoNLL-2003, OntoNotes,
# spaCy, GLiNER prompts, WikiANN, ...) -> the canonical entity type. Anything
# here without an explicit attribute resolves to that type's primary attribute
# (``name`` for person/org/location). This is what lets a mention from a
# model CIPHER has never seen still land on an entity.
_EXTERNAL_TYPE_ALIASES: dict[str, EntityType] = {
    # person
    "per": EntityType.PERSON,
    "pers": EntityType.PERSON,
    "person": EntityType.PERSON,
    "people": EntityType.PERSON,
    "human": EntityType.PERSON,
    "individual": EntityType.PERSON,
    "name": EntityType.PERSON,
    "persname": EntityType.PERSON,
    "per_name": EntityType.PERSON,
    # organization
    "org": EntityType.ORGANIZATION,
    "orgs": EntityType.ORGANIZATION,
    "organization": EntityType.ORGANIZATION,
    "organisation": EntityType.ORGANIZATION,
    "company": EntityType.ORGANIZATION,
    "corp": EntityType.ORGANIZATION,
    "corporation": EntityType.ORGANIZATION,
    "institution": EntityType.ORGANIZATION,
    "agency": EntityType.ORGANIZATION,
    "group": EntityType.ORGANIZATION,
    "orgname": EntityType.ORGANIZATION,
    # location (named place -- GPE / LOC / FAC all fold here; admin level is a
    # geocode-time concern, not an NER-time one)
    "loc": EntityType.LOCATION,
    "location": EntityType.LOCATION,
    "place": EntityType.LOCATION,
    "gpe": EntityType.LOCATION,
    "geo": EntityType.LOCATION,
    "geoloc": EntityType.LOCATION,
    "fac": EntityType.LOCATION,
    "facility": EntityType.LOCATION,
    "building": EntityType.LOCATION,
    "city": EntityType.LOCATION,
    "country": EntityType.LOCATION,
    "state": EntityType.LOCATION,
    "province": EntityType.LOCATION,
    "region": EntityType.LOCATION,
    "territory": EntityType.LOCATION,
    "landmark": EntityType.LOCATION,
    "poi": EntityType.LOCATION,
    "locname": EntityType.LOCATION,
}
# Raw labels that specifically mean a postal address (LOCATION.address, not .name).
_EXTERNAL_ADDRESS_ALIASES: frozenset[str] = frozenset(
    {
        "address",
        "addr",
        "street address",
        "street_address",
        "postal address",
        "postal_address",
        "mailing address",
        "full address",
        "location.address",
        "loc.address",
        "gpe.address",
    }
)
# Raw attribute tokens -> canonical attribute name.
_EXTERNAL_ATTR_ALIASES: dict[str, str] = {
    "name": "name",
    "fullname": "name",
    "full_name": "name",
    "label": "name",
    "value": "name",
    "address": "address",
    "addr": "address",
    "street": "address",
    "dob": "date_of_birth",
    "birthdate": "date_of_birth",
    "date_of_birth": "date_of_birth",
    "nationality": "nationality",
    "citizenship": "nationality",
    "country_of_citizenship": "nationality",
}


def _normalize_label_key(label: str) -> str:
    """Lower-case, drop a ``B-``/``I-``/``E-``/``S-`` IOB prefix, unify separators to ``.``."""
    key = label.strip().lower()
    if len(key) > 2 and key[1] == "-" and key[0] in "bielsu":
        key = key[2:]
    return key.replace("::", ".").replace(":", ".").replace("/", ".").replace(" - ", ".").replace("__", ".")


def mention_target(label: str) -> MentionTarget | None:
    """Resolve *any* extractor's raw label to a ``(entity_type, attribute, resolution)``.

    Handled, in order:

    * the flat zero-shot labels this repo's own extractors emit (``person``,
      ``address``, ``phone number``, ...);
    * the schema-aligned ``<entity_type>.<attribute>`` form the supervised
      ``analytics/nerd`` model emits (``person.name``, ``location.address``);
    * an unfamiliar label from a third-party model -- CoNLL/OntoNotes/spaCy
      tags (``PER``, ``B-GPE``, ``ORG``), verbose names (``street address``),
      or ``TYPE.ATTR`` / ``TYPE:ATTR`` / ``TYPE/ATTR`` with a synonym on either
      side. Falls back to the type's ``name`` attribute when no attribute is given.

    Returns ``None`` only when nothing plausibly maps -- the caller then keeps
    the mention unresolved rather than guessing.
    """
    key = _normalize_label_key(label)

    hit = LABEL_TO_MENTION_TARGET.get(key)
    if hit is not None:
        return hit

    if key in _EXTERNAL_ADDRESS_ALIASES:
        return MentionTarget(EntityType.LOCATION, "address", ResolutionPolicy.BY_GEOCODE)

    type_str, sep, attr_str = key.partition(".")
    if not sep and "_" in key:
        # ``person_name`` / ``org_name`` -- but not ``date_of_birth``: only split
        # when the head is a recognised type token.
        head, _, tail = key.partition("_")
        if head in _EXTERNAL_TYPE_ALIASES or head in {e.value for e in EntityType}:
            type_str, sep, attr_str = head, "_", tail

    etype: EntityType | None = None
    try:
        etype = EntityType(type_str)
    except ValueError:
        etype = _EXTERNAL_TYPE_ALIASES.get(type_str)
    if etype is None:
        return None

    attr = "name"
    if sep and attr_str:
        attr = _EXTERNAL_ATTR_ALIASES.get(attr_str.replace(" ", "_"), attr_str)
    if attr not in attributes_for(etype):
        attr = "name" if "name" in attributes_for(etype) else next(iter(attributes_for(etype)), None)
    if attr is None:
        return None
    return MentionTarget(etype, attr, RESOLUTION_BY_TYPE_ATTR.get((etype, attr), ResolutionPolicy.MANUAL_ONLY))


# Whole-word tokens that mark a name as an organization rather than a person --
# legal forms, functional mailbox roles, and newsletter/automation senders.
_ORG_WORD_RE = re.compile(
    r"\b(inc|llc|ltd|l\.?p|corp|co|gmbh|s\.?a|plc|ag|nv|pty|group|holdings?|"
    r"team|support|sales|billing|accounts?|info|admin|hr|it|noreply|no-reply|"
    r"newsletter|digest|notifications?|updates?|alerts?|service|services|helpdesk|"
    r"care|mailer|marketing|news|store|shop|bank|company|foundation|institute|"
    r"university|college|school|dept|department|office|bureau|agency|ministry|"
    r"committee|council|association|society|federation|union|club|partners?|"
    r"solutions?|systems?|technologies|labs?|media|press|studio|studios)\b",
    re.IGNORECASE,
)
# Two or three Title-Case tokens (optional single-letter middle initial) and
# nothing else -- the shape of a personal name.
_PERSON_RE = re.compile(r"^[A-Z][a-z]+(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-z]+){1,2}$")
# An email address is a selector, not an actor name -- no person/organization guess.
_ADDRESS_RE = re.compile(r"<?\S+@\S+\.\S+>?")


def guess_actor_type(name: str) -> EntityType | None:
    """Heuristic person-vs-organization guess for a bare display name.

    Returns `PERSON` or `ORGANIZATION` only on a strong signal, else `None`
    (the analyst decides). Used to pre-select a choice in the review queue; it
    never resolves anything on its own.
    """
    text = (name or "").strip()
    if not text:
        return None
    if _ADDRESS_RE.fullmatch(text):
        return None
    lowered = text.lower()
    if (
        _ORG_WORD_RE.search(text)
        or "&" in text
        or any(ch.isdigit() for ch in text)
        or lowered.startswith("the ")
        or (text.isupper() and len(text) > 1)
        or len(text.split()) >= 4
    ):
        return EntityType.ORGANIZATION
    if _PERSON_RE.match(text):
        return EntityType.PERSON
    return None


def default_ner_labels() -> list[str]:
    """The default zero-shot *entity* label set, derived from the ontology."""
    return list(LABEL_TO_MENTION_TARGET.keys())


def default_relation_labels() -> list[str]:
    """The default zero-shot *relation* label set for zero-shot (GLiNER2.5) extraction.

    Human-readable phrasings of the directed relationship types; map a
    prediction back with `RELATION_LABEL_TO_TYPE`.
    """
    return list(RELATION_LABEL_TO_TYPE.keys())


RELATION_LABEL_TO_TYPE: dict[str, RelationshipType] = {
    "has phone or email": RelationshipType.HAS_SELECTOR,
    "member of": RelationshipType.MEMBER_OF,
    "employed by": RelationshipType.EMPLOYED_BY,
    "part of organization": RelationshipType.SUB_ORG_OF,  # the recognizer's prompt label; keep its wording
    "located in": RelationshipType.LOCATED_IN,
    "family of": RelationshipType.FAMILY_OF,
    "owns": RelationshipType.OWNS,
}


def validate_relationship(
    *, relationship_type: RelationshipType, src_type: EntityType, dst_type: EntityType, role: str | None = None
) -> None:
    """Check that an edge of this type is allowed between these endpoint types, with this role.

    A selector may be ``member_of`` a group (an alias's addresses, a chat's phones); which selectors a
    particular kind of group takes is checked by ``cipher.schemas.graph.group.check_member``.

    Args:
        relationship_type: The edge type.
        src_type: Entity type of the edge source.
        dst_type: Entity type of the edge destination.
        role: The edge's ``attributes['role']``, when it has one.

    Raises:
        ValueError: If the relationship type is unknown, the endpoints are not permitted, or the role is not
            one this edge takes.
    """
    spec = RELATIONSHIPS.get(relationship_type)
    if spec is None:
        raise ValueError(f"Unknown relationship type: {relationship_type}")
    is_group_member = (
        relationship_type == RelationshipType.MEMBER_OF
        and src_type == EntityType.SELECTOR
        and dst_type == EntityType.GROUP
    )
    is_allowed = src_type in spec.allowed_src and dst_type in spec.allowed_dst
    is_allowed_reversed = spec.symmetric and dst_type in spec.allowed_src and src_type in spec.allowed_dst
    if not (is_group_member or is_allowed or is_allowed_reversed):
        raise ValueError(f"Relationship '{relationship_type}' is not allowed from '{src_type}' to '{dst_type}'")
    if role is not None:
        spec = edge_attribute(relationship_type=relationship_type, name="role")
        if spec is None or (relationship_type == RelationshipType.MEMBER_OF and dst_type != EntityType.GROUP):
            raise ValueError(f"{relationship_type} edges take no role")
        if spec.values and role not in {r.value for r in spec.values}:
            raise ValueError(f"role must be one of: {', '.join(r.value for r in spec.values)}")


RELATIONSHIP_LABELS: dict[RelationshipType, str] = {
    RelationshipType.HAS_SELECTOR: "Has selector",
    RelationshipType.MEMBER_OF: "Member of",
    RelationshipType.EMPLOYED_BY: "Employed by",
    RelationshipType.SUB_ORG_OF: "Sub-organization of",
    RelationshipType.LOCATED_IN: "Located in",
    RelationshipType.LIVES_AT: "Lives at",
    RelationshipType.EMAILED: "Emailed",
    RelationshipType.CALLED: "Called",
    RelationshipType.MESSAGED: "Messaged",
    RelationshipType.PAID: "Paid",
    RelationshipType.FAMILY_OF: "Family",
    RelationshipType.APPEARS_IN_PHOTO_WITH: "Appears in photo with",
    RelationshipType.CO_MENTION_OF: "Co-mentioned with",
    RelationshipType.OWNS: "Owns",
    RelationshipType.PARTICIPANT_IN: "Participant in",
}


def relationship_label(relationship_type: RelationshipType) -> str:
    """Human label for a relationship type."""
    return RELATIONSHIP_LABELS.get(relationship_type, relationship_type.value.replace("_", " ").capitalize())


class RelationshipExample(BaseModel):
    """One worked example of an edge, for the docs."""

    src: str
    src_type: GraphNodeType
    dst: str
    dst_type: GraphNodeType
    note: str | None = Field(default=None)


class OntologyEntityType(BaseModel):
    """Wire form of a ``TypeSpec``."""

    entity_type: EntityType
    label: str
    label_plural: str
    description: str
    selector_types: list[SelectorType] = Field(default_factory=list)
    mention_attributes: list[str] = Field(default_factory=list)
    found_by: str | None = Field(default=None, description="The pipeline steps that find it in the data; null = none")
    examples: list[str] = Field(default_factory=list)


class OntologyEdgeAttribute(BaseModel):
    """Wire form of an ``EdgeAttributeSpec``."""

    name: str
    label: str
    description: str
    values: list[str] = Field(default_factory=list, description="Allowed values; empty = free text")


class OntologyRelationship(BaseModel):
    """Wire form of a ``RelationshipSpec`` -- one source of truth for the connection UI."""

    relationship_type: RelationshipType
    label: str
    directed: bool
    symmetric: bool
    allowed_src: list[EntityType]
    allowed_dst: list[EntityType]
    inverse_label: str | None = None
    description: str
    attributes: list[OntologyEdgeAttribute] = Field(default_factory=list, description="What the edge may carry")
    weight: str | None = Field(default=None, description="What the edge's weight counts; None = unweighted")
    is_low_signal: bool = Field(default=False, description="Not walked by default graph traversal")
    examples: list[RelationshipExample] = Field(default_factory=list)


class OntologyGroupField(BaseModel):
    """A field a kind of group needs (or may carry) beyond a name."""

    name: str
    description: str
    is_required: bool


class OntologyGroupKind(BaseModel):
    """Wire form of one group kind's model: what it is, who can join, what it needs."""

    kind: GroupKind
    label: str
    description: str
    member_entity_types: list[EntityType]
    member_selector_types: list[SelectorType]
    fields: list[OntologyGroupField] = Field(default_factory=list)
    roles: list[GroupRole] = Field(default_factory=lambda: list(GroupRole))


class OntologyEntitySource(BaseModel):
    """Wire form of one entity source: its label, and whether a model produced it (annotation colour)."""

    source: EntitySource
    label: str
    description: str
    is_model_output: bool


class OntologyMentionSource(BaseModel):
    """Wire form of one mention source: its label, and whether a model produced it (annotation colour)."""

    source: MentionSource
    label: str
    description: str
    is_model_output: bool
    is_in_body_text: bool = Field(description="Its evidence is a span in body text (opens as a text search)")


class OntologyRelationshipSource(BaseModel):
    """Wire form of one relationship source: its label, and whether a model produced it (annotation colour)."""

    source: RelationshipSource
    label: str
    description: str
    is_model_output: bool


class Ontology(BaseModel):
    """The full entity-layer registry, served so the frontend never hard-codes it."""

    entity_types: list[EntityType]
    entities: list[OntologyEntityType] = Field(default_factory=list)
    selector_types: list[SelectorType]
    selector_subtypes: dict[SelectorType, list[SelectorSubtype]]
    relationships: list[OntologyRelationship]
    derived_relationships: list[OntologyRelationship] = Field(
        default_factory=list, description="Edges computed at read time, never stored or added by hand"
    )
    group_kinds: list[OntologyGroupKind] = Field(
        default_factory=list, description="Each kind of group, from its model in schemas/graph/group.py"
    )
    entity_sources: list[OntologyEntitySource] = Field(default_factory=list, description="How an entity came to exist")
    mention_sources: list[OntologyMentionSource] = Field(default_factory=list, description="What found a mention")
    relationship_sources: list[OntologyRelationshipSource] = Field(
        default_factory=list, description="How a relationship was established"
    )


def _examples(relationship_type: RelationshipType) -> list[RelationshipExample]:
    return [
        RelationshipExample(src=src, src_type=src_type, dst=dst, dst_type=dst_type, note=note)
        for src, src_type, dst, dst_type, note in RELATIONSHIP_EXAMPLES.get(relationship_type, ())
    ]


def _edge_attributes(specs: tuple[EdgeAttributeSpec, ...]) -> list[OntologyEdgeAttribute]:
    return [
        OntologyEdgeAttribute(
            name=a.name,
            label=a.label,
            description=a.description,
            values=[v.value for v in a.values] if a.values else [],
        )
        for a in specs
    ]


def build_ontology() -> Ontology:
    """Assemble the ontology registry for the API."""
    relationships = [
        OntologyRelationship(
            relationship_type=rt,
            label=relationship_label(rt),
            directed=spec.directed,
            symmetric=spec.symmetric,
            allowed_src=sorted(spec.allowed_src),
            allowed_dst=sorted(spec.allowed_dst),
            inverse_label=spec.inverse_label,
            description=spec.description,
            attributes=_edge_attributes(EDGE_ATTRIBUTES.get(rt, ())),
            weight=spec.weight,
            is_low_signal=rt in LOW_SIGNAL_RELATIONSHIPS,
            examples=_examples(rt),
        )
        for rt, spec in RELATIONSHIPS.items()
    ]
    participant_in = OntologyRelationship(
        relationship_type=RelationshipType.PARTICIPANT_IN,
        label=relationship_label(RelationshipType.PARTICIPANT_IN),
        directed=True,
        symmetric=False,
        allowed_src=sorted(_EVENT_PARTICIPANT_TYPES),
        allowed_dst=[EntityType.EVENT],
        description=PARTICIPANT_IN_DESCRIPTION,
        attributes=_edge_attributes(PARTICIPANT_IN_ATTRIBUTES),
        examples=_examples(RelationshipType.PARTICIPANT_IN),
    )
    entities = [
        OntologyEntityType(
            entity_type=et,
            label=spec.label_singular,
            label_plural=spec.label_plural,
            description=spec.description,
            selector_types=sorted(spec.allowed_selector_types),
            mention_attributes=sorted(spec.mention_attributes),
            found_by=spec.found_by or None,
            examples=list(ENTITY_EXAMPLES.get(et, ())),
        )
        for et, spec in ONTOLOGY.items()
    ]
    subtypes: dict[SelectorType, list[SelectorSubtype]] = {typ: sorted(subs) for typ, subs in SELECTOR_SUBTYPES.items()}
    return Ontology(
        entity_types=list(EntityType),
        entities=entities,
        selector_types=list(SelectorType),
        selector_subtypes=subtypes,
        relationships=relationships,
        derived_relationships=[participant_in],
        entity_sources=[
            OntologyEntitySource(
                source=source, label=spec.label, description=spec.description, is_model_output=spec.is_model_output
            )
            for source, spec in ENTITY_SOURCES.items()
        ],
        mention_sources=[
            OntologyMentionSource(
                source=source,
                label=spec.label,
                description=spec.description,
                is_model_output=spec.is_model_output,
                is_in_body_text=spec.is_in_body_text,
            )
            for source, spec in MENTION_SOURCES.items()
        ],
        relationship_sources=[
            OntologyRelationshipSource(
                source=source, label=spec.label, description=spec.description, is_model_output=spec.is_model_output
            )
            for source, spec in RELATIONSHIP_SOURCES.items()
        ],
    )


def ontology_summary_for_llm() -> str:
    """Render a compact catalog of entity and relationship types for agent instructions."""
    lines = ["Entity types:"]
    for spec in ONTOLOGY.values():
        lines.append(f"  - {spec.entity_type}: {spec.description}")
    lines.append("Relationship types (source -> destination; [weight = what it counts] if rankable):")
    for spec in RELATIONSHIPS.values():
        src = "|".join(sorted(t.value for t in spec.allowed_src))
        dst = "|".join(sorted(t.value for t in spec.allowed_dst))
        arrow = "->" if spec.directed else "<->"
        weight = f" [weight = {spec.weight}]" if spec.weight else ""
        lines.append(f"  - {spec.relationship_type} ({src} {arrow} {dst}){weight}: {spec.description}")
    lines.append(f"  - {RelationshipType.PARTICIPANT_IN} (person|organization -> event): {PARTICIPANT_IN_DESCRIPTION}")
    return "\n".join(lines)


WEIGHTED_RELATIONSHIPS: frozenset[RelationshipType] = frozenset(t for t, spec in RELATIONSHIPS.items() if spec.weight)

WeightedRelationshipType = StrEnum(
    "WeightedRelationshipType", {t.name: t.value for t in RelationshipType if t in WEIGHTED_RELATIONSHIPS}
)
"""The relationship types whose `weight` is meaningful to rank by -- generated from `RELATIONSHIPS`."""
