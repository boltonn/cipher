from pyparse.layout import read_html, write_html

EMAIL = (
    '<html><body><table><tr><td style="color:red">Привет, <a href="https://x.test/a">ссылка</a> тут'
    '<br>вторая строка</td></tr></table><p><img src="cid:1"> Подпись</p></body></html>'
)


def test_blocks_round_trip_keeping_links_images_and_breaks():
    layout = read_html(EMAIL)
    assert [(s.id, s.text) for s in layout.segments] == [
        ("block0", "Привет, <s1>ссылка</s1> тут\nвторая строка"),
        ("block1", " Подпись"),
    ]
    out = write_html(EMAIL, {"block0": "Hello, here is <s1>the link</s1>\nsecond line", "block1": "Signature"})
    assert '<td style="color:red">Hello, here is <a href="https://x.test/a">the link</a><br>second line</td>' in out
    assert '<p><img src="cid:1">Signature</p>' in out


LOOSE = (
    "<html><body><div>Здравствуйте, <b>коллеги</b><p>Абзац</p>Спасибо<br>Иван"
    "<script>var x = 1;</script></div></body></html>"
)


def test_loose_text_beside_a_block_is_its_own_segment():
    layout = read_html(LOOSE)
    assert {s.id: s.text for s in layout.segments} == {
        "block0": "Абзац",
        "loose4": "Здравствуйте, <s1>коллеги</s1>",
        "loose5": "Спасибо\nИван",
    }
    out = write_html(LOOSE, {"block0": "Paragraph", "loose4": "Hello, <s1>colleagues</s1>", "loose5": "Thanks\nIvan"})
    assert "<div>Hello, <b>colleagues</b><p>Paragraph</p>Thanks<br>Ivan<script>var x = 1;</script></div>" in out


OUTLOOK = (
    "<html><body><p>\n<!--[if mso]>x<![endif]-->Отправлено:\n<span>пятница</span><span><b>&nbsp;</b></span>утро"
    "<span><br></span>Кому: <i>Ивану</i></p><pre>a\n  b</pre></body></html>"
)


def test_source_whitespace_comments_spacers_and_wrapped_breaks():
    layout = read_html(OUTLOOK)
    assert [s.text for s in layout.segments] == [
        " Отправлено: <s2>пятница</s2>\xa0утро\nКому: <s5>Ивану</s5>",
        "a\n  b",
    ]
    out = write_html(OUTLOOK, {"block0": "Sent: <s2>Friday</s2>\xa0morning\nTo: <s5>Ivan</s5>"})
    assert "<p><!--[if mso]>x<![endif]-->Sent: <span>Friday</span>\xa0morning<br>To: <i>Ivan</i></p>" in out


def test_one_group_survives_a_translation_that_dropped_its_tags():
    button = '<html><body><td><a href="https://x.test" style="color:#fff">Accéder à votre réservation ►</a></td></body></html>'
    assert read_html(button).segments[0].text == "<s1>Accéder à votre réservation ►</s1>"
    out = write_html(button, {"block0": "Access your reservation ►"})
    assert '<td><a href="https://x.test" style="color:#fff">Access your reservation ►</a></td>' in out
