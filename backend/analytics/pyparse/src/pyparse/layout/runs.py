"""Formatted runs inside a paragraph, shared by the Office formats (Word, PowerPoint, Excel shared strings).

A paragraph's runs with different formatting become `<sN>` groups (the most-used formatting stays
untagged). On write, the runs are rebuilt from the new text in its own order, each piece taking its
group's run properties, so formatting survives a translation that reorders words. Runs inside links
or next to fields stay where they are and get their piece in place.
"""

import re
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass

from lxml import etree

_TAG = re.compile(r"<(/?)s(\d+)>")
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


@dataclass(frozen=True, slots=True)
class Markup:
    """Element names of one format's runs: run, run properties, text."""

    run: str
    properties: str
    text: str
    preserve_space: bool = True


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
WORD = Markup(run=f"{_W}r", properties=f"{_W}rPr", text=f"{_W}t")
DRAWING = Markup(run=f"{_A}r", properties=f"{_A}rPr", text=f"{_A}t", preserve_space=False)
SHEET = Markup(run=f"{_S}r", properties=f"{_S}rPr", text=f"{_S}t")


def text_runs(paragraph, markup: Markup) -> list:  # noqa: ANN001 -- lxml element
    """The paragraph's runs that hold text."""
    return [run for run in paragraph.iter(markup.run) if run.find(markup.text) is not None]


def _run_text(run, markup: Markup) -> str:  # noqa: ANN001
    return "".join(t.text or "" for t in run.iter(markup.text))


def _style_key(run, markup: Markup) -> str:  # noqa: ANN001
    properties = run.find(markup.properties)
    return "" if properties is None else etree.tostring(properties).decode()


def _groups(runs: list, markup: Markup) -> tuple[list[int], int]:
    """Group index per run (same formatting, same group) and the group that stays untagged."""
    keys: list[str] = []
    indexes = []
    for run in runs:
        key = _style_key(run, markup)
        if key not in keys:
            keys.append(key)
        indexes.append(keys.index(key))
    weight = Counter()
    for run, group in zip(runs, indexes, strict=True):
        weight[group] += len(_run_text(run, markup))
    return indexes, weight.most_common(1)[0][0] if weight else 0


def tagged_text(runs: list, markup: Markup) -> str:
    """The runs' text with every non-base formatting group wrapped in `<sN>` tags."""
    groups, base = _groups(runs, markup)
    parts = []
    for run, group in zip(runs, groups, strict=True):
        text = _run_text(run, markup)
        parts.append(text if group == base or not text.strip() else f"<s{group + 1}>{text}</s{group + 1}>")
    return re.sub(r"</s(\d+)><s\1>", "", "".join(parts))


def _pieces(text: str) -> list[tuple[int | None, str]]:
    """(group number or None for untagged, text) in order; unbalanced tags count as untagged text."""
    pieces, stack, cursor = [], [], 0
    for match in _TAG.finditer(text):
        if match.start() > cursor:
            pieces.append((stack[-1] if stack else None, text[cursor : match.start()]))
        closing, number = match.group(1) == "/", int(match.group(2))
        if closing:
            if stack and stack[-1] == number:
                stack.pop()
        else:
            stack.append(number)
        cursor = match.end()
    pieces.append((stack[-1] if stack else None, text[cursor:]))
    return [(group, piece) for group, piece in pieces if piece]


def _set_text(run, text: str, markup: Markup) -> None:  # noqa: ANN001
    texts = list(run.iter(markup.text))
    for extra in texts[1:]:
        extra.getparent().remove(extra)
    texts[0].text = text
    if markup.preserve_space:
        texts[0].set(_XML_SPACE, "preserve")


def rewrite(paragraph, text: str, markup: Markup) -> None:  # noqa: ANN001
    """Replace the paragraph's run text with `text` (`<sN>`-tagged), keeping each group's formatting."""
    runs = text_runs(paragraph, markup)
    if not runs:
        return
    simple = all(child.tag in {markup.properties, markup.text} for run in runs for child in run) and all(
        run.getparent() is paragraph for run in runs
    )
    groups, base = _groups(runs, markup)
    if not simple:
        _rewrite_in_place(runs, groups, base, text, markup)
        return
    template = {group: runs[groups.index(group)] for group in set(groups)}
    parent = paragraph
    position = list(parent).index(runs[0])
    for run in runs:
        parent.remove(run)
    for offset, (group, piece) in enumerate(_pieces(text)):
        source = template.get(group - 1 if group else base, template[base])
        run = deepcopy(source)
        _set_text(run, piece, markup)
        parent.insert(position + offset, run)


def _rewrite_in_place(runs: list, groups: list[int], base: int, text: str, markup: Markup) -> None:
    """Runs inside links or next to fields stay where they are: each stretch of one formatting gets its piece.

    Works when the new text keeps the formatted pieces in the source's order; otherwise all the text goes
    into the first run (formatting inside the paragraph is lost, its words are not).
    """
    stretches: list[tuple[int | None, list]] = []
    for run, group in zip(runs, groups, strict=True):
        tag = None if group == base else group + 1
        if stretches and stretches[-1][0] == tag:
            stretches[-1][1].append(run)
        else:
            stretches.append((tag, [run]))
    pieces = _pieces(text)
    if [tag for tag, _ in pieces] == [tag for tag, _ in stretches]:
        for (_, piece), (_, stretch) in zip(pieces, stretches, strict=True):
            _set_text(stretch[0], piece, markup)
            for run in stretch[1:]:
                _set_text(run, "", markup)
        return
    _set_text(runs[0], _TAG.sub("", text), markup)
    for run in runs[1:]:
        _set_text(run, "", markup)
