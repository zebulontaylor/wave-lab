"""Verify source isolation, content checks and shared physical locks without running solvers."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import surf_snapshot as snapshot
from surf_run import digest, read


class Snapshot(unittest.TestCase):
    def test_copy_detects_drift_and_preserves_host_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = Path("wave-lab/scripts/driver.py")
            source = root / file
            source.parent.mkdir(parents=True)
            source.write_text("first")
            out = root / "wave-lab/build/frozen"
            inputs = {"wave-lab": ("scripts/*.py",)}
            with patch.object(snapshot, "SOURCES", inputs):
                key = snapshot.create(root, out)
                with self.assertRaises(FileExistsError):
                    snapshot.create(root, out)
                source.write_text("second")
                self.assertEqual((out / file).read_text(), "first")
                (out / "wave-lab/build/run").write_text("results")
                self.assertEqual(snapshot.check(root, out, key), key)
                with self.assertRaisesRegex(ValueError, "manifest hash"):
                    snapshot.check(root, out, "changed")
                extra = out / "wave-lab/scripts/new.py"
                extra.touch()
                with self.assertRaisesRegex(ValueError, "new.py"):
                    snapshot.check(root, out)
                extra.unlink()
                lock = out / snapshot.BUILD / snapshot.LOCKS[0]
                self.assertTrue(lock.samefile(root / snapshot.BUILD / snapshot.LOCKS[0]))
                lock.unlink()
                with self.assertRaisesRegex(ValueError, "lock"):
                    snapshot.check(root, out)
                (out / file).unlink()
                with self.assertRaisesRegex(ValueError, "driver.py"):
                    snapshot.check(root, out)

    def test_snapshot_has_the_driver_and_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "compiler"
            key = snapshot.create(snapshot.ROOT, out)
            runner = out / "wave-lab/scripts/surf_block.py"
            subprocess.run([sys.executable, "-B", runner, "--auto", "--registered", "--balance",
                            "--duplicate", "--score", "energy", "--stop-after", "policy"],
                           check=True, stdout=subprocess.PIPE)
            self.assertEqual(snapshot.check(snapshot.ROOT, out), key)
            self.assertTrue(list((out / "wave-lab/build").glob("*/policy.json")))
            self.assertFalse((out / snapshot.BUILD).is_symlink())

    def test_energy_score_uses_matching_library_probes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            compiler = root / "frozen"
            key = snapshot.create(snapshot.ROOT, compiler)
            runner = compiler / "wave-lab/scripts/surf_block.py"
            for score, flags, file in (("weak-energy", ["--weak"], "weak_probes.json"),
                                       ("energy", [], "probes.json")):
                dest = root / score
                subprocess.run([sys.executable, "-B", runner, "--auto", "--example", "--score", "energy",
                                *flags, "--stop-after", "graph", "--out", dest],
                               check=True, stdout=subprocess.PIPE)
                self.assertEqual(read(dest / "mapping.json")["score"], score)
                policy = read(dest / "policy.json")
                probes = {p: v for p, v in policy["sha256"].items() if p.endswith("probes.json")}
                model = "wave-eda/surfing/energy/" + file
                self.assertEqual(probes, {model: digest(compiler / model)})
            self.assertEqual(snapshot.check(snapshot.ROOT, compiler), key)


if __name__ == "__main__":
    unittest.main()
