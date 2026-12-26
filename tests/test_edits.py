import itertools

import pytest

from core.edits import Edits, original_size


def server_point(items, x, y):
    """What Immich does to a point (fractions): list order, turn clockwise, mirror."""
    for i in items:
        if i["action"] == "rotate":
            for _ in range(i["parameters"]["angle"] // 90):
                x, y = 1 - y, x
        elif i["action"] == "mirror":
            x, y = (1 - x, y) if i["parameters"]["axis"] == "horizontal" else (x, 1 - y)
    return x, y


OPS = {"r": lambda e: e.turned(90), "l": lambda e: e.turned(270), "h": lambda e: e.flipped("horizontal"),
       "v": lambda e: e.flipped("vertical")}
STEP = {"r": lambda x, y: (1 - y, x), "l": lambda x, y: (y, 1 - x), "h": lambda x, y: (1 - x, y),
        "v": lambda x, y: (x, 1 - y)}


@pytest.mark.parametrize("ops", ["".join(o) for n in range(4) for o in itertools.product("rlhv", repeat=n)])
def test_buttons_match_what_the_server_draws(ops):
    e, p = Edits(), (0.2, 0.7)
    for o in ops:
        e, p = OPS[o](e), STEP[o](*p)
    assert server_point(e.to_api(400, 300), 0.2, 0.7) == pytest.approx(p)


@pytest.mark.parametrize("ops", ["", "r", "rh", "vl", "rrh"])
def test_crop_survives_turning_and_round_trip(ops):
    e = Edits((0.1, 0.2, 0.5, 0.9))
    for o in ops:
        e = OPS[o](e)
    assert e.with_shown_crop(e.shown_crop()).crop == pytest.approx(e.crop)
    items = e.to_api(1000, 800)
    assert items[0] == {"action": "crop", "parameters": {"x": 100, "y": 160, "width": 400, "height": 560}}
    back = Edits.from_api(items, 1000, 800)
    assert (back.angle, back.mirrored) == (e.angle, e.mirrored) and back.crop == pytest.approx(e.crop)


def test_no_edits_is_empty_and_vertical_from_server():
    assert Edits().to_api(10, 10) == []
    e = Edits.from_api([{"action": "mirror", "parameters": {"axis": "vertical"}}], 10, 10)
    assert server_point(e.to_api(10, 10), 0.2, 0.7) == pytest.approx((0.2, 0.3))


def test_original_size_follows_exif_orientation():
    assert original_size({"exifInfo": {"exifImageWidth": 40, "exifImageHeight": 30, "orientation": "6"}}) == (30, 40)
    assert original_size({"exifInfo": {"exifImageWidth": 40, "exifImageHeight": 30, "orientation": "1"}}) == (40, 30)
