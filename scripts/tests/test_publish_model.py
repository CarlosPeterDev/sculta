import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from publish_model import rel


class PublishModelPathTests(unittest.TestCase):
    def test_accepts_repository_relative_paths(self):
        self.assertEqual(rel("models/phones/demo/demo.glb", "destination"), pathlib.Path("models/phones/demo/demo.glb"))

    def test_rejects_absolute_paths(self):
        with self.assertRaises(ValueError):
            rel("/tmp/model.glb", "destination")

    def test_rejects_parent_traversal(self):
        with self.assertRaises(ValueError):
            rel("models/../../outside.glb", "destination")


if __name__ == "__main__":
    unittest.main()
