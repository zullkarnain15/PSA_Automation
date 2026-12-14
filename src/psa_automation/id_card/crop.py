from __future__ import annotations

from psa_automation.id_card.models import ID_PHOTO_HEIGHT_PX, ID_PHOTO_WIDTH_PX

# Keep the interactive crop identical to the final processed-photo canvas.
# Using a generic 3:4 crop leaves a small vertical padding strip in the
# 254x352 output, which is visible as extra background below the subject.
CROP_ASPECT_RATIO = ID_PHOTO_WIDTH_PX / ID_PHOTO_HEIGHT_PX


def largest_fixed_crop(
    width: int,
    height: int,
    aspect_ratio: float = CROP_ASPECT_RATIO,
) -> tuple[float, float, float, float]:
    """Return the largest centered normalized crop at the requested pixel ratio."""
    if width <= 0 or height <= 0:
        raise ValueError("Ukuran foto tidak valid.")
    if width / height >= aspect_ratio:
        crop_height = float(height)
        crop_width = crop_height * aspect_ratio
    else:
        crop_width = float(width)
        crop_height = crop_width / aspect_ratio
    left = (width - crop_width) / 2
    top = (height - crop_height) / 2
    return left / width, top / height, (left + crop_width) / width, (top + crop_height) / height


def coerce_fixed_crop(
    crop_box: tuple[float, float, float, float] | None,
    width: int,
    height: int,
    aspect_ratio: float = CROP_ASPECT_RATIO,
) -> tuple[float, float, float, float]:
    """Clamp a normalized crop and fit the largest fixed-ratio box inside it."""
    if crop_box is None:
        return largest_fixed_crop(width, height, aspect_ratio)
    left, top, right, bottom = crop_box
    left, top = max(0.0, min(1.0, left)), max(0.0, min(1.0, top))
    right, bottom = max(left, min(1.0, right)), max(top, min(1.0, bottom))
    box_width = (right - left) * width
    box_height = (bottom - top) * height
    if box_width <= 0 or box_height <= 0:
        return largest_fixed_crop(width, height, aspect_ratio)
    if box_width / box_height >= aspect_ratio:
        crop_height = box_height
        crop_width = crop_height * aspect_ratio
    else:
        crop_width = box_width
        crop_height = crop_width / aspect_ratio
    center_x = (left + right) * width / 2
    center_y = (top + bottom) * height / 2
    return (
        (center_x - crop_width / 2) / width,
        (center_y - crop_height / 2) / height,
        (center_x + crop_width / 2) / width,
        (center_y + crop_height / 2) / height,
    )
