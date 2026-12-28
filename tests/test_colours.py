"""The colours of a picture."""

import random
import time

import pytest

from core import colours
from core.colours import BITS, asked, found, in_words, name_of


@pytest.mark.parametrize("rgb, name", [
    ((220, 30, 30), "red"), ((255, 140, 0), "orange"), ((250, 220, 40), "yellow"), ((40, 160, 60), "green"), ((120, 150, 60), "green"),
    ((30, 90, 210), "blue"), ((120, 190, 240), "blue"), ((120, 40, 190), "purple"), ((250, 100, 180), "pink"), ((250, 180, 185), "pink"),
    ((110, 70, 35), "brown"), ((205, 170, 135), "brown"), ((10, 10, 12), "black"), ((245, 245, 242), "white"), ((128, 128, 130), "grey"),
    ((0, 200, 200), "blue"), ((90, 10, 10), "red")])
def test_names(rgb, name):
    assert name_of(*rgb) == name


def picture(*parts):
    return b"".join(bytes(rgb) * n for rgb, n in parts)


def test_only_colours_there_is_enough_of():
    sea = picture(((40, 110, 200), 700), ((210, 180, 140), 290), ((220, 20, 20), 10))
    assert in_words(found(sea)) == ["blå", "brun"]
    night = picture(((8, 8, 10), 850), ((250, 150, 30), 150))
    assert in_words(found(night)) == ["oransje", "svart"]


def test_black_and_white():
    random.seed(1)
    old = b"".join(bytes([v, v, v]) for v in (random.randrange(256) for _ in range(1000)))
    assert found(old) == BITS["mono"]
    snow = picture(((240, 244, 252), 800), ((90, 110, 150), 200))          # a colour photo with little colour
    assert not found(snow) & BITS["mono"] and found(snow) & BITS["white"]
    assert found(b"") == 0


def test_what_people_write():
    assert asked("blå") == asked("farge:Blå") == asked("farge: blå") == BITS["blue"]
    assert asked("grøn") == BITS["green"] and asked("svart") == BITS["black"] and asked("svart-hvitt") == BITS["mono"]
    assert not asked("gr") and not asked("hytta") and not asked("b") and not asked("farge:")


def test_it_is_quick():
    points = bytes(random.randrange(256) for _ in range(32 * 24 * 3))
    began = time.process_time()                 # what it takes, however busy the PC is with other things
    for _ in range(50):
        found(points)
    assert (time.process_time() - began) / 50 < .01


def test_colours_are_understood_in_english_too():
    assert asked("colour:blue") == asked("color: Blue") == asked("blue") == BITS["blue"]
    assert asked("svart-hvitt") == asked("svart hvitt") == BITS["mono"]
    assert colours.word("colour:blue") == colours.word("farge:blå") == BITS["blue"] and not colours.word("blue")
