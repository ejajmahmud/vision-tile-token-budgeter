"""Exact image tile token estimator and video frame sampling budget planner."""
import math
from dataclasses import dataclass
from enum import Enum
from typing import List, Tuple


class VisionScheme(str, Enum):
    OPENAI_HIGH = "openai_high"
    OPENAI_LOW = "openai_low"
    ANTHROPIC_PATCH = "anthropic_patch"
    GEMINI_TILE = "gemini_tile"


@dataclass
class ImagePlan:
    scheme: VisionScheme
    orig_w: int
    orig_h: int
    resized_w: int
    resized_h: int
    tiles_x: int
    tiles_y: int
    tile_count: int
    estimated_tokens: int
    scale_factor: float


@dataclass
class VideoBudgetPlan:
    duration_sec: float
    chosen_scheme: VisionScheme
    chosen_fps: float
    frame_count: int
    tokens_per_frame: int
    total_tokens: int
    timestamps_sec: List[float]


@dataclass
class BatchPlan:
    images: List[ImagePlan]
    total_tokens: int
    within_budget: bool
    remaining_tokens: int


class VisionBudgeter:
    """Computes VLM vision tile counts, resized dimensions, and video FPS budgets."""

    def _validate_dims(self, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            raise ValueError("Image width and height must be positive")

    def plan_image(self, width: int, height: int, scheme: VisionScheme = VisionScheme.OPENAI_HIGH) -> ImagePlan:
        self._validate_dims(width, height)

        if scheme == VisionScheme.OPENAI_LOW:
            return ImagePlan(
                scheme=scheme,
                orig_w=width,
                orig_h=height,
                resized_w=min(width, 512),
                resized_h=min(height, 512),
                tiles_x=1,
                tiles_y=1,
                tile_count=1,
                estimated_tokens=85,
                scale_factor=round(min(1.0, 512.0 / max(width, height)), 4),
            )

        if scheme == VisionScheme.OPENAI_HIGH:
            w, h = float(width), float(height)
            # Step 1: fit inside 2048x2048
            if max(w, h) > 2048.0:
                s1 = 2048.0 / max(w, h)
                w, h = w * s1, h * s1
            # Step 2: scale shortest side to <= 768
            if min(w, h) > 768.0:
                s2 = 768.0 / min(w, h)
                w, h = w * s2, h * s2
            rw, rh = max(1, int(round(w))), max(1, int(round(h)))
            tx = math.ceil(rw / 512.0)
            ty = math.ceil(rh / 512.0)
            tiles = tx * ty
            tokens = 85 + 170 * tiles
            return ImagePlan(
                scheme=scheme,
                orig_w=width,
                orig_h=height,
                resized_w=rw,
                resized_h=rh,
                tiles_x=tx,
                tiles_y=ty,
                tile_count=tiles,
                estimated_tokens=tokens,
                scale_factor=round(rw / float(width), 4),
            )

        if scheme == VisionScheme.ANTHROPIC_PATCH:
            w, h = float(width), float(height)
            max_edge = 1568.0
            max_pixels = 1_150_000.0
            if max(w, h) > max_edge:
                s = max_edge / max(w, h)
                w, h = w * s, h * s
            if (w * h) > max_pixels:
                s = math.sqrt(max_pixels / (w * h))
                w, h = w * s, h * s
            rw, rh = max(1, int(round(w))), max(1, int(round(h)))
            tokens = max(1, math.ceil((rw * rh) / 750.0))
            return ImagePlan(
                scheme=scheme,
                orig_w=width,
                orig_h=height,
                resized_w=rw,
                resized_h=rh,
                tiles_x=1,
                tiles_y=1,
                tile_count=1,
                estimated_tokens=tokens,
                scale_factor=round(rw / float(width), 4),
            )

        # GEMINI_TILE: 258 tokens per 768x768 tile (low single-tile if <=384 both sides)
        if width <= 384 and height <= 384:
            return ImagePlan(scheme, width, height, width, height, 1, 1, 1, 258, 1.0)
        tx = max(1, math.ceil(width / 768.0))
        ty = max(1, math.ceil(height / 768.0))
        tiles = tx * ty
        return ImagePlan(
            scheme=scheme,
            orig_w=width,
            orig_h=height,
            resized_w=width,
            resized_h=height,
            tiles_x=tx,
            tiles_y=ty,
            tile_count=tiles,
            estimated_tokens=258 * tiles,
            scale_factor=1.0,
        )

    def plan_video(
        self,
        duration_sec: float,
        frame_w: int,
        frame_h: int,
        token_budget: int,
        preferred_scheme: VisionScheme = VisionScheme.OPENAI_HIGH,
        min_fps: float = 0.25,
        max_fps: float = 2.0,
    ) -> VideoBudgetPlan:
        if duration_sec <= 0:
            raise ValueError("duration_sec must be positive")
        if token_budget <= 0:
            raise ValueError("token_budget must be positive")
        if min_fps <= 0 or max_fps < min_fps:
            raise ValueError("Invalid min_fps / max_fps bounds")
        self._validate_dims(frame_w, frame_h)

        schemes = [preferred_scheme]
        if preferred_scheme != VisionScheme.OPENAI_LOW:
            schemes.append(VisionScheme.OPENAI_LOW)

        chosen_scheme = schemes[0]
        chosen_fps = min_fps
        best_count = 0
        best_per_frame = 0

        for sc in schemes:
            per_frame = self.plan_image(frame_w, frame_h, sc).estimated_tokens
            max_frames_affordable = token_budget // per_frame
            if max_frames_affordable >= 1:
                affordable_fps = max_frames_affordable / duration_sec
                if affordable_fps >= min_fps or sc == schemes[-1]:
                    chosen_scheme = sc
                    chosen_fps = min(max_fps, max(min_fps if max_frames_affordable >= math.ceil(duration_sec * min_fps) else affordable_fps, affordable_fps))
                    best_count = min(max_frames_affordable, max(1, int(math.floor(duration_sec * chosen_fps))))
                    best_per_frame = per_frame
                    break

        if best_count == 0:
            raise ValueError("token_budget too small to fit even a single frame")

        actual_fps = round(best_count / duration_sec, 4)
        step = duration_sec / best_count
        timestamps = [round(i * step, 3) for i in range(best_count)]
        return VideoBudgetPlan(
            duration_sec=duration_sec,
            chosen_scheme=chosen_scheme,
            chosen_fps=actual_fps,
            frame_count=best_count,
            tokens_per_frame=best_per_frame,
            total_tokens=best_count * best_per_frame,
            timestamps_sec=timestamps,
        )

    def plan_batch(
        self,
        dimensions: List[Tuple[int, int]],
        token_budget: int,
        scheme: VisionScheme = VisionScheme.OPENAI_HIGH,
    ) -> BatchPlan:
        if token_budget <= 0:
            raise ValueError("token_budget must be positive")
        plans = [self.plan_image(w, h, scheme) for w, h in dimensions]
        total = sum(p.estimated_tokens for p in plans)
        return BatchPlan(
            images=plans,
            total_tokens=total,
            within_budget=total <= token_budget,
            remaining_tokens=token_budget - total,
        )
