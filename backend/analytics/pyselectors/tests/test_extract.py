"""End-to-end pipeline checks for extract_selectors."""

import pytest
from pyselectors import extract_selectors

from cipher.schemas.graph.ontology import SelectorSubtype, SelectorType


def _by_type(text: str, **kw) -> dict[SelectorType, list]:
    out: dict[SelectorType, list] = {}
    for span in extract_selectors(text, **kw):
        out.setdefault(span.selector_type, []).append(span)
    return out


def test_empty_text():
    """Empty text."""
    assert extract_selectors("") == []


def test_email_offsets_and_lowercasing():
    """Email offsets and lowercasing."""
    text = "reach me at Jo.Smith@Acme.CO.UK tomorrow"
    (span,) = extract_selectors(text)
    assert span.selector_type is SelectorType.EMAIL
    assert span.normalized_value == "jo.smith@acme.co.uk"
    assert text[span.start_offset : span.end_offset] == "Jo.Smith@Acme.CO.UK"
    assert span.attributes["domain"] == "acme.co.uk"


def test_defanged_email():
    """Defanged email."""
    text = "write to john.doe at example dot com when ready"
    spans = extract_selectors(text)
    emails = [s for s in spans if s.selector_type is SelectorType.EMAIL]
    assert emails and emails[0].normalized_value == "john.doe@example.com"


def test_phone_region_hint_to_e164():
    """Phone region hint to e164."""
    spans = extract_selectors("call 020 7946 0958 tonight", language="en", region="GB")
    phones = [s for s in spans if s.selector_type is SelectorType.PHONE]
    assert phones and phones[0].normalized_value == "+442079460958"
    assert phones[0].attributes["region"] == "GB"


def test_phone_international_without_region():
    """Phone international without region."""
    spans = extract_selectors("+44 20 7946 0958")
    phones = [s for s in spans if s.selector_type is SelectorType.PHONE]
    assert phones and phones[0].normalized_value == "+442079460958"


def test_persian_digits_fold_in_phone():
    """Persian digits fold in phone."""
    # +98 912 345 6789 written with Persian (Extended Arabic-Indic) digits.
    text = "تلفن: +۹۸۹۱۲۳۴۵۶۷۸۹"
    spans = extract_selectors(text, language="fa")
    phones = [s for s in spans if s.selector_type is SelectorType.PHONE]
    assert phones and phones[0].normalized_value == "+989123456789"


def test_iban_checksum_gate():
    """Iban checksum gate."""
    assert SelectorType.IBAN in _by_type("IBAN GB82 WEST 1234 5698 7654 32 please")
    assert SelectorType.IBAN not in _by_type("GB00 WEST 1234 5698 7654 32")


def test_imei_luhn_gate():
    """Imei luhn gate."""
    assert SelectorType.IMEI in _by_type("device imei 490154203237518 registered")
    assert SelectorType.IMEI not in _by_type("device imei 490154203237510 registered")


def test_crypto_subtypes_and_attributes():
    """Crypto subtypes and attributes."""
    text = "btc bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4 eth 0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed"
    spans = extract_selectors(text, language="en")
    subs = {s.selector_subtype for s in spans if s.selector_type is SelectorType.CRYPTO_ADDRESS}
    assert subs == {SelectorSubtype.BTC_ADDRESS, SelectorSubtype.ETH_ADDRESS}
    eth = next(s for s in spans if s.selector_subtype is SelectorSubtype.ETH_ADDRESS)
    assert eth.attributes["network"] == "evm"


def test_bad_eth_checksum_dropped():
    """Bad eth checksum dropped."""
    spans = extract_selectors("addr 0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAeD", language="en")
    assert not [s for s in spans if s.selector_type is SelectorType.CRYPTO_ADDRESS]


def test_telegram_url_high_confidence():
    """Telegram url high confidence."""
    (span,) = extract_selectors("dm me https://t.me/durov")
    assert span.selector_type is SelectorType.SOCIAL_HANDLE
    assert span.selector_subtype is SelectorSubtype.TELEGRAM
    assert span.normalized_value == "durov"
    assert span.confidence >= 0.85


def test_private_ip_attributes():
    """Private ip attributes."""
    (span,) = extract_selectors("login from 10.1.2.3 at noon")
    assert span.selector_type is SelectorType.IP
    assert span.attributes["is_private"] == "true"
    assert span.attributes["version"] == "4"


def test_context_lifts_confidence():
    """Context lifts confidence."""
    plain = extract_selectors("number +7 (999) 111-22-33 here", language="ru")
    cued = extract_selectors("телефон +7 (999) 111-22-33 here", language="ru")
    p = next(s for s in plain if s.selector_type is SelectorType.PHONE)
    c = next(s for s in cued if s.selector_type is SelectorType.PHONE)
    assert c.confidence > p.confidence


def test_type_filter():
    """Type filter."""
    text = "mail a@b.com phone +14155552671"
    only_email = extract_selectors(text, types={SelectorType.EMAIL})
    assert {s.selector_type for s in only_email} == {SelectorType.EMAIL}


def test_regional_national_id_needs_language_hint():
    """Regional national id needs language hint."""
    ru = extract_selectors("ИНН 7830002293 в договоре", language="ru")
    nid = [s for s in ru if s.selector_type is SelectorType.NATIONAL_ID]
    assert nid and nid[0].selector_subtype is SelectorSubtype.RU_INN
    assert nid[0].attributes["country"] == "RU"


def test_cn_ric_with_birthdate():
    """Cn ric with birthdate."""
    spans = extract_selectors("身份证号 360426199101010071", language="zh")
    ric = next(s for s in spans if s.selector_type is SelectorType.NATIONAL_ID)
    assert ric.selector_subtype is SelectorSubtype.CN_RIC
    assert ric.attributes["birth_date"] == "1991-01-01"


def test_bank_card_and_imsi_global():
    """Bank card and imsi global."""
    types = {
        s.selector_type for s in extract_selectors("card 4111 1111 1111 1111 and IMSI 310150123456789", language="en")
    }
    assert SelectorType.BANK_CARD in types
    assert SelectorType.IMSI in types


def test_passport_mrz_td3():
    """Passport mrz td3."""
    text = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10"
    (span,) = extract_selectors(text)
    assert span.selector_type is SelectorType.PASSPORT
    assert span.normalized_value == "L898902C3"
    assert span.attributes["source"] == "mrz"
    broken = text.replace("L898902C36", "L898902C35")
    assert not [s for s in extract_selectors(broken) if s.selector_type is SelectorType.PASSPORT]


def test_driving_licence_needs_a_cue():
    """A licence number is only taken next to a licence cue word."""

    def numbers(text: str) -> list[str]:
        spans = extract_selectors(text, language="en")
        return [s.normalized_value for s in spans if s.selector_type is SelectorType.DRIVING_LICENCE]

    assert numbers("Driver License No: D123-4567-8901") == ["D12345678901"]
    assert numbers("Order D1234567 shipped") == []


def test_qq_requires_context():
    """Qq requires context."""
    without = extract_selectors("reference 123456789 in the report", language="zh")
    assert not [s for s in without if s.selector_subtype is SelectorSubtype.QQ]
    withcue = extract_selectors("加我扣扣 123456789 好友", language="zh")
    assert [s for s in withcue if s.selector_subtype is SelectorSubtype.QQ]


def test_regional_handle_urls_normalize_to_username():
    """Regional handle urls normalize to username."""
    spans = extract_selectors("سروش splus.ir/mychan and ok.ru/profile/593124", language="fa")
    by_sub = {s.selector_subtype: s.normalized_value for s in spans}
    assert by_sub[SelectorSubtype.SOROUSH] == "mychan"
    assert by_sub[SelectorSubtype.ODNOKLASSNIKI] == "593124"


def test_bare_15_digit_run_not_imei_without_context():
    """Bare 15 digit run not imei without context."""
    assert SelectorType.IMEI not in _by_type("ref 490154203237518 line item")
    assert SelectorType.IMEI in _by_type("device IMEI 490154203237518 registered")


def test_bare_16_digit_run_not_bank_card_without_context():
    """Bare 16 digit run not bank card without context."""
    assert SelectorType.BANK_CARD not in _by_type("code 4111111111111111 xyz")
    assert SelectorType.BANK_CARD in _by_type("pay by card 4111 1111 1111 1111")


def test_ip_gated_and_reserved_dropped():
    """Ip gated and reserved dropped."""
    assert SelectorType.IP not in _by_type("opencv-python Version <= 3.3.0.10 upgrade to")
    assert SelectorType.IP not in _by_type("four 8-bit numbers e.g. 192.168.1.1 written")
    assert SelectorType.IP not in _by_type("subnet mask 255.255.255.0 and 255.255.255.255 broadcast")
    (span,) = extract_selectors("login attempt from IP address 174.196.135.66 today")
    assert span.selector_type is SelectorType.IP


def test_social_url_action_paths_rejected():
    """Social url action paths yield no handle (the site itself is still a `domain`)."""
    assert SelectorType.SOCIAL_HANDLE not in _by_type("unsubscribe http://www.facebook.com/o.php?k=d60152&u=1")
    assert SelectorType.SOCIAL_HANDLE not in _by_type("get the app at https://twitter.com/download?s=13")
    assert SelectorType.SOCIAL_HANDLE not in _by_type("see https://www.instagram.com/p/CabcDEF/ for the post")
    (span,) = extract_selectors("real one https://www.facebook.com/michael.golt/posts/101")
    assert span.normalized_value == "michael.golt"


def test_bare_handle_keeps_hyphens_no_dot_runon():
    """Bare handle keeps hyphens no dot runon."""
    (span,) = extract_selectors("pay via Venmo (@sam-whitlock-1) please", language="en")
    assert span.normalized_value == "sam-whitlock-1"
    # a sentence boundary must not glue the next word on (a `.` ends the handle)
    handles = [s.normalized_value for s in extract_selectors("Twitter bot @NYT_first_said.You can see", language="en")]
    assert "nyt_first_said" in handles and not any("you" in h for h in handles)


def test_email_tld_does_not_run_into_next_word():
    """Email tld does not run into next word."""
    got = [s.normalized_value for s in extract_selectors("write tips@medium.com Like what you see")]
    assert got == ["tips@medium.com"]


def test_domains_reduce_to_registrable_domain():
    """URLs and bare domains become the site's registrable domain; emails and filenames don't."""
    spans = extract_selectors(
        "Visit Udemy.com or https://click.e.target.com/terms?x=1 and www.bbc.co.uk/news. "
        "Mail greg@dell.com about main.py and report.pdf."
    )
    assert [(s.selector_type, s.normalized_value) for s in spans] == [
        (SelectorType.DOMAIN, "udemy.com"),
        (SelectorType.DOMAIN, "target.com"),
        (SelectorType.DOMAIN, "bbc.co.uk"),
        (SelectorType.EMAIL, "greg@dell.com"),
    ]


def test_web_address_helpers():
    """Name spans that are (part of) a website are recognised."""
    from pyselectors.domains import is_web_address, web_host_containing

    assert is_web_address("Udemy.com") and is_web_address("Target.com/CircleCard")
    assert not is_web_address("Hotels.com Rewards") and not is_web_address("Towards")
    content = "read (towardsdatascience.com) or upenn.edu/usa -- Dell"
    assert web_host_containing(content, 6, 13) == "towardsdatascience.com"
    assert web_host_containing(content, 43, 46) is None  # path, not host
    assert web_host_containing(content, 50, 54) is None
    promo = "See Dell.com/giftcard/promoterms."
    assert web_host_containing(promo, 4, 32) == "dell.com"  # host running on into the path


def test_phone_without_country_kept_national():
    """A number with no country code is kept as written -- never given a guessed country."""
    text = "Tel: 215.895.2372 | Fax: 215.895.1285"
    for language in (None, "en"):
        phones = [s for s in extract_selectors(text, language=language) if s.selector_type is SelectorType.PHONE]
        assert [p.normalized_value for p in phones] == ["2158952372", "2158951285"]
        assert all("region" not in p.attributes and p.region_hint is None for p in phones)


def test_phone_long_distance_prefix_in_span():
    """A leading `1-` / `1 ` / `1.` is part of the number written (the span keeps it; still no country)."""
    for text in ("or call 1-555-010-0199. Thanks", "call 1 (555) 010-0199 now", "Tel: 1.555.010.0199"):
        (phone,) = [s for s in extract_selectors(text) if s.selector_type is SelectorType.PHONE]
        assert text[phone.start_offset : phone.end_offset].startswith("1")
        assert phone.normalized_value == "15550100199" and phone.region_hint is None
    assert not [s for s in extract_selectors("on 1-12-2024 we") if s.selector_type is SelectorType.PHONE]


def test_phone_never_spans_a_line_break():
    """Separators are same-line whitespace (incl. no-break / thin spaces): numbers on adjacent lines stay apart."""

    def phones(text: str) -> list[str]:
        found = extract_selectors(text)
        return [text[s.start_offset : s.end_offset] for s in found if s.selector_type is SelectorType.PHONE]

    assert phones("Tel: 201-555-1234\nFax: 201-555-1287") == ["201-555-1234", "201-555-1287"]
    assert phones("Suite 1\nTel: 201-555-1234") == ["201-555-1234"]  # the `1-` prefix stays on its line
    assert phones("Phone: +1 201 555 1234\n12 items") == ["+1 201 555 1234"]
    assert phones("Tel: 201\u00a0555\u00a01234") == ["201\u00a0555\u00a01234"]


def test_defanged_email_stays_on_one_line():
    """`name at host dot com` is read on one line only."""
    found = {s.selector_type for s in extract_selectors("write to wexley at example dot com")}
    assert SelectorType.EMAIL in found
    assert SelectorType.EMAIL not in {s.selector_type for s in extract_selectors("write to wexley\nat example dot com")}


def test_phone_on_form_blank():
    """Underscores of a filled-in form blank are not part of a word: `Phone: ____215-895-2372____`."""
    phones = [
        s for s in extract_selectors("Home Phone: _____215-895-2372_______") if s.selector_type is SelectorType.PHONE
    ]
    assert [p.raw_value for p in phones] == ["215-895-2372"]


def test_national_phone_needs_a_cue():
    """Country-less digits without a phone cue (a date, an order number) are not phones."""
    assert not [
        s for s in extract_selectors("shipped 2021-10-05, ref 215 895 2372") if s.selector_type is SelectorType.PHONE
    ]


def test_national_phone_drops_extension():
    """An extension is not part of the number."""
    from pyselectors.normalize import normalize_phone

    assert normalize_phone("(856)697-2400 ext 8200", region=None) == "8566972400"
    assert normalize_phone("212-903-8181 x12", region=None) == "2129038181"


def test_national_forms_of_an_international_phone():
    """How a number with a stated country may also be written without it."""
    from pyselectors.normalize import national_forms

    assert national_forms("+12158952372") == {"2158952372", "12158952372"}
    assert national_forms("+442079460958") == {"2079460958", "02079460958", "442079460958"}
    assert national_forms("2158952372") == set()


def test_phone_label_and_spaced_plus_keep_the_country():
    """`T + 1 646 …` states its country even with a label and a space after the plus."""
    from pyselectors.normalize import normalize_phone

    assert normalize_phone("T + 1 646 452 2372", region=None) == "+16464522372"
    assert normalize_phone("Tel: 215.895.2372", region=None) == "2158952372"


def test_email_containing_name_spans():
    from pyselectors.extract import email_containing

    text = 'Write to Greg.Wexley@state.md.us or "Desk"<gwexley04@gmail.com> today, Greg.'
    start = text.index("Greg.Wexley")
    assert email_containing(text, start, start + len("Greg.Wexley")) == "greg.wexley@state.md.us"
    start = text.index('Desk"')
    assert email_containing(text, start, text.index(">")) == "gwexley04@gmail.com"
    start = text.rindex("Greg")
    assert email_containing(text, start, start + 4) is None


def test_us_ssn():
    """US SSN: dashed needs no cue word; a bare 9-digit number needs one; unissuable numbers are rejected."""

    def ssns(text: str) -> list[str]:
        spans = extract_selectors(text, language="en")
        return [s.normalized_value for s in spans if s.selector_subtype is SelectorSubtype.US_SSN]

    assert ssns("Number on file 123-45-6789 thanks") == ["123456789"]
    assert ssns("SOCIAL SECURITY\n123456789\nTHIS NUMBER HAS BEEN ESTABLISHED FOR") == ["123456789"]
    assert ssns("order 123456789 shipped") == []
    assert ssns("SSN 666-12-3456 and 900-12-3456") == []


def test_outdated_international_phone_keeps_its_digits():
    """`+44 171 …` (London before 2000) is no longer valid: kept as written, country unknown."""
    from pyselectors.normalize import normalize_phone

    assert normalize_phone("+44 171 946 0123", region=None) == "441719460123"
    assert normalize_phone("+(202) 555-0143", region=None) == "2025550143"
    assert normalize_phone("+44 20 7946 0958", region=None) == "+442079460958"
    assert normalize_phone("+1 23", region=None) is None


def test_phone_label_kind():
    """The label right before a number says what it is for; a bare `Phone:` says nothing."""
    from pyselectors.phone_labels import is_phone_label, phone_label_kind

    from cipher.schemas.graph.ontology import PhoneKind

    assert phone_label_kind("| Home phone: | ") is PhoneKind.HOME
    assert phone_label_kind("Greg Wexley\nCell: ") is PhoneKind.MOBILE
    assert phone_label_kind("M: ") is PhoneKind.MOBILE
    assert phone_label_kind("Phone: +1 555 0100  Fax: ") is PhoneKind.FAX
    assert phone_label_kind("Office (direct) ") is PhoneKind.WORK
    assert phone_label_kind("Telephone Number: ") is None
    assert phone_label_kind("Home phone\n") is None  # the label is on another line
    assert is_phone_label("under the name Greg and phone number ")
    assert is_phone_label("Telephone Number: ")
    assert not is_phone_label("Order 12, total ")
    assert not is_phone_label("I am home now, ref ")
    assert phone_label_kind("I am home now, call ") is None


def _found(text: str) -> list[tuple[str, str]]:
    return [(span.selector_type.value, span.raw_value) for span in extract_selectors(text)]


@pytest.mark.parametrize(
    ("text", "phone"),
    [
        ("Houston, TX  77005  (713) 555-0142 (work)", "(713) 555-0142"),
        ("I can be reached at (801)555-0143 or by email", "(801)555-0143"),
        ("PH: 713-555-0144", "713-555-0144"),
        ("Pager 713-555-0145", "713-555-0145"),
    ],
)
def test_national_phones_with_a_cue_or_an_area_code_in_parentheses(text, phone):
    assert ("phone", phone) in _found(text)


def test_a_national_phone_without_a_cue_stays_unchecked_digits():
    assert _found("see 713-555-0146 below") == []


def test_a_title_case_common_tld_is_an_email():
    assert _found("Mail Wexley@Seaview.Com; zoe@hilltop.Net") == [
        ("email", "Wexley@Seaview.Com"),
        ("email", "zoe@hilltop.Net"),
    ]


def test_cue_only_values_inside_links_and_tags_are_markup():
    assert not [t for t, _ in _found("http://mail.example.com/open?subscriberID=310150123456789&x=1") if t == "imsi"]
    assert _found('<span class="4111111111111111"> card</span>') == []


def test_a_notes_routing_after_an_address_is_not_a_handle():
    assert _found("<gwexley04@example.com>@HILLTOP Sent") == [("email", "gwexley04@example.com")]


@pytest.mark.parametrize(
    ("text", "platform", "value"),
    [
        ("Skype: greg.wexley", "skype", "greg.wexley"),
        ("call me on skype:gwexley04?call", "skype", "gwexley04"),
        ("AIM: gwexley04", "aim", "gwexley04"),
        ("ICQ# 123456789", "icq", "123456789"),
        ("discord: zoe_h#1234", "discord", "zoe_h#1234"),
        ("see linkedin.com/in/greg-wexley-0a1", "linkedin", "greg-wexley-0a1"),
        ("https://www.youtube.com/@hilltopboys", "youtube", "hilltopboys"),
        ("Twitter: @gwexley", "twitter", "gwexley"),
        ("follow me IG @zoe_hilltop", "instagram", "zoe_hilltop"),
    ],
)
def test_handles_carry_their_platform(text, platform, value):
    spans = [s for s in extract_selectors(text) if s.selector_type is SelectorType.SOCIAL_HANDLE]
    assert [(s.selector_subtype.value if s.selector_subtype else None, s.normalized_value) for s in spans] == [
        (platform, value)
    ]


@pytest.mark.parametrize("text", ["Skype tomorrow at noon", "Bcc Aim for the stars", "the discord between them"])
def test_a_platform_word_in_a_sentence_is_no_handle(text):
    assert extract_selectors(text) == []


@pytest.mark.parametrize(
    ("text", "span", "value"),
    [
        ("or by phone on 0033 1 23 45 67 89 (cost of a call)", "0033 1 23 45 67 89", "+33123456789"),
        ("or by phone at + 33 (0)1 23 45 67 89.", "+ 33 (0)1 23 45 67 89", "+33123456789"),
        ("you may contact us at 1-(201)-(555)-0142.", "1-(201)-(555)-0142", "+12015550142"),
        ("please call 1-800-555-TOYS (8697) today", "1-800-555-TOYS", "+18005558697"),
        ("please call us at 1-844-555-FUBO(3826).", "1-844-555-FUBO", "+18445553826"),
        ("Customer Service at 1-800-555-\n0142 and have", "1-800-555-\n0142", "+18005550142"),
    ],
)
def test_a_written_country_code_is_never_lost(text, span, value):
    """`00` / `+ 33 (0)` prefixes, a bracketed `1-(…)-(…)`, vanity letters and a hyphen line wrap keep the whole number."""
    (phone,) = [s for s in extract_selectors(text) if s.selector_type is SelectorType.PHONE]
    assert (text[phone.start_offset : phone.end_offset], phone.normalized_value) == (span, value)
