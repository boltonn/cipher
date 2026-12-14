from face.utils.detection import unrotate, unrotate_point
from PIL import Image


def test_points_found_on_a_turned_image_land_back_where_they_were():
    """Mark a pixel, turn the image, find the mark, map it back: it must be the original pixel."""
    width, height, mark = 40, 30, (7, 4)
    for angle in (0, 90, 180, 270):
        image = Image.new("L", (width, height))
        image.putpixel(mark, 255)
        turned = image.rotate(angle, expand=True)
        tx, ty = next((x, y) for y in range(turned.height) for x in range(turned.width) if turned.getpixel((x, y)))
        x, y = unrotate_point((tx + 0.5) / turned.width, (ty + 0.5) / turned.height, angle=angle)
        assert (int(x * width), int(y * height)) == mark, angle


def test_unrotated_box_keeps_min_before_max_and_moves_landmarks():
    face = {
        "bbox": {"xmin": 0.1, "ymin": 0.2, "xmax": 0.3, "ymax": 0.6},
        "landmarks": {"lefteye_x": 0.15, "lefteye_y": 0.3},
        "confidence": 0.9,
        "embedding": None,
    }
    back = unrotate(face, angle=90)
    assert back["bbox"] == {"xmin": 0.4, "ymin": 0.1, "xmax": 0.8, "ymax": 0.3}
    assert back["landmarks"] == {"lefteye_x": 0.7, "lefteye_y": 0.15}
    assert unrotate(face, angle=0) is face
