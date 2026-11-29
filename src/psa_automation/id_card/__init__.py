"""ID Card Generator foundations.

Sprint 1 intentionally exposes only the offline MODNet runtime foundation. UI,
batch processing, template management, and PDF generation belong to later
sprints.
"""

from psa_automation.id_card.modnet import (
    ModelCompatibilityError,
    ModNetRuntime,
    get_modnet_runtime,
)

__all__ = ["ModelCompatibilityError", "ModNetRuntime", "get_modnet_runtime"]
