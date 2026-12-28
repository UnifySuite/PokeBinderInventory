"""Gestión segura de QThreads desacoplados para diálogos y overlays de cartas."""

_ACTIVE_BG_THREADS = set()


def _track_detached_thread(thread):
    """Mantiene vivo un QThread sin padre hasta que finalice limpiamente."""
    if thread is None:
        return
    _ACTIVE_BG_THREADS.add(thread)

    def _cleanup():
        _ACTIVE_BG_THREADS.discard(thread)
        try:
            thread.deleteLater()
        except RuntimeError:
            pass

    thread.finished.connect(_cleanup)
