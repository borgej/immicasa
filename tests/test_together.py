"""The pictures in Immich with several persons in them."""
from core.library import OLDEST, timeline_view
from core.people import together


class Server:
    hidden = ()
    is_local = False

    def __init__(self):
        self.asked = []

    def me(self):
        return {"id": "me"}

    def search(self, query, smart, page, size, **asked):
        self.asked.append((page, asked))
        make = lambda n, day, owner="me": {"id": n, "localDateTime": day + "T10:00:00", "type": "IMAGE", "isFavorite": False, "ownerId": owner}
        return ({"items": [make("a", "2026-05-02"), make("x", "2026-05-01", "partner")], "nextPage": "2"} if page == 1 else
                {"items": [make("b", "2026-05-01"), make("c", "2025-01-01")], "nextPage": None})


def test_everyone_must_be_there():
    c = Server()
    view = timeline_view(c, "To", personIds=["p", "q"], by=OLDEST, kind="image")
    assert [[a.id for a in s.assets] for s in view.sections] == [["a", "b"], ["c"]] and view.total == 3
    assert c.asked[0][1] == {"personIds": ["p", "q"], "visibility": "timeline", "type": "IMAGE", "order": "asc"}


def test_what_they_are_called():
    assert together(["Ane"]) == "Ane" and together(["Ane", "Bo"]) == "Ane og Bo"
    assert together(["Ane", "Bo", "Ida"]) == "Ane, Bo og Ida" and together(list("ABCDE")) == "A, B og 3 til"
