"""The label written in front of a phone number: is it one, and what is the number for.

`Home phone: …`, `Cell …`, `F: …`, `Telephone Number: …`, `under the name Nick and phone number …`.
Only the text on the number's own line counts, and the label nearest the number wins
(`Phone: 555-0100  Fax:` is about whatever follows `Fax:`).
"""

import re

from cipher.schemas.graph.ontology import PhoneKind

# a label is read on the number's own line, at most this far before it
LABEL_WINDOW = 40

_KIND_WORDS: tuple[tuple[PhoneKind, str], ...] = (
    (PhoneKind.FAX, r"fax|facsimile|факс|telefax"),
    (PhoneKind.MOBILE, r"cell(?:ular)?|mobile|mob|móvil|movil|celular|handy|portable|моб\w*|сотов\w*|手机"),
    (PhoneKind.HOME, r"home|house|residence|res|domicile|casa|privat|дом\w*"),
    (PhoneKind.WORK, r"work|office|business|bus|direct|desk|oficina|büro|buro|bureau|раб\w*|办公"),
)
# one-letter labels only count followed by `:` or `.` (`M: 555…`, `F. 555…`)
_LETTERS = {
    "m": PhoneKind.MOBILE,
    "c": PhoneKind.MOBILE,
    "h": PhoneKind.HOME,
    "w": PhoneKind.WORK,
    "o": PhoneKind.WORK,
    "f": PhoneKind.FAX,
}
_KIND_RE = re.compile(
    "|".join(f"(?P<{kind.value}>\\b(?:{words})\\b)" for kind, words in _KIND_WORDS)
    + r"|(?P<letter>(?<![\w.])[mchwof]\s*[:.])",
    re.IGNORECASE,
)
_PHONE_WORD_RE = re.compile(
    r"\b(?:phone|tel|tele|telephone|ph|cell|mobile|mob|fax|number|no|whatsapp|"
    r"телефон|тел|моб|teléfono|telefono|telefon|téléphone|电话|手机|هاتف|جوال)\b"
    r"|(?<![\w.])[mchwfpt]\s*:",
    re.IGNORECASE,
)


# between a kind word and the number only punctuation or phone words (`Home phone no.:`), else it is prose
_TAIL_RE = re.compile(r"^(?:[\s:.|()\-/#]|phone|tel(?:ephone)?|ph|number|no|num)*$", re.IGNORECASE)


def _label_text(before: str) -> str:
    """The part of `before` on the number's own line, at most `LABEL_WINDOW` characters."""
    return before.rsplit("\n", 1)[-1][-LABEL_WINDOW:]


def is_phone_label(before: str) -> bool:
    """Whether the text right before a number labels it a phone (`Phone:`, `Home phone`, `phone number`)."""
    return bool(_PHONE_WORD_RE.search(_label_text(before)) or phone_label_kind(before))


def phone_label_kind(before: str) -> PhoneKind | None:
    """What the label right before a number says it is for; None for a bare `Phone:` or no label.

    Args:
        before: Text preceding the number, e.g. the end of its line.
    """
    label = _label_text(before)
    found = None
    for match in _KIND_RE.finditer(label):
        found = match
    if found is None or not _TAIL_RE.match(label[found.end() :]):
        return None
    if found.lastgroup == "letter":
        return _LETTERS[found.group().strip(" :.").lower()]
    return PhoneKind(found.lastgroup)
