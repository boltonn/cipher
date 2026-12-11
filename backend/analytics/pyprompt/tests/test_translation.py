from pyprompt.prompts.registry import TRANSLATE, get_pack
from pyprompt.translation import check, protect

from cipher.schemas.content.translation import TranslationIssue


def test_protect_and_restore_round_trip():
    text = "Лог сборки: https://git.altlinux.org/tasks/342291/log, пишите на devel@lists.altlinux.org."
    url = (text.index("https"), text.index(", пишите"))
    email = (text.index("devel@"), len(text) - 1)
    source = protect(text, [email, url])
    assert source.text == "Лог сборки: <x1/>, пишите на <x2/>."
    assert source.restore("Build log: <x1/>, write to <x2/>.") == (
        "Build log: https://git.altlinux.org/tasks/342291/log, write to devel@lists.altlinux.org."
    )


def test_check_catches_lost_placeholder_tags_and_rows():
    text = "| <s1>Параметр</s1> | Значение |\n|---|---|\n| Код | ABC-1 |"
    source = protect(text, [(text.index("ABC"), text.index("ABC") + 5)])
    assert check(source, "| <s1>Parameter</s1> | Value |\n|---|---|\n| Code | <x1/> |") == []
    issues = check(source, "Parameter: Value. Code: ABC-1")
    assert TranslationIssue.IDENTIFIER_CHANGED in issues
    assert TranslationIssue.FORMATTING_LOST in issues


def test_check_length_band():
    source = protect("Первое предложение довольно длинное. " * 5, [])
    assert TranslationIssue.TOO_SHORT in check(source, "First sentence.")


def test_translate_pack_renders_without_source_language():
    system, user = get_pack(TRANSLATE).load().render(text="Привет", source_language=None, target_language="English")
    assert "into English" in system and " from " not in system.split("\n")[0]
    assert user == "Привет"
