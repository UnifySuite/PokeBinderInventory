"""Fachada de compatibilidad; la implementación pura vive en MyQtApp.services.images.missing_analyzer."""

from MyQtApp.services.images.missing_analyzer import (
    clean_card_filename,
    scan_local_images as _scan_local_images,
    analyze_missing_images,
    sync_missing_webp_images,
    export_analysis_report,
)

__all__ = [
    "clean_card_filename",
    "_scan_local_images",
    "analyze_missing_images",
    "sync_missing_webp_images",
    "export_analysis_report",
]
