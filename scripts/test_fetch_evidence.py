"""Tests of the download. A release records the hashes of tests/*.py, so they are not there."""

import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from fetch_evidence import ROOT, extract

from lab.release import sha256, verify


class EvidenceDownloadTests(unittest.TestCase):
    def test_downloaded_campaigns_match_recorded_manifests(self):
        expected = {
            "agent-pilot-01": "47e51fa27ca7d2f9790f2c57d2f29b416d84b12cad58808cf06694132c7416be",
            "agent-study-01": "06bfc38ed4439ecab03fe2a311ff6521a73ecff8002c808c38d38d1427552a3d",
            "agent-study-02": "c0d25666d5d6bdc7567c306bd33143d81e49fa7ea12001a2c1c8af7d1f6d72b3",
            "agent-study-03": "4dafbed06cf2afe398cec6ba9b9044938ca09dd78534cb226265c755be3dca91",
        }
        for directory, digest in expected.items():
            release = ROOT / "artifacts" / directory
            self.assertFalse(release.is_symlink())
            if release.exists():
                self.assertEqual(sha256(release / "manifest.json"), digest)
                self.assertGreater(verify(release), 0)

    def test_retained_examples_are_unchanged(self):
        # The download also compares these to the original archive byte for byte.
        examples = ROOT / "reports/examples"
        expected = {
            "first-proposal.json": "4d41bb75ccb4e8264f6ee3db3b65f2c30682cad1c8ddac7dac7d2a3fd50fbd31",
            "future-move.json": "135582a202c5329dca5c95fc35d8b0a5c531fbc4e249a745e0efb0f9a277478d",
            "rejected-response.json": "2658a9ddc3382b2a72f3d7fc64333470e92c8be249ebf0e2763bb065abd34f47",
        }
        self.assertFalse(examples.is_symlink())
        self.assertEqual({p.name for p in examples.iterdir()}, set(expected))
        for name, digest in expected.items():
            path = examples / name
            self.assertFalse(path.is_symlink())
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_round_trip_integrity_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive, expected = self.archive(root, "artifacts/study/result.json")
            output = root / "download"
            (output / "local-run").mkdir(parents=True)
            (output / "local-run/keep.txt").write_text("local result")
            extract(archive, output, expected)
            self.assertEqual((output / "local-run/keep.txt").read_text(), "local result")
            self.assertEqual((output / "study/result.json").read_bytes(), b"{}")
            with self.assertRaises(FileExistsError):
                extract(archive, output, expected)
            with self.assertRaises(ValueError):
                extract(archive, root / "bad-checksum", {**expected, "sha256": "0" * 64})
            self.assertFalse((root / "bad-checksum").exists())

    def test_rejects_unsafe_entries_and_wrong_inventory_before_writing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, kind in [
                ("artifacts/study/../../escape", tarfile.REGTYPE),
                ("/absolute", tarfile.REGTYPE),
                ("artifacts/unknown/result.json", tarfile.REGTYPE),
                ("artifacts/study/link", tarfile.SYMTYPE),
            ]:
                with self.subTest(name=name):
                    archive, expected = self.archive(root, name, kind)
                    with self.assertRaises(ValueError):
                        extract(archive, root / "output", expected)
                    self.assertFalse((root / "output").exists())
            archive, expected = self.archive(root, "artifacts/study/result.json")
            for changed in [{"file_count": 2}, {"unpacked_bytes": 999}]:
                with self.assertRaises(ValueError):
                    extract(archive, root / "output", {**expected, **changed})

    @staticmethod
    def archive(root, name, kind=tarfile.REGTYPE):
        archive = root / "evidence.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            member = tarfile.TarInfo(name)
            member.type = kind
            member.size = 2 if kind == tarfile.REGTYPE else 0
            member.linkname = "../../outside" if kind == tarfile.SYMTYPE else ""
            bundle.addfile(member, io.BytesIO(b"{}"))
        return archive, {
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            "archive_bytes": archive.stat().st_size,
            "unpacked_bytes": member.size,
            "file_count": 1,
            "directories": ["study"],
        }


if __name__ == "__main__":
    unittest.main()
