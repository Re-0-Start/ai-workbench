"""Independent offline checks for the research prototypes."""
import json
import tempfile
import unittest
from pathlib import Path

from tests.support import Sandbox

import numpy as np
from PIL import Image

from packs import frontier


class FrontierTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ctx = Sandbox(Path(temp.name))
        self.rng = np.random.default_rng(761)

    def save(self, data, name="in.png"):
        Image.fromarray(data).save(self.ctx.workspace / name)
        return name

    def run_op(self, name, **params):
        op = "frontier." + name
        result = frontier.run(op, params, self.ctx)
        json.dumps(result, allow_nan=False)
        for key in frontier.SPECS[op]["outputs"]:
            self.assertIn(key, result)
        for key in ("image", "mask", "illumination", "model", "report", "preview"):
            if key in result:
                path = Path(result[key])
                self.assertEqual(self.ctx.output, path.parent)
                self.assertTrue(path.is_file())
        return result

    @staticmethod
    def pixels(path):
        with Image.open(path) as image:
            return np.array(image)

    def test_blind_prediction_excludes_target_even_at_borders(self):
        data = self.rng.integers(20, 235, size=(27, 29, 3), dtype=np.uint8)
        def denoise(array):
            result = self.run_op("blind_denoise", src=self.save(array), max_delta=255, strength=1)
            return self.pixels(result["image"])
        before = denoise(data)
        for row, col in ((0, 0), (0, 28), (26, 13), (7, 0), (10, 15), (15, 15)):
            perturbed = data.copy()
            perturbed[row, col] = (255, 0, 255)
            after = denoise(perturbed)
            np.testing.assert_array_equal(before[row, col], after[row, col])

    def test_blind_noise_reduction_and_outlier_restore(self):
        data = np.rint(self.rng.normal(100, 15, (100, 111, 3))).astype(np.uint8)
        data[45, 43] = 255
        result = self.run_op("blind_denoise", src=self.save(data))
        cleaned = self.pixels(result["image"])
        self.assertLess(cleaned.std(), data.std() * 0.55)
        np.testing.assert_array_equal(cleaned[45, 43], data[45, 43])
        self.assertGreaterEqual(result["stats"]["restored_pixels"], 1)
        model = json.loads(Path(result["model"]).read_text(encoding="utf-8"))
        self.assertEqual(len(model["weights"]), 8)
        self.assertEqual(sum(model["train_counts"]), 100 * 111)
        result = self.run_op("blind_denoise", src="in.png", strength=0)
        np.testing.assert_array_equal(self.pixels(result["image"]), data)

    def test_blind_reuses_only_ordered_full_image_features(self):
        from unittest.mock import patch

        # Both full-image layouts fit in one tile. The last shape samples
        # training coordinates in random order and needs two prediction tiles.
        for height, width, sizes in (
            (255, 257, [65535]),
            (256, 256, [65536]),
            (128, 512, [65536]),
            (66, 993, [65536, 65536, 2]),
        ):
            with self.subTest(size=(width, height)):
                data = self.rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
                with patch.object(frontier, "_features", wraps=frontier._features) as extract:
                    result = self.run_op("blind_denoise", src=self.save(data), strength=1, max_delta=255)
                self.assertEqual([c.args[1].size for c in extract.call_args_list], sizes)
                model = json.loads(Path(result["model"]).read_text("utf8"))
                self.assertEqual(sum(model["train_counts"]), sizes[0])
                # Independently predict all coordinates in raster order using
                # the exported coefficients, including the final partial tile.
                y, x = np.indices((height, width)).reshape(2, -1)
                base, features = frontier._features(np.pad(data, ((2, 2), (2, 2), (0, 0)), "reflect"), y, x)
                weights = np.asarray(model["weights"])[frontier._groups(y, x)]
                prediction = base + np.einsum("ncf,nf->nc", features, weights)
                expected = np.rint(prediction.clip(0, 255)).astype(np.uint8).reshape(data.shape)
                np.testing.assert_array_equal(self.pixels(result["image"]), expected)

    def test_blind_features_are_local_to_one_call(self):
        from unittest.mock import patch

        with patch.object(frontier, "_features", wraps=frontier._features) as extract:
            for value in (31, 209):
                data = np.full((32, 49, 3), value, dtype=np.uint8)
                result = self.run_op("blind_denoise", src=self.save(data), strength=1, max_delta=255)
                np.testing.assert_array_equal(self.pixels(result["image"]), data)
            self.assertEqual(extract.call_count, 2)

    def test_stripes_and_single_colored_impulses(self):
        data = np.full((32, 41, 3), [72, 115, 207], np.uint8)
        data[:, 20] = [232, 244, 40]
        corrupted = data.copy()
        corrupted[10, 8] = [255, 12, 43]
        corrupted[18, 25] = 0
        corrupted[0, 0] = 255
        result = self.run_op("peer_repair", src=self.save(corrupted))
        np.testing.assert_array_equal(self.pixels(result["image"]), data)
        np.testing.assert_array_equal(self.pixels(result["mask"]) > 0,
                                      np.any(corrupted != data, axis=2))
        self.assertEqual(result["stats"]["changed_pixels"], 3)

    def test_relight_chromaticity_gain_and_noop(self):
        data = np.full((45, 63, 3), [24, 48, 72], np.uint8)
        data[:, 0:2] = 0
        data[:, -2:] = [255, 218, 1]
        result = self.run_op("relight", src=self.save(data), radius=9, max_gain=2.5)
        cleaned = self.pixels(result["image"])
        np.testing.assert_array_equal(cleaned[:, :2], data[:, :2])
        np.testing.assert_array_equal(cleaned[:, -2:], data[:, -2:])
        self.assertGreater(cleaned[20, 26, 0], 24)
        self.assertLessEqual(cleaned[20, 26, 0], 60)
        self.assertLessEqual(abs(int(cleaned[20, 26, 2]) - 3*int(cleaned[20, 26, 0])), 2)
        self.assertEqual((45, 63), self.pixels(result["illumination"]).shape)
        identity = self.run_op("relight", src="in.png", strength=0)
        np.testing.assert_array_equal(self.pixels(identity["image"]), data)

    def test_grayscale_and_flat_fields(self):
        for level in (0, 255):
            self.save(np.full((9, 8), level, np.uint8))
            for op in ("blind_denoise", "peer_repair", "relight"):
                result = self.run_op(op, src="in.png")
                np.testing.assert_array_equal(self.pixels(result["image"]),
                                              np.full((9, 8, 3), level, np.uint8))

    def test_report_is_repeatable_and_includes_counterexamples(self):
        result = self.run_op("benchmark", seed=20261215)
        report = Path(result["report"])
        before = report.read_bytes()
        doc = json.loads(before)
        self.assertEqual(doc["seed"], 20261215)
        self.assertEqual(len(doc["summary"]), 3)
        self.assertGreaterEqual(len(doc["cases"]), 18)
        self.assertIn("stress", {case["split"] for case in doc["cases"]})
        self.assertEqual(doc["summary"], result["summary"])
        self.assertEqual(set(doc["references"]), set(doc["summary"]))
        self.assertLess(doc["stress"]["frontier.peer_repair"]["mean_gain_vs_input_db"], 0)
        self.assertLess(doc["stress"]["frontier.blind_denoise"]["mean_gain_vs_input_db"], 0)
        for op in ("blind_denoise", "peer_repair", "relight"):
            summary = doc["summary"]["frontier." + op]
            self.assertGreater(summary["mean_gain_vs_input_db"], 0)
            self.assertGreater(summary["mean_gain_vs_baseline_db"], 0)
        rerun = self.run_op("benchmark", seed=20261215)
        self.assertEqual(before, Path(rerun["report"]).read_bytes())
        different = self.run_op("benchmark", seed=2)
        self.assertNotEqual(before, Path(different["report"]).read_bytes())

    def test_exported_samples_match_public_operations(self):
        result = self.run_op("benchmark")
        reference = self.pixels(result["reference"]).astype(np.float64)
        rows = json.loads(Path(result["report"]).read_text(encoding="utf-8"))["cases"]
        samples = [row for row in rows if "sample" in row]
        self.assertEqual(len(samples), 3)
        for row in samples:
            output = self.run_op(row["op"].split(".")[1], src="out/" + row["sample"])
            actual = self.pixels(output["image"])
            mse = np.mean((reference - actual) ** 2)
            self.assertAlmostEqual(float(mse), row["output"]["mse"], places=7)
            self.assertAlmostEqual(float(10 * np.log10(255 ** 2 / mse)),
                                   row["output"]["psnr_db"], places=5)

    def test_model_subsampling_and_tile_boundaries(self):
        data = np.full((258, 259, 3), 75, dtype=np.uint8)
        data.reshape(-1, 3)[65536] = 246
        result = self.run_op("blind_denoise", src=self.save(data))
        self.assertEqual(result["stats"]["training_pixels"], 65536)
        self.assertEqual(result["stats"]["restored_pixels"], 1)
        repaired = self.run_op("peer_repair", src="in.png")
        np.testing.assert_array_equal(self.pixels(repaired["image"]), np.full_like(data, 75))

    def test_user_benchmark_is_separate_and_handles_perfect_match(self):
        result = self.run_op("benchmark", seed=44, src=self.save(np.zeros((30, 40, 3), np.uint8)))
        data = json.loads(Path(result["report"]).read_text(encoding="utf-8"))
        self.assertEqual(data["reference"], "user")
        self.assertEqual({row["split"] for row in data["cases"]}, {"user"})
        self.assertTrue(any(row["output"]["psnr_db"] is None for row in data["cases"]))
        for metric in data["summary"].values():
            self.assertNotIn("synthetic_pass", metric)

    def test_bounded_image_decoding_and_parameters(self):
        self.save(np.zeros((8, 8, 4), np.uint8), "transparent.png")
        self.save(np.zeros((7, 8), np.uint8), "small.png")
        self.save(np.zeros((9, 8500), np.uint8), "wide.png")
        self.save(np.zeros((8, 8), np.uint16), "precision.png")
        with (self.ctx.workspace / "bad.jpg").open("wb") as stream:
            stream.write(b"bad data")
        for src in ("small.png", "wide.png", "transparent.png", "bad.jpg", "precision.png"):
            with self.subTest(src=src), self.assertRaises(ValueError):
                self.run_op("peer_repair", src=src)
        good = self.save(np.zeros((25, 32, 3), np.uint8))
        for op, params in (("relight", {"strength": float("nan")}),
                           ("relight", {"radius": 0}),
                           ("blind_denoise", {"max_delta": 256}),
                           ("peer_repair", {"tolerance": -1}),
                           ("benchmark", {"seed": -1})):
            with self.subTest(op=op), self.assertRaises(ValueError):
                self.run_op(op, src=good, **params)
        with self.assertRaises(ValueError):
            frontier.run("frontier.unknown", {}, self.ctx)


if __name__ == "__main__":
    unittest.main()
