import pytest
from pyprompt.prompts.registry import ENTITIES, EVENTS, REGISTRY, TRAVEL_EVENTS, get_pack
from pyprompt.templating import parse_prompt

_RAW = """---
name: sample
version: 3
description: a sample pack
---
<<SYSTEM>>
You are {{ role }}.
<<USER>>
Text:
{{ text }}
"""


def test_parse_frontmatter_and_sections():
    t = parse_prompt(_RAW)
    assert (t.name, t.version, t.description) == ("sample", "3", "a sample pack")
    system, user = t.render(role="an extractor", text="hello")
    assert system == "You are an extractor."
    assert user == "Text:\nhello"


def test_body_only_is_user_section():
    t = parse_prompt("just a {{ text }} body")
    assert t.system_template == ""
    _, user = t.render(text="X")
    assert user == "just a X body"


@pytest.mark.parametrize("task", [ENTITIES, EVENTS])
def test_registered_packs_load_and_render(task):
    template = get_pack(task).load()
    system, user = template.render(
        text="Alice flies to Berlin on 2026-05-01.",
        labels=["person", "location"],
        relation_labels=["located in"],
        reference_date="2026-04-01",
    )
    assert system and user
    assert "Alice flies to Berlin" in user


def test_registry_covers_expected_tasks():
    from pyprompt.prompts.registry import (
        COLUMNS,
        EMBLEM,
        EXTRACT,
        IDENTITY_DOCUMENT,
        SIGNATURE,
        SUMMARIZE,
        TRANSLATE,
    )

    assert set(REGISTRY) == {
        COLUMNS,
        EMBLEM,
        ENTITIES,
        EVENTS,
        EXTRACT,
        IDENTITY_DOCUMENT,
        SIGNATURE,
        SUMMARIZE,
        TRANSLATE,
        TRAVEL_EVENTS,
    }


def test_travel_pack_renders_without_memberships():
    system, user = (
        get_pack(TRAVEL_EVENTS)
        .load()
        .render(text="Greg flies to Denver on May 3.", reference_date="2001-04-20", author="Greg Wexley")
    )
    assert "travel or lodging" in system and "membership" not in system.lower()
    assert "Greg flies to Denver" in user and "2001-04-20" in user


def test_cut_off_not_a_document_is_kept():
    """Whitespace padding after `is_identity_document: false` still answers the question."""
    import pytest
    from pyprompt.errors import StructuredOutputError
    from pyprompt.runner import _complete_prefix
    from pyprompt.schemas import LlmIdentityDocument

    with pytest.raises(StructuredOutputError) as caught:
        _complete_prefix(LlmIdentityDocument, '{\n  "is_identity_document": false\n' + "  \n" * 50)
    assert caught.value.partial == {"is_identity_document": False}
    assert LlmIdentityDocument.not_a_document().is_identity_document is False


def test_emblem_pack_renders_and_accepts_no_emblems():
    """The emblem pack needs no variables; an image without emblems is an empty list."""
    from pyprompt.prompts.registry import EMBLEM
    from pyprompt.schemas import LlmEmblems

    system, user = get_pack(EMBLEM).load().render()
    assert "box_2d" in system and user
    assert LlmEmblems.model_validate_json('{"emblems": []}').emblems == []
