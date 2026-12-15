"""Release checks use local fixtures, never a network or a sibling checkout."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ..tools import audit_track_catalogue as checker


def frozen(catalogue):
    return dict(defaults=catalogue["defaults"].copy(),
                editions={a: checker.digest(d) for a, d in catalogue["editions"].items()})


class TestCatalogueAudit(unittest.TestCase):
    def setUp(self):
        self.data = checker.read(checker.CATALOGUE)
        self.lock = checker.read(checker.LOCK)
        self.sources, self.merged, self.partners = {}, {}, set()
        self.tables = self.sources, self.merged, self.partners
        self.editions = self.data["editions"]
        self.alias = self.data["defaults"]["country-speedway"]
        self.country = self.editions[self.alias]
        for d in self.editions.values():
            main, relic = checker._pins(d, "files"), checker._pins(d, "relic_files")
            self.sources[main] = d["display_name"]
            if relic:
                self.sources[relic] = d["display_name"]
                self.merged[main] = checker._mode_row(d)
                self.partners.add(relic)

    def check(self):
        return checker.audit(self.data, self.data, self.lock, self.tables)

    def test_release_snapshot_and_native_file_reader(self):
        with TemporaryDirectory() as root:
            platform = Path(root) / "include/platform"
            platform.mkdir(parents=True)
            rows = ["TS_SAPHI(" + json.dumps([*pair, name, 1, 2, 3])[1:-1] + ")"
                    for pair, name in self.sources.items()]
            mode = ["MP(" + json.dumps(row)[1:-1] + ")" for row in self.merged.values()]
            (platform / "native_saphi_sources.inc").write_text("\n".join(rows), encoding="utf-8")
            (platform / "native_track_mode_pairs.inc").write_text("/* MP(example) */\n" + "\n".join(mode),
                                                                   encoding="utf-8")
            self.tables = checker.native_tables(Path(root))
            report = self.check()
            self.assertEqual(report["file_pairs"], len(self.editions) + len(self.merged))
            self.assertGreaterEqual(report["split_editions"], 5)

    def test_duplicate_json_names_refused_before_comparison(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "duplicate.json"
            path.write_text('{"defaults":{"x":"x@1","x":"x@2"},"editions":{}}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate JSON field"):
                checker.read(path)

    def test_two_editions_keep_frozen_default(self):
        key = "baby-t-park"
        alias = self.data["defaults"][key]
        new = copy.deepcopy(self.editions[alias])
        new.update(revision="9.9.9", id="package/baby-t-park/9.9.9", evidence=[])
        new["files"][0]["sha256"] = "f" * 64
        self.sources[checker._pins(new, "files")] = new["display_name"]
        self.editions["baby-t-park@9.9.9"] = new
        with self.assertRaisesRegex(ValueError, "unreviewed"):
            self.check()
        self.lock["editions"]["baby-t-park@9.9.9"] = checker.digest(new)
        self.assertEqual(self.check()["editions"], len(self.editions))
        self.data["defaults"][key] = "baby-t-park@9.9.9"
        with self.assertRaisesRegex(ValueError, "Frozen defaults"):
            self.check()

    def test_ap_pie_difference_including_bool_vs_integer(self):
        web = copy.deepcopy(self.data)
        web["editions"][self.alias]["capabilities"]["arcade"] = 1
        with self.assertRaisesRegex(ValueError, "AP-Pie"):
            checker.audit(self.data, web, self.lock, self.tables)

    def test_unknown_main_or_relic_pin(self):
        for field in ("files", "relic_files"):
            for index in (0, 1):
                with self.subTest(field=field, index=index):
                    pin = self.country[field][index]
                    old = pin["sha256"]
                    pin["sha256"] = "e" * 64
                    with self.assertRaisesRegex(ValueError, "unknown native"):
                        self.check()
                    pin["sha256"] = old

    def test_wrong_identity(self):
        self.country["id"] = "package/country-speedway/9"
        with self.assertRaisesRegex(ValueError, "must be"):
            self.check()

    def test_revision_and_alias_must_agree(self):
        self.editions["country-speedway@9"] = self.editions.pop(self.alias)
        with self.assertRaisesRegex(ValueError, "edition alias"):
            self.check()

    def test_wrong_native_title(self):
        self.sources[checker._pins(self.country, "files")] = "A different track"
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            self.check()

    def test_other_tracks_do_not_inherit_the_relic_exception(self):
        self.country["relic_revision"] = "1.3.0"
        self.merged[checker._pins(self.country, "files")][6] = "1.3.0-relic"
        self.lock = frozen(self.data)
        with self.assertRaisesRegex(ValueError, "split pair"):
            self.check()

    def test_duplicate_collection_identity(self):
        d = copy.deepcopy(self.editions[self.data["defaults"]["baby-t-park"]])
        d.update(id="package/baby-t-park/8", revision="8")
        self.editions["baby-t-park@8"] = d
        with self.assertRaisesRegex(ValueError, "duplicate collection pins"):
            self.check()

    def test_missing_partner(self):
        self.country.pop("relic_files")
        self.country.pop("relic_revision")
        with self.assertRaisesRegex(ValueError, "split pair"):
            self.check()

    def test_wrong_partner_revision(self):
        self.country["relic_revision"] = "9"
        with self.assertRaisesRegex(ValueError, "split pair"):
            self.check()

    def test_sunken_installed_revision_exception_is_exact(self):
        alias = "sunken-sprint@1.0.0"
        d = self.editions[alias]
        native = self.merged[checker._pins(d, "files")]
        native[6] = "1.0.0-relic"
        self.assertEqual(self.check()["installed_revision_exceptions"], [alias])
        native[6] = "1.0.0-other"
        with self.assertRaisesRegex(ValueError, "split pair"):
            self.check()
        native[6] = "1.0.0-relic"
        d["relic_revision"] = native[6]
        self.lock = frozen(self.data)
        with self.assertRaisesRegex(ValueError, "installed descriptor"):
            self.check()
        d["relic_revision"] = "1.0.0"
        d["relic_files"][0]["sha256"] = native[7] = "c" * 64
        self.sources[checker._pins(d, "relic_files")] = d["display_name"]
        self.lock = frozen(self.data)
        with self.assertRaisesRegex(ValueError, "installed descriptor"):
            self.check()

    def test_pins_changed_in_both_copies_still_need_review(self):
        self.country["laps"] = 5
        with self.assertRaisesRegex(ValueError, "modified descriptor"):
            self.check()

    def test_foreign_default_even_if_lock_is_edited(self):
        self.data["defaults"]["baby-t-park"] = self.alias
        self.lock = frozen(self.data)
        with self.assertRaisesRegex(ValueError, "mismatched default"):
            self.check()
