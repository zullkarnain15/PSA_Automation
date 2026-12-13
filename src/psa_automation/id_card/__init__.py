"""Offline ID Card photo processing engine and MODNet runtime."""

from psa_automation.id_card.engine import IdCardPhotoService, PhotoRenderer
from psa_automation.id_card.models import (
    BatchProcessResult,
    ID_PHOTO_DPI,
    ID_PHOTO_HEIGHT_MM,
    ID_PHOTO_HEIGHT_PX,
    ID_PHOTO_PIXEL_SIZE,
    ID_PHOTO_PRINT_SIZE_MM,
    ID_PHOTO_WIDTH_MM,
    ID_PHOTO_WIDTH_PX,
    PhotoAdjustment,
    PhotoProcessingConfig,
    PhotoRecord,
    PhotoStatus,
    ScanResult,
    FaceDetection,
    FaceDetectionResult,
)

from psa_automation.id_card.modnet import (
    ModelCompatibilityError,
    ModNetRuntime,
    get_modnet_runtime,
)
from psa_automation.id_card.yunet import (
    YuNetCompatibilityError,
    YuNetRuntime,
    get_yunet_runtime,
)
from psa_automation.id_card.template import (
    DEFAULT_ID_CARD_TEMPLATE,
    IdCardTemplateService,
    TemplateGenerationResult,
)
from psa_automation.id_card.template_studio import (
    DEFAULT_CARD_HEIGHT_MM,
    DEFAULT_CARD_WIDTH_MM,
    EmployeeMasterRecord,
    EmployeeMasterRepository,
    TemplateRecord,
    TemplateRenderer,
    TemplateRepository,
    resolve_dynamic_value,
)
from psa_automation.id_card.production_history import ProductionHistoryRepository
from psa_automation.id_card.label_print import LABEL_PRESETS, LabelLayout, LabelPrintService, LabelPreset

__all__ = [
    "BatchProcessResult",
    "FaceDetection",
    "FaceDetectionResult",
    "ID_PHOTO_DPI",
    "ID_PHOTO_HEIGHT_MM",
    "ID_PHOTO_HEIGHT_PX",
    "ID_PHOTO_PIXEL_SIZE",
    "ID_PHOTO_PRINT_SIZE_MM",
    "ID_PHOTO_WIDTH_MM",
    "ID_PHOTO_WIDTH_PX",
    "IdCardPhotoService",
    "ModelCompatibilityError",
    "ModNetRuntime",
    "PhotoAdjustment",
    "PhotoProcessingConfig",
    "PhotoRecord",
    "PhotoRenderer",
    "PhotoStatus",
    "ScanResult",
    "YuNetCompatibilityError",
    "YuNetRuntime",
    "get_modnet_runtime",
    "get_yunet_runtime",
    "DEFAULT_ID_CARD_TEMPLATE",
    "IdCardTemplateService",
    "TemplateGenerationResult",
    "DEFAULT_CARD_HEIGHT_MM",
    "DEFAULT_CARD_WIDTH_MM",
    "EmployeeMasterRecord",
    "EmployeeMasterRepository",
    "TemplateRecord",
    "TemplateRenderer",
    "TemplateRepository",
    "resolve_dynamic_value",
    "ProductionHistoryRepository",
    "LABEL_PRESETS",
    "LabelLayout",
    "LabelPrintService",
    "LabelPreset",
]
