from face.utils.align import landmarks_turn, upright_turn
from PIL import Image


def test_a_face_turned_any_quarter_is_turned_back_upright():
    """Turn a picture with two eye marks; the turn read from the marks restores the original."""
    upright = Image.new("L", (40, 30))
    for x, y, shade in ((10, 12, 120), (28, 12, 255)):
        upright.putpixel((x, y), shade)
    for angle in (0, 90, 180, 270):
        turned = upright.rotate(angle, expand=True)
        marks = {turned.getpixel((x, y)): (x, y) for y in range(turned.height) for x in range(turned.width)}
        assert turned.rotate(upright_turn(marks[120], marks[255]), expand=True).tobytes() == upright.tobytes(), angle
        stored = [
            {"label": "left_eye", "x": marks[120][0] / turned.width, "y": marks[120][1] / turned.height},
            {"label": "right_eye", "x": marks[255][0] / turned.width, "y": marks[255][1] / turned.height},
        ]
        assert landmarks_turn(stored, width=turned.width, height=turned.height) == upright_turn(marks[120], marks[255])


def test_no_turn_without_both_eyes():
    assert landmarks_turn([{"label": "nose_tip", "x": 0.5, "y": 0.5}], width=10, height=10) == 0
