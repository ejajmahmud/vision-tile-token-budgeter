"""Unit tests for Vision Tile Token Budgeter."""
import unittest
from vision_tile_token_budgeter.core import VisionBudgeter, VisionScheme


class TestVisionBudgeter(unittest.TestCase):
    def setUp(self):
        self.budgeter = VisionBudgeter()

    def test_openai_high_and_low_exact_math(self):
        low = self.budgeter.plan_image(3840, 2160, VisionScheme.OPENAI_LOW)
        self.assertEqual(low.estimated_tokens, 85)

        # 1920x1080 -> shortest side 1080 > 768 -> scale to 1365x768 -> 3x2 = 6 tiles
        high = self.budgeter.plan_image(1920, 1080, VisionScheme.OPENAI_HIGH)
        self.assertEqual((high.resized_w, high.resized_h), (1365, 768))
        self.assertEqual((high.tiles_x, high.tiles_y, high.tile_count), (3, 2, 6))
        self.assertEqual(high.estimated_tokens, 85 + 170 * 6)

    def test_anthropic_and_gemini_schemes(self):
        anth = self.budgeter.plan_image(4000, 3000, VisionScheme.ANTHROPIC_PATCH)
        self.assertLessEqual(max(anth.resized_w, anth.resized_h), 1568)
        self.assertLessEqual(anth.resized_w * anth.resized_h, 1_150_500)
        self.assertGreater(anth.estimated_tokens, 1000)

        gem = self.budgeter.plan_image(1500, 900, VisionScheme.GEMINI_TILE)
        self.assertEqual(gem.tile_count, 4)
        self.assertEqual(gem.estimated_tokens, 258 * 4)

    def test_video_budget_downgrades_scheme_to_fit(self):
        # 20s video, 1000 token budget cannot afford high-res (1105/frame), falls back to openai_low (85/frame)
        vp = self.budgeter.plan_video(duration_sec=20.0, frame_w=1920, frame_h=1080, token_budget=1000)
        self.assertEqual(vp.chosen_scheme, VisionScheme.OPENAI_LOW)
        self.assertLessEqual(vp.total_tokens, 1000)
        self.assertEqual(len(vp.timestamps_sec), vp.frame_count)

    def test_batch_and_error_paths(self):
        bp = self.budgeter.plan_batch([(1024, 1024), (512, 512)], token_budget=1500, scheme=VisionScheme.OPENAI_HIGH)
        self.assertTrue(bp.within_budget)
        with self.assertRaises(ValueError):
            self.budgeter.plan_image(0, 100)
        with self.assertRaises(ValueError):
            self.budgeter.plan_video(10.0, 1920, 1080, token_budget=10)
