import io
from types import SimpleNamespace

from docx import Document
from PIL import Image
from pydantic_ai import Agent
from pydantic_ai.capabilities import ProcessHistory
from pydantic_ai.messages import BinaryContent, ModelMessage, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from cipher.api.agent.attachments import (
    ATTACHMENT_CHARS,
    MAX_UP_FRONT_CHARS,
    attachment_content,
    attachment_reading,
    read_attachments,
    text_from,
    typed_attachment,
    up_front_chars,
)

EMAIL = (
    b"From: Greg Wexley <gwexley04@example.com>\r\nTo: Ana Pell <ana@example.com>\r\n"
    b"Subject: Harbour lease\r\nDate: Tue, 3 Mar 2023 10:00:00 +0000\r\nContent-Type: text/plain\r\n\r\n"
    b"The lease renews on 1 April.\r\n"
)


def _docx(text: str) -> bytes:
    document = Document()
    document.add_paragraph(text)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(out, format="PNG")
    return out.getvalue()


async def _sent_to_model(*files: BinaryContent, max_images: int | None) -> tuple[list, SimpleNamespace]:
    """What a model that sees images receives for a prompt carrying `files`, and the deps after the run."""
    received: list = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        received.extend(p.content for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        return ModelResponse(parts=[TextPart(content="ok")])

    deps = SimpleNamespace(attachments=[], max_images=max_images)
    agent = Agent(FunctionModel(model), deps_type=SimpleNamespace, capabilities=[ProcessHistory(read_attachments)])
    await agent.run(["What do these say?", *files], deps=deps)
    return received[0], deps


async def test_documents_and_emails_reach_the_model_as_text():
    content, deps = await _sent_to_model(
        BinaryContent(data=EMAIL, media_type="message/rfc822", identifier="lease.eml"),
        BinaryContent(
            data=_docx("Berth 4 is reserved for the Wexley boat."),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            identifier="berths.docx",
        ),
        max_images=None,
    )
    text = "\n".join(item for item in content if isinstance(item, str))

    assert not any(isinstance(item, BinaryContent) for item in content)
    assert 'filetype_group="email"' in text and 'number="1"' in text and "Subject: Harbour lease" in text
    assert "From: Greg Wexley <gwexley04@example.com>" in text and "renews on 1 April" in text
    assert 'number="2"' in text and 'name="berths.docx"' in text and "Berth 4 is reserved" in text
    assert [a.number for a in deps.attachments] == [1, 2]


async def test_only_the_latest_images_are_shown_and_all_stay_searchable():
    first, second = (BinaryContent(data=_png(), media_type="image/png", identifier=n) for n in ("a.png", "b.png"))
    content, deps = await _sent_to_model(first, second, max_images=1)
    shown = [item for item in content if isinstance(item, BinaryContent)]
    text = "\n".join(item for item in content if isinstance(item, str))

    assert [item.identifier for item in shown] == ["b.png"]
    assert "0 of 1 picture(s) shown" in text and "search_faces(attachment=1)" in text
    assert all(a.is_image for a in deps.attachments) and len(deps.attachments) == 2


async def test_long_text_shows_its_first_part_and_says_how_to_read_on():
    long = BinaryContent(data=("word " * 20 + "\n").encode() * 300, media_type="text/plain", identifier="long.txt")
    content, _ = await _sent_to_model(long, max_images=None)
    text = "\n".join(item for item in content if isinstance(item, str))

    assert len(text) < ATTACHMENT_CHARS + 500
    assert "read_attachment(number=1, start_offset=" in text


async def test_tables_read_as_markdown_and_each_part_repeats_the_header():
    data = ("name,phone\n" + "".join(f"Wexley {i},555-01{i % 100:02d}\n" for i in range(1000))).encode()
    attachment = typed_attachment(number=1, name="people.csv", media_type="text/csv", data=data)
    text = (await attachment_content(attachment)).text

    assert attachment.filetype_group == "table"
    assert text.startswith("| name | phone |\n| --- | --- |\n| Wexley 0 | 555-0100 |")
    start, part = text_from(text, 20_000)
    assert part.startswith("| name | phone |\n| --- | --- |\n| Wexley ") and text[start - 1] == "\n"


async def test_archives_are_typed_and_flagged_for_a_dataset():
    attachment = typed_attachment(number=1, name="bundle.zip", media_type="", data=b"PK\x03\x04" + b"\0" * 40)
    reading = await attachment_reading(attachment)

    assert (reading.filetype, reading.filetype_group) == ("zip", "archive")
    assert reading.is_dataset_sized and not reading.is_readable


def test_how_much_goes_up_front_follows_the_models_window():
    assert up_front_chars(None, documents=1) == ATTACHMENT_CHARS
    assert up_front_chars(24_576, documents=1) < 12_000  # local Gemma: the opening, then read on
    assert up_front_chars(1_000_000, documents=1) == MAX_UP_FRONT_CHARS  # Claude, Gemini: whole documents
    assert up_front_chars(128_000, documents=2) == up_front_chars(128_000, documents=1) // 2
