"""Checks the rule for which images stay. Needs only Python:

python3 infrastructure/app-builds/test_tidy_images.py
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent / "pipeline"))
import tidy_images as tidy


def image(tag, day=0, digest=None, app="belt"):
    created = f"2026-12-{day:02}T10:00:00Z" if day else ""
    digest = digest or f"sha256:{tag:0<64}"
    return tidy.Image(app, tag, digest, tidy.made_at(tag, created), {("manifests", digest): 1})


def removed(images, used=None, words=None):
    decisions = tidy.decide(images, used or {}, words or {}, keep=2)
    return sorted(tag for (_, tag), reason in decisions.items() if not reason)


class WhatStays(unittest.TestCase):
    def test_newest_of_each_kind(self):
        releases = [image(f"202612{day}-101010-abcdef{day - 9}") for day in (10, 11, 12)]
        builds = [image("aaa", 20), image("bbb", 22), image("ccc", 21)]
        self.assertEqual(removed(releases + builds), ["20261210-101010-abcdef1", "aaa"])

    def test_each_app_has_its_own_newest(self):
        self.assertEqual(removed([image("aaa", 1), image("bbb", 2), image("ccc", 3, app="dot")]), [])

    def test_in_use_or_named_stays_and_takes_no_place(self):
        images = [image(tag, day) for day, tag in enumerate(["aaa", "bbb", "ccc", "ddd", "eee"], 1)]
        used = {("belt", "aaa"): "belt/belt", ("dot", "bbb"): "another app"}
        self.assertEqual(removed(images, used, {"ccc": "infra main"}), ["bbb"])

    def test_two_tags_on_one_image_count_once(self):
        shared = "sha256:" + "f" * 64
        images = [image("aaa", 1), image("bbb", 2), image("ccc", 3, shared), image("ddd", 3, shared)]
        self.assertEqual(removed(images), ["aaa"])

    def test_no_date_stays(self):
        images = [image("old"), image("aaa", 1), image("bbb", 2), image("ccc", 3)]
        self.assertEqual(removed(images), ["aaa"])
        self.assertIsNone(tidy.made_at("aaa", "1970-01-01T00:00:00Z"))

    def test_in_use_by_digest_after_its_tag_moved_on(self):
        old = "sha256:" + "0" * 64
        images = [image("aaa", 1)]
        used = {("belt", old): "belt-dev/belt", ("belt", images[0].digest): "belt/belt"}
        decisions = tidy.decide(images, used, {})
        self.assertEqual(tidy.images_without_a_tag(images, decisions, used), [("belt", old)])
        held = image(tidy.held_tag(old), 1, old)
        self.assertEqual(removed([held], used), [])
        self.assertEqual(removed([held]), [held.tag])

    def test_references(self):
        digest = "sha256:" + "a" * 64
        for reference, expected in {
            "registry.dawnfire.casa/belt:abc": ("belt", "abc", None),
            f"registry.dawnfire.casa/belt:abc@{digest}": ("belt", "abc", digest),
            f"registry.dawnfire.casa/belt@{digest}": ("belt", None, digest),
            "registry.dawnfire.casa/test/hello": ("test/hello", "latest", None),
            "ghcr.io/cyrusae/belt:abc": None,
        }.items():
            self.assertEqual(tidy.split_reference(reference), expected)


if __name__ == "__main__":
    unittest.main()
