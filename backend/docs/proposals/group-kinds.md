# Group kinds with their own rules

**Design only** (2026-12-15). Today a group's `kind` is a label. Every group may hold the same
selectors (email, phone, social handle), membership is a `member_of` edge that must start at a
person, and nothing checks either against the kind. This proposal makes each kind its own Pydantic
model -- documented in its docstring and fields, typed with what can be a member and what must be
known -- validated when a group is created and whenever a member is added.

## 1. Where it stands

- `entity_group` (1:1 with `entity`): `kind`, `key`, `platform`, `description`. Kinds:
  `mailing_list`, `distribution_list`, `shared_mailbox`, `chat_group`, `broadcast_channel`,
  `analyst_set`, `club` (added 2026-12-15).
- `member_of`: person → organization | group. `has_selector`: person | organization | group |
  vehicle → selector. Neither looks at the group's kind.
- Producers: `extract-relationships` makes mailing lists (`List-Id`; members are posters who resolve
  to one person) and distribution lists (`dl-…` addresses; members unknown). **Save as group** on the
  graph page makes analyst sets. Nothing makes chat groups, channels, shared mailboxes or clubs.
- Dev database: 41 groups, all distribution lists, no member edges.
- `validate_relationship` is the single check, called from five places: the entity repository's
  edge insert, the mention-relationship repository (both directions), three routes in
  `routes/entities.py` and one in `routes/graph.py`.

## 2. One model per kind

Each kind is a Pydantic model in `schemas/graph/group.py`; its docstring and `Field` descriptions are
the documentation, and the ontology page renders them (`model_json_schema()`), so there is no separate
rules table to keep in step. What the kind allows is typed on the model itself:

```python
class EmailAlias(GroupBase):
    """An address that forwards to a few named inboxes (`team-ops@acme.com`).

    Members are the addresses it expands to, or the people behind them. The data rarely says who made
    it, so it has no required owner.
    """

    kind: Literal[GroupKind.EMAIL_ALIAS]
    address: str = Field(description="The alias address; becomes the group's has_selector email")
    member_types: ClassVar[MemberTypes] = MemberTypes(entities={EntityType.PERSON}, selectors={SelectorType.EMAIL})


class ChatGroup(GroupBase):
    """A group chat on a messaging app (a family WhatsApp group). The chat id is `key`."""

    kind: Literal[GroupKind.CHAT_GROUP]
    platform: str = Field(description="whatsapp, telegram, signal, slack, ...")
    member_types: ClassVar[MemberTypes] = MemberTypes(
        entities={EntityType.PERSON}, selectors={SelectorType.PHONE, SelectorType.SOCIAL_HANDLE}
    )


class Club(GroupBase):
    """People who meet or play together: a rec sports team, a cooking club, a book group."""

    kind: Literal[GroupKind.CLUB]
    member_types: ClassVar[MemberTypes] = MemberTypes(entities={EntityType.PERSON})


Group = Annotated[EmailAlias | MailingList | DistributionList | SharedMailbox | ChatGroup | BroadcastChannel
                  | Club | AnalystSet, Field(discriminator="kind")]
```

The kinds and what each model would say:

| Kind | Members | Required fields | Example |
|---|---|---|---|
| `email_alias` (new) | email addresses, people | `address` | `team-ops@acme.com` expanding to three inboxes |
| `mailing_list` | email addresses, people | `address` (list/post address) | Acme Alumni list |
| `distribution_list` | email addresses, people | `address` | `dl-finance@acme.com` |
| `shared_mailbox` | people | `address` | `support@acme.com` read by two agents |
| `chat_group` | phones, social handles, people | `platform` (chat id is `key`) | Family WhatsApp group |
| `broadcast_channel` | social handles, people (subscribers) | `platform` | a public Telegram channel |
| `club` | people only | -- | Tuesday night five-a-side team, a cooking club |
| `analyst_set` | any entity | -- | a saved community |

`email_alias` vs `distribution_list`: an alias forwards to a few named inboxes; a distribution list
is an Exchange list (`dl-…`). They could be one model; kept apart here because the producers differ.

## 3. Roles instead of a creator field

The creator, owner and admins are people (or handles), so they are members with a role, not a column:
`member_of.attributes.role` ∈ `owner | admin | member`, like the job title on `employed_by`. A group can
then have several admins, and "who created it" is "its owner member".

An owner is **not required** for most kinds: an alias or distribution list seen in email headers
never says who made it, and requiring one would stop us recording groups we can plainly see. Require
an owner only where every source states it (a chat export's group creator); otherwise it is filled in
when evidence turns up.

## 4. Enforcement

1. **Create**: `GroupCreate` is the discriminated union above, so a missing `address` on an alias or
   `platform` on a chat group fails validation with the field's own description. The repository turns
   `address` into the group's `has_selector` edge in the same transaction.
2. **Edges**: `validate_relationship` gains an optional `dst_group_kind`; for `member_of` into a group it
   checks the source against that kind's model's `member_types` and the role against `GroupRole`. The
   five callers load the group's kind when an end is a group -- one lookup per batch.
3. **Ontology**: `member_of.allowed_src` widens to person | selector; the model's `member_types` is what
   stops a phone joining a club.
4. **Change of kind**: re-validate the group as the new model and every member against its
   `member_types`; a 409 lists what doesn't fit.

## 5. Migration

- Add `email_alias` (and `team` if kept apart) to `GroupKind`; the `kind` column is VARCHAR(17), so
  no schema change.
- Existing rows: 41 distribution lists, no members -- all already valid.
- No new tables (`member_of` roles are edge attributes). Kind-specific fields with no column today
  (`address`) are written as the `has_selector` edge, not stored twice.

## 6. Open questions

- **Chat ids**: a WhatsApp group or Slack channel has an id and maybe an invite link, neither a
  selector type today. The id stays in `key`; add a selector type only if two groups must be matched
  across datasets by it.
- **Producers**: chat exports (WhatsApp/Telegram/Signal) and alias expansion headers
  (`X-Original-To`, `Delivered-To`) are the obvious first sources; each is its own step.
- **Extraction of clubs from text**: the name finder only labels organizations, so "the Tuesday cook
  club" lands as an organization. Either add a group label or a review action that turns an
  organization into a group.
