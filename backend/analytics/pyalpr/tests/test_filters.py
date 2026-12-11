from pyalpr.filters import Box, close_up, plate_on_vehicle, plate_shape, text_confidence

CAR = Box(100, 100, 500, 400)


def test_plate_on_bumper_passes():
    assert plate_on_vehicle(Box(260, 330, 340, 350), CAR, lower_fraction=0.35)


def test_plate_on_roof_or_outside_fails():
    assert not plate_on_vehicle(Box(260, 110, 340, 130), CAR, lower_fraction=0.35)
    assert not plate_on_vehicle(Box(600, 330, 680, 350), CAR, lower_fraction=0.35)


def test_plate_shape_bounds():
    kwargs = {"min_width": 16, "min_aspect": 1.3, "max_aspect": 6.5}
    assert plate_shape(Box(0, 0, 80, 20), **kwargs)
    assert not plate_shape(Box(0, 0, 10, 4), **kwargs)  # too small to read
    assert not plate_shape(Box(0, 0, 40, 40), **kwargs)  # square: a sign or a logo
    assert not plate_shape(Box(0, 0, 400, 20), **kwargs)  # a banner of text


def test_text_confidence():
    assert text_confidence([0.9, 0.7]) == 0.8
    assert text_confidence([]) == 0.0


def test_close_up_needs_a_large_plate():
    assert close_up(Box(0, 300, 580, 560), image_width=720, fraction=0.2)
    assert not close_up(Box(0, 0, 80, 20), image_width=1920, fraction=0.2)
