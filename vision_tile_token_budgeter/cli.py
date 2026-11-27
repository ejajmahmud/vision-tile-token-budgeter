"""CLI for Vision Tile Token Budgeter."""
import argparse
import json
from .core import VisionBudgeter, VisionScheme


def main() -> None:
    parser = argparse.ArgumentParser(description="Compute VLM image/video tile token budgets")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--scheme", default="openai_high", choices=[s.value for s in VisionScheme])
    args = parser.parse_args()

    plan = VisionBudgeter().plan_image(args.width, args.height, VisionScheme(args.scheme))
    print(json.dumps({
        "scheme": plan.scheme.value,
        "resized": [plan.resized_w, plan.resized_h],
        "tiles": [plan.tiles_x, plan.tiles_y, plan.tile_count],
        "estimated_tokens": plan.estimated_tokens,
    }, indent=2))


if __name__ == "__main__":
    main()
