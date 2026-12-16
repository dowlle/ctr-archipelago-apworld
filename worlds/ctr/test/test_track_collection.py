import json
import unittest
from pathlib import Path

from .. import custom_packages
from ..tools import track_collection as api


class TestTrackCollection(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).parents[1] / "data/track_catalogue.json"
        self.catalogue = json.loads(source.read_text(encoding="utf-8"))
        self.keys = ["country-speedway", "baby-t-park"]
        self.raw = api.share(self.catalogue, "Two tracks", self.keys)

    def test_share_one_collection_between_two_rooms(self):
        data = api.review(self.catalogue, self.raw)
        self.assertEqual([len(t["files"].split(":")) for t in data["tracks"]], [4, 2])
        a = api.player_settings(self.catalogue, self.raw, self.keys[:1])
        b = api.player_settings(self.catalogue, self.raw, self.keys[1:])
        self.assertEqual(a["custom_tracks"], b["custom_tracks"])
        self.assertNotEqual(a["required_entries"], b["required_entries"])
        self.assertEqual(api.player_settings(self.catalogue, self.raw)["required_entries"], [])
        self.assertEqual(custom_packages.admit_all(a["custom_tracks"], yaml_input=True),
                         custom_packages.admit_all(self.keys, yaml_input=True))
        with self.assertRaises(ValueError):
            api.player_settings(self.catalogue, self.raw, ["not-in-list"])

    def test_titles_are_not_identity(self):
        data = json.loads(self.raw)
        row = data["tracks"][0]
        row.update(title="Other", revision="unknown")
        out = api.player_settings(self.catalogue, json.dumps(data).encode())
        self.assertEqual(out["custom_tracks"][0]["track_key"], self.keys[0])
        row["files"] = row["files"][:129]
        bad = json.dumps(data).encode()
        self.assertIsNone(api.review(self.catalogue, bad)["tracks"][0]["edition"])
        with self.assertRaisesRegex(ValueError, "no exact match"):
            api.player_settings(self.catalogue, bad)

    def test_closed_format(self):
        data = json.loads(self.raw)
        for edit in [dict(version=True), dict(required_entries=self.keys), dict(tracks=[]),
                     dict(name="é" * 13), dict(name="x\x00"), dict(tracks=data["tracks"] * 2),
                     dict(tracks=[dict(data["tracks"][0], path="unexpected")])]:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                api.read_collection(json.dumps(dict(data, **edit)).encode())
        for raw in [b'{"version":1,' + self.raw[1:], self.raw + b" " * api.MAX_BYTES, b"\xff"]:
            with self.assertRaises(ValueError):
                api.read_collection(raw)

    def test_every_edition_round_trips(self):
        editions = list(self.catalogue["editions"])
        raw = api.share(self.catalogue, "All", editions)
        self.assertEqual([row["edition"] for row in api.review(self.catalogue, raw)["tracks"]], editions)
