"""Paquete modularizado del Estudio Avanzado de Portadas y Visor 3D."""

from MyQtApp.ui.cover_studio.rendering import (
    CUSTOM_STICKERS_DIR,
    POKEMON_STICKER_FILES,
    SHAPE_PRESETS,
    STICKER_PRESETS,
    _draw_vector_sticker,
    _regular_poly,
    _render_palette_icon,
    _star_poly,
    has_advanced_elements,
    normalize_advanced_design,
    render_advanced_elements,
    render_back_cover_surface,
    render_inside_cover_surface,
    resolve_sticker_pixmap,
)
from MyQtApp.ui.cover_studio.viewer_3d import (
    Interactive3DViewerDialog,
    _EditableCoverCanvas,
    _Viewer3DCanvas,
)
from MyQtApp.ui.cover_studio.dialog import AdvancedCoverStudioDialog

__all__ = [
    "CUSTOM_STICKERS_DIR",
    "STICKER_PRESETS",
    "SHAPE_PRESETS",
    "POKEMON_STICKER_FILES",
    "normalize_advanced_design",
    "has_advanced_elements",
    "resolve_sticker_pixmap",
    "_star_poly",
    "_regular_poly",
    "_draw_vector_sticker",
    "render_advanced_elements",
    "_render_palette_icon",
    "render_back_cover_surface",
    "render_inside_cover_surface",
    "_EditableCoverCanvas",
    "Interactive3DViewerDialog",
    "_Viewer3DCanvas",
    "AdvancedCoverStudioDialog",
]
