"""HTML (an email's rendered body): each leaf block's text as a segment, written back into the same elements.

A leaf block is a block element (paragraph, cell, list item, heading, div) holding no other block. Its
inline children (links, bold, spans) become `<sN>` groups so the translation keeps them in place; `<br>`
is a newline, and other whitespace folds to a space as a browser shows it (kept inside `<pre>`). A child holding further markup is rewritten as plain text inside its own element; text-less
children (images) stay at the start of the block. Text loose beside a nested block (`<div>Hi<p>..</p>bye</div>`)
is a segment of its own (`loose{n}`), one per stretch between blocks, rewritten where it sits. Everything
else (styles, attributes) is kept.
"""

import re
from collections.abc import Callable
from copy import deepcopy

from lxml import etree, html

from cipher.schemas.content.layout import DocumentLayout, Segment, SegmentAnchor

BLOCKS = frozenset(
    [
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "caption",
        "center",
        "dd",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    ]
)
_SHOWN_EMPTY = frozenset(
    {"img", "svg", "picture", "video", "audio", "iframe", "object", "embed", "input", "hr", "canvas", "br"}
)
_SKIP = frozenset({"script", "style", "head", "title", "noscript"})
_TAG = re.compile(r"<(/?)s(\d+)>")
_SPACE = re.compile(r"[ \t\n\r\f]+")
_NOT_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _tag(element: etree._Element) -> str:
    return element.tag.lower() if isinstance(element.tag, str) else ""


def _is_inert(element: etree._Element) -> bool:
    """Never translated, always kept: comments, scripts, styles."""
    return not _tag(element) or _tag(element) in _SKIP


def _leaf_blocks(root: etree._Element) -> list[etree._Element]:
    return [
        element
        for element in root.iter()
        if _tag(element) in BLOCKS and not any(_tag(child) in BLOCKS for child in element.iterdescendants())
    ]


def _holds_block(element: etree._Element) -> bool:
    return any(_tag(child) in BLOCKS for child in element.iterdescendants())


def _is_boundary(element: etree._Element) -> bool:
    """Ends a stretch of loose text: a block, anything holding one, a comment, a script or style."""
    tag = _tag(element)
    return _is_inert(element) or tag in BLOCKS or _holds_block(element)


def _loose_runs(root: etree._Element) -> list[tuple[etree._Element, etree._Element | None, list[etree._Element]]]:
    """Each stretch of loose text: (parent, the boundary child it follows or None, its inline children)."""
    runs = []
    for parent in root.iter():
        if _tag(parent) in _SKIP or not _holds_block(parent):
            continue
        after, inline = None, []
        for child in parent:
            if _is_boundary(child):
                runs.append((parent, after, inline))
                after, inline = child, []
            else:
                inline.append(child)
        runs.append((parent, after, inline))
    return runs


def _run_holder(parent: etree._Element, after: etree._Element | None, inline: list[etree._Element]) -> etree._Element:
    holder = html.Element("div")
    holder.text = after.tail if after is not None else parent.text
    for child in inline:
        holder.append(deepcopy(child))
    return holder


def _inline_text(element: etree._Element, *, shown: Callable[[str | None], str]) -> str:
    """An inline child's text as shown, a nested `<br>` as a newline."""
    parts = [shown(element.text)]
    for child in element:
        if _tag(child) == "br":
            parts.append("\n")
        elif not _is_inert(child):
            parts.append(_inline_text(child, shown=shown))
        parts.append(shown(child.tail))
    return "".join(parts)


def _is_spacer(element: etree._Element) -> bool:
    """An element holding only spaces (`<span><b>&nbsp;</b></span>`): they join the text, the element is dropped."""
    if _is_inert(element) or any(_tag(node) in _SHOWN_EMPTY for node in element.iter()):
        return False
    text = element.text_content()
    return bool(text) and not text.strip()


def _line_breaks(element: etree._Element) -> int:
    """How many `<br>` an element holding nothing else visible wraps (`<span><br></span>`); 0 otherwise."""
    if _is_inert(element) or element.text_content().strip():
        return 0
    if any(_tag(node) in _SHOWN_EMPTY - {"br"} for node in element.iter()):
        return 0
    return sum(_tag(node) == "br" for node in element.iter())


def _tagged(block: etree._Element, *, preformatted: bool = False) -> str:
    """The block's text with inline children as `<sN>` groups; `preformatted` keeps source whitespace."""
    preformatted = preformatted or any(_tag(node) == "pre" for node in block.iterancestors()) or _tag(block) == "pre"

    def shown(text: str | None) -> str:
        return (text or "") if preformatted else _SPACE.sub(" ", text or "")

    parts = [shown(block.text)]
    for number, child in enumerate(block, start=1):
        tag = _tag(child)
        if tag == "br":
            parts.append("\n")
        elif not _is_inert(child) and (text := _inline_text(child, shown=shown)).strip():
            parts.append(f"<s{number}>{text}</s{number}>")
        elif breaks := _line_breaks(child):
            parts.append("\n" * breaks)
        elif _is_spacer(child):
            parts.append(shown(child.text_content()))
        parts.append(shown(child.tail))
    return "".join(parts)


def _segments(root: etree._Element) -> list[tuple[str, etree._Element]]:
    return [(f"block{index}", block) for index, block in enumerate(_leaf_blocks(root))]


def _loose_segments(root: etree._Element) -> list[tuple[str, tuple]]:
    return [(f"loose{index}", run) for index, run in enumerate(_loose_runs(root))]


def _parse(document: str) -> etree._Element:
    return html.document_fromstring(document)


def read_html(document: str) -> DocumentLayout:
    """Every leaf block with text, in document order, anchored as `block{n}`."""
    segments = []
    root = _parse(document)
    for path, block in _segments(root):
        if _tag(block) in _SKIP:
            continue
        text = _tagged(block)
        if text.strip():
            segments.append(Segment(id=path, text=text, anchor=SegmentAnchor(path=path)))
    for path, run in _loose_segments(root):
        parent = run[0]
        preformatted = _tag(parent) == "pre" or any(_tag(node) == "pre" for node in parent.iterancestors())
        text = _tagged(_run_holder(*run), preformatted=preformatted)
        if text.strip():
            segments.append(Segment(id=path, text=text, anchor=SegmentAnchor(path=path)))
    return DocumentLayout(filetype="html", segments=segments)


def _pieces(text: str) -> list[tuple[int | None, str]]:
    pieces, cursor, open_group = [], 0, None
    for match in _TAG.finditer(text):
        if match.start() > cursor:
            pieces.append((open_group, text[cursor : match.start()]))
        open_group = None if match.group(1) else int(match.group(2))
        cursor = match.end()
    pieces.append((open_group, text[cursor:]))
    return [(group, piece) for group, piece in pieces if piece]


def _append_text(block: etree._Element, text: str) -> None:
    text = _NOT_XML.sub("", text)
    for index, line in enumerate(text.split("\n")):
        if index:
            block.append(etree.Element("br"))
        if not line:
            continue
        if len(block):
            block[-1].tail = (block[-1].tail or "") + line
        else:
            block.text = (block.text or "") + line


def _text_groups(block: etree._Element) -> list[int]:
    """Numbers of the children that hold text, i.e. the `<sN>` groups of the block's segment."""
    return [
        number
        for number, child in enumerate(block, start=1)
        if _tag(child) != "br" and not _is_inert(child) and _inline_text(child, shown=lambda t: t or "").strip()
    ]


def _rewrite(block: etree._Element, text: str) -> None:
    children = {number: child for number, child in enumerate(block, start=1)}
    if not _TAG.search(text) and len(groups := _text_groups(block)) == 1:
        text = f"<s{groups[0]}>{text}</s{groups[0]}>"  # a one-link button whose tags the translation dropped
    kept = [
        child
        for child in children.values()
        if _tag(child) != "br"
        and (
            _is_inert(child) or (not child.text_content().strip() and not _is_spacer(child) and not _line_breaks(child))
        )
    ]
    for child in list(block):
        block.remove(child)
    block.text = None
    for child in kept:  # images, comments and other text-less elements stay, ahead of the text
        child.tail = None
        block.append(child)
    for group, piece in _pieces(text):
        source = children.get(group) if group else None
        if source is None or _tag(source) == "br":
            _append_text(block, piece)
            continue
        element = deepcopy(source)
        for node in list(element):
            element.remove(node)
        element.text = element.tail = None
        _append_text(element, piece)
        block.append(element)


def _rewrite_run(parent: etree._Element, after: etree._Element | None, inline: list[etree._Element], text: str) -> None:
    holder = html.Element("div")
    if after is None:
        holder.text, parent.text = parent.text, None
    else:
        holder.text, after.tail = after.tail, None
    position = 0 if after is None else parent.index(after) + 1
    for child in inline:
        holder.append(child)
    _rewrite(holder, text)
    if after is None:
        parent.text = holder.text
    else:
        after.tail = holder.text
    for offset, child in enumerate(list(holder)):
        parent.insert(position + offset, child)


def write_html(document: str, replacements: dict[str, str]) -> str:
    """The HTML with each segment id's block text replaced."""
    root = _parse(document)
    loose = [(path, run) for path, run in _loose_segments(root) if path in replacements]
    for path, block in _segments(root):
        if path in replacements:
            _rewrite(block, replacements[path])
    for path, (parent, after, inline) in loose:
        _rewrite_run(parent, after, inline, replacements[path])
    return html.tostring(root, encoding="unicode")
