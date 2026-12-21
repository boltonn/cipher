from PIL import Image, ImageDraw

from cipher.datastores.postgres.repositories.emblem import hamming
from cipher.orchestration.emblems import has_colours, name_windows, perceptual_hash


def _logo(size: int, *, colour: tuple[int, int, int] = (20, 60, 200)) -> Image.Image:
    image = Image.new("RGB", (size * 2, size), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((size // 8, size // 8, size - size // 8, size - size // 8), fill=colour)
    draw.rectangle((size + size // 4, size // 3, 2 * size - size // 8, 2 * size // 3), fill=(200, 30, 30))
    return image


def test_perceptual_hash_survives_resizing_but_not_a_different_mark():
    original, resized = perceptual_hash(_logo(120)), perceptual_hash(_logo(48))
    other = perceptual_hash(_logo(120).transpose(Image.Transpose.FLIP_LEFT_RIGHT))
    assert len(original) == 16
    assert hamming(original, resized) <= 4
    assert hamming(original, other) > 16


def test_two_colour_strips_are_not_emblems():
    strip = Image.new("RGB", (200, 40), "white")
    ImageDraw.Draw(strip).rectangle((0, 0, 100, 40), fill="black")
    assert not has_colours(strip)
    assert has_colours(_logo(64))


def test_name_windows_cover_wordmarks_split_across_lines():
    windows = name_windows("WEXLEY\nHoldings Ltd.\n est. 1902")
    assert "wexley holdings ltd" in windows
    assert "wexley holdings" in windows
    assert "est" not in windows  # shorter than a name worth matching
    assert name_windows("") == set()


def test_symbol_and_wordmark_of_one_organization_merge_but_neighbours_do_not():
    from pyprompt.schemas import LlmEmblem

    from cipher.orchestration.emblems import merge_marks

    symbol = LlmEmblem(box_2d=[100, 100, 300, 200], kind="logo", text="W", organization="Wexley Holdings")
    wordmark = LlmEmblem(box_2d=[110, 210, 290, 600], kind="logo", text="WEXLEY", organization="Wexley Holdings")
    neighbour = LlmEmblem(box_2d=[100, 620, 300, 900], kind="logo", text="", organization="Tallowmere Rovers")
    merged = merge_marks([symbol, wordmark, neighbour])
    assert [mark.box_2d for mark in merged] == [[100, 100, 300, 600], [100, 620, 300, 900]]
    assert merged[0].text == "W WEXLEY"


def test_a_mark_covering_most_of_the_image_is_the_whole_image():
    from pyprompt.schemas import LlmEmblem

    from cipher.orchestration.emblems import crop, mark_box
    from cipher.schemas.identity.emblem import WHOLE_IMAGE

    assert mark_box(LlmEmblem(box_2d=[20, 10, 990, 980], kind="logo", text="", organization="")) == WHOLE_IMAGE
    box = mark_box(LlmEmblem(box_2d=[0, 500, 250, 1000], kind="logo", text="", organization=""))
    assert box == {"x": 0.5, "y": 0.0, "width": 0.5, "height": 0.25}
    assert crop(Image.new("RGB", (400, 200)), box).size == (200, 50)


def test_name_score_reads_the_owner_the_emblem_names():
    from cipher.orchestration.emblems import name_score

    def score(key: str, read: str, suggested: str = "") -> float:
        return name_score(key, wordmark=read.split(" "), suggested=suggested)

    assert score("tallowmere university", "tallowmere") == 0.8
    assert score("tallowmere mens soccer", "tallowmere soccer") == 0.75
    assert score("tallowmere athletics", "tallowmere") == 0.0
    assert score("soccer", "tallowmere soccer") == 0.0
    assert score("tallowmere rovers", "tallowmere rovers fc") > 0.8
    assert score("wexley holdings", "anything", suggested="wexley holdings") == 0.9
