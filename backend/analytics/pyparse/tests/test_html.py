from pyparse.parsers.text.html import html_to_text


def test_blocks_inside_table_cells_stay_separated():
    """Layout-table emails: a cell's blocks must not glue into `Greg WexleyConfirmation`."""
    html = (
        "<div><table><tr><td><h1>Here is your invoice</h1><p>Hey Greg Wexley,</p><p>Thank you.</p>"
        "<div>Name: Greg Wexley</div><div>Confirmation #: 9947</div>Saffron<br>1847 K Street</td></tr></table></div>"
    )
    assert html_to_text(html) == (
        "Here is your invoice\n\nHey Greg Wexley,\n\nThank you.\n\nName: Greg Wexley\nConfirmation #: 9947\nSaffron\n1847 K Street"
    )


def test_blocks_outside_tables_break_lines():
    """Block boundaries outside tables become newlines."""
    assert html_to_text("<div>Greg Wexley</div><div>2311 Foo</div>") == "Greg Wexley\n2311 Foo"


def test_inline_content_running_into_a_block_breaks():
    """A block opening straight after inline text or an inline element starts a new line."""
    assert html_to_text("<div>Linear Algebra<div>Imperial College</div></div>") == "Linear Algebra\nImperial College"
    assert html_to_text("<div><b>Algorithms</b><div>Stanford</div></div>") == "Algorithms\nStanford"
    assert html_to_text("<div><p>one</p><p>two</p></div>") == "one\n\ntwo"


def test_nested_layout_tables_emit_text_once():
    """Layout tables are unwrapped; only a leaf table with 2+ columns renders as a pipe table."""
    html = (
        "<div><table><tr><td><table><tr><td>Party of 2 for Greg Wexley</td></tr></table>"
        "<table><tr><th>Item</th><th>Price</th></tr><tr><td>Poke</td><td>$12</td></tr></table></td></tr></table></div>"
    )
    text = html_to_text(html)
    assert text.count("Party of 2 for Greg Wexley") == 1
    assert text == "Party of 2 for Greg Wexley\n\n| Item | Price |\n|---|---|\n| Poke | $12 |"


def test_descriptive_alt_text_is_kept():
    """Image-only emails keep their message; icon alts are dropped."""
    html = '<div><img alt="Facebook"><img alt="Half off all poke bowls this Friday"></div>'
    assert html_to_text(html) == "Half off all poke bowls this Friday"


def test_adjacent_links_get_a_space():
    """Links flush against another element are separated; a link inside a word is not."""
    assert (
        html_to_text("<p><a>Ada Lovelace</a><span>in</span><a>Towards Data</a></p>") == "Ada Lovelace in Towards Data"
    )
    assert html_to_text("<p>re<a>link</a>ed</p>") == "relinked"


def test_invisible_padding_is_stripped():
    """Preheader padding goes; a zero-width non-joiner inside a Persian word stays."""
    assert html_to_text("<p>Sale ends\u200c\u00a0\u200c\u00a0\u034f \u00ad\u2007tonight</p>") == "Sale ends tonight"
    assert html_to_text("<p>می\u200cخواهم</p>") == "می\u200cخواهم"


def test_control_bytes_are_dropped():
    """Corrupt trailing binary after a body must not make lxml refuse the text rewrite."""
    assert html_to_text("<div><p>Hello</p></div>\x05\x12\x0f<p>tail</p>") == "Hello\n\ntail"


def test_siblings_separated_by_css_margin_get_a_space():
    """Medium digests set author and publication in flush spans spaced only by `margin-left`."""
    html = (
        '<div><span><a href="#">Rohan Mehta</a></span><span style="margin-left: 4px;">in</span>'
        '<span style="margin-left: 4px;"><a href="#">The Pythonworld</a></span> <b>Hel</b><b>lo</b></div>'
    )
    assert html_to_text(html) == "Rohan Mehta in The Pythonworld Hello"


def test_source_line_breaks_are_spaces_and_zero_margin_paragraphs_are_lines():
    """Outlook signature: one `<p style="margin:0">` per line, spans wrapped mid-line in the source."""
    html = (
        '<div><p style="margin-top:0px;margin-bottom:0px">\n<span>1620 9th&nbsp;Street NW</span></p>\n'
        '<p style="margin-top:0px;margin-bottom:0px">\n<span>m\n</span><span>571 555 0147\n</span>'
        "<span>| o 202 555 0182</span></p>\n<p>Thanks</p><pre>a\n  b</pre></div>"
    )
    assert html_to_text(html) == "1620 9th Street NW\nm 571 555 0147 | o 202 555 0182\nThanks\n\na\nb"
