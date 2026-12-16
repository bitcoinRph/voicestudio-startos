"""The PocketTTS build guard must refuse an image that cannot run the engine."""

import importlib.util
import pathlib
import unittest

SPEC = importlib.util.spec_from_file_location(
    "check_pockettts",
    pathlib.Path(__file__).resolve().parents[2] / "image" / "check_pockettts.py",
)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)

# What pocket-tts 2.1.0 declares (its wheel METADATA), shortened.
DECLARED = [
    "beartype>=0.22.5",
    "numpy>=2",
    "torch>=2.5.0",
    "soundfile>=0.12.0; extra == 'audio'",
    "torchao>=0.16.0; extra == 'quantize'",
]
IMAGE = {"beartype": "0.22.9", "numpy": "2.2.6", "torch": "2.10.0+cu128"}


class Unmet(unittest.TestCase):
    def test_an_image_that_holds_every_requirement_passes(self):
        self.assertEqual(guard.unmet(DECLARED, IMAGE.get), [])

    def test_a_cuda_build_of_torch_satisfies_the_public_specifier(self):
        self.assertEqual(guard.unmet(["torch>=2.5.0"], {"torch": "2.10.0+cu128"}.get), [])

    def test_a_missing_requirement_is_reported(self):
        have = {k: v for k, v in IMAGE.items() if k != "beartype"}
        problems = guard.unmet(DECLARED, have.get)
        self.assertEqual(len(problems), 1)
        self.assertIn("beartype is not installed", problems[0])

    def test_a_version_below_the_floor_is_reported(self):
        problems = guard.unmet(DECLARED, {**IMAGE, "numpy": "1.26.4"}.get)
        self.assertEqual(len(problems), 1)
        self.assertIn("numpy 1.26.4 does not satisfy numpy>=2", problems[0])

    def test_requirements_behind_an_extra_are_not_demanded(self):
        self.assertEqual(guard.unmet(["soundfile>=0.12.0; extra == 'audio'"], {}.get), [])


if __name__ == "__main__":
    unittest.main()
