from pyselectors import protected_spans


def _texts(text: str) -> list[str]:
    return [text[start:end] for start, end in protected_spans(text)]


def test_urls_emails_hashes_and_codes_are_protected():
    text = (
        "Лог: https://git.altlinux.org/tasks/342291/build/100/x86_64/log. "
        "Коммит 6a39ae78f, пакет python3-module-x86_64, пишите на devel@lists.altlinux.org."
    )
    assert _texts(text) == [
        "https://git.altlinux.org/tasks/342291/build/100/x86_64/log",
        "6a39ae78f",
        "python3-module-x86_64",
        "devel@lists.altlinux.org",
    ]


def test_plain_words_and_numbers_are_not_protected():
    assert _texts("Встреча 10 марта 2014 года в 15:00, комната 204.") == []
