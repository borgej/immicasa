import pytest
from core.places import around, columns, from_world, grouped, tiles, to_world


def test_there_and_back():
    for at in ((69.65, 18.96), (-33.9, 151.2), (0, 0), (40.7, -74)):
        assert from_world(*to_world(*at)) == pytest.approx(at)
    assert to_world(0, 0) == pytest.approx((.5, .5)) and to_world(90, 0)[1] == pytest.approx(0, abs=1e-5)


def test_near_ones_are_together_and_apart_when_nearer():
    a, b, c = to_world(69.65, 18.96), to_world(69.66, 18.97), to_world(59.9, 10.7)
    points = [("a", *a), ("b", *b), ("c", *c)]
    assert [g.ids for g in grouped(points, 1 / 64)] == [["c"], ["a", "b"]]
    assert len(grouped(points, 1 / 2 ** 18)) == 3


def test_all_are_in_the_room():
    points = [to_world(69.65, 18.96), to_world(59.9, 10.7)]
    x, y, zoom = around(points, 800, 600, 256, 17)
    size = 256 * 2 ** zoom
    assert all(abs(p[0] - x) * size <= 400 and abs(p[1] - y) * size <= 300 for p in points) and zoom >= 5
    x, _y, zoom = around([to_world(0, 179), to_world(0, -179)], 800, 600, 256, 17)       # Fiji
    assert zoom > 5 and (x < .01 or x > .99)
    assert around([to_world(60, 10)] * 3, 800, 600, 256, 17)[2] == 17


def test_only_the_tiles_that_are_seen():
    seen = tiles(.5, .5, 4, 800, 600, 256)
    assert len(seen) <= 5 * 4 and all(-256 < px < 800 and -256 < py < 600 for _c, _r, px, py in seen)
    assert all(0 <= c < 2 and 0 <= r < 2 for c, r, _x, _y in tiles(0, 0, 1, 1200, 600, 256))


def test_two_at_the_same_spot_do_not_hide_the_others():
    points = [to_world(69.65, 18.96)] * 2 + [to_world(59.9, 10.7), to_world(40.7, -74)]
    x, _y, zoom = around(points, 800, 600, 256, 17)
    assert all(abs(p[0] - x) * 256 * 2 ** zoom <= 400 for p in points)


def test_columns_go_round_the_world():
    assert columns(.1, .3, .1) >= {1, 2} and {9, 0} <= columns(-.05, .05, .1) == columns(.95, 1.05, .1) <= {9, 10, 0} and len(columns(-.2, 1.2, .1)) >= 10


def test_a_place_the_user_gives_goes_before_the_one_in_the_file(tmp_path):
    from core.labels import sidecar
    from tests.test_labels import ids, library
    c = library(tmp_path, "a.jpg", "b.jpg")
    a, b = ids(c)["a.jpg"], ids(c)["b.jpg"]
    with c.write() as db:
        db.execute("UPDATE files SET lat = 10, lon = 20 WHERE id = ?", (a,))
    was = c.places_of([a, b])
    c.put_places({a: (69.65, 18.96), b: (0, -74.5)})
    assert {i: (lat, lon) for i, lat, lon, _k in c.located()} == {a: (69.65, 18.96), b: (0, -74.5)}
    assert c.asset(b)["exifInfo"]["latitude"] == 0 and c.asset(a)["exifInfo"]["longitude"] == 18.96
    said = sidecar(*c.sidecar(a))
    assert b"69,39.000000N" in said and b"18,57.600000E" in said and b"74,30.000000W" in sidecar([], None, (0, -74.5))
    with c.write() as db:                                       # it follows a file that leaves and comes back
        c._put_aside(db, [a])
        assert db.execute("SELECT spot FROM lost").fetchone()[0] == "[69.65, 18.96]"
    c.put_places(was)
    assert [r[1:3] for r in c.located()] == [(10, 20)]
    c.close()
