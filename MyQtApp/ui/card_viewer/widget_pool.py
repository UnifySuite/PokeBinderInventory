"""Pool acotado de reciclaje de widgets para grillas de cartas de alto rendimiento y baja RAM."""

from __future__ import annotations

from typing import Callable, Generic, TypeVar

from PyQt6.QtWidgets import QGridLayout, QWidget

T = TypeVar("T", bound=QWidget)


class CardWidgetPool(Generic[T]):
    """
    Reutiliza widgets de carta entre cambios de página, filtros, zoom y redimensionado
    para evitar destruir y reconstruir cientos de objetos Qt en cada actualización.

    Los widgets que quedan inactivos se ocultan y liberan su QPixmap para mantener
    el consumo de memoria RAM acotado (`max_pool_size`).
    """

    def __init__(self, max_pool_size: int = 36):
        self._max_pool_size = max(1, int(max_pool_size))
        self._pool: list[T] = []
        self._cursor: int = 0
        self._reused_count: int = 0
        self._created_count: int = 0

    @property
    def pool_size(self) -> int:
        return len(self._pool)

    @property
    def active_count(self) -> int:
        return self._cursor

    @property
    def stats(self) -> tuple[int, int]:
        """Retorna (created_total, reused_total) para diagnóstico/pruebas."""
        return self._created_count, self._reused_count

    def begin_batch(self, grid: QGridLayout):
        """Prepara el pool para repoblar `grid`: saca los items sin destruir los widgets del pool."""
        pool_ids = {id(w) for w in self._pool}
        while grid.count():
            item = grid.takeAt(0)
            widget = item.widget()
            if widget is None:
                continue
            if id(widget) not in pool_ids:
                widget.setParent(None)
                widget.deleteLater()
        self._cursor = 0

    def acquire(self, factory: Callable[[], T]) -> tuple[T, bool]:
        """
        Devuelve `(widget, is_reused)`.
        Si hay un widget disponible en el pool, lo devuelve para hacer `rebind(...)`;
        de lo contrario, invoca `factory()` y lo registra en el pool.
        """
        if self._cursor < len(self._pool):
            widget = self._pool[self._cursor]
            self._cursor += 1
            self._reused_count += 1
            return widget, True

        widget = factory()
        self._pool.append(widget)
        self._cursor += 1
        self._created_count += 1
        return widget, False

    def end_batch(self):
        """Oculta y libera pixmaps de los slots sobrantes, y recorta si excede `max_pool_size`."""
        for idx in range(self._cursor, len(self._pool)):
            w = self._pool[idx]
            w.hide()
            release_fn = getattr(w, "release_visual_resources", None)
            if callable(release_fn):
                try:
                    release_fn()
                except Exception:
                    pass

        if len(self._pool) > self._max_pool_size and self._cursor <= self._max_pool_size:
            excess = self._pool[self._max_pool_size:]
            self._pool = self._pool[:self._max_pool_size]
            for w in excess:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def clear(self):
        """Destruye todos los widgets del pool (por ejemplo al cerrar la vista)."""
        for w in self._pool:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        self._pool.clear()
        self._cursor = 0
