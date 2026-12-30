"""Rutas del proyecto, almacenamiento persistente del usuario y recuperación de respaldo inicial."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys


def _resolve_repo_root() -> str:
    """Retorna la raíz del repositorio subiendo desde MyQtApp/core/paths.py."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load_app_version(default: str = "3.2.1") -> str:
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(os.path.dirname(os.path.abspath(sys.executable)))
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            candidates.append(meipass)
    candidates.append(_resolve_repo_root())
    for base in candidates:
        vf = os.path.join(base, "version.json")
        if os.path.isfile(vf):
            try:
                with open(vf, "r", encoding="utf-8-sig") as fh:
                    v = str(json.load(fh).get("version", "")).strip().lstrip("vV")
                if v:
                    return v
            except Exception:
                pass
    return default


APP_VERSION = _load_app_version("3.2.1")

# Rutas absolutas del proyecto
if getattr(sys, "frozen", False):
    BUNDLE_DIR = sys._MEIPASS
    EXE_DIR = os.path.dirname(sys.executable)
else:
    BUNDLE_DIR = _resolve_repo_root()
    EXE_DIR = BUNDLE_DIR

PROJECT_ROOT = BUNDLE_DIR

# Carpetas de assets estáticos (empaquetados con el exe)
ASSETS_DIR = os.path.join(BUNDLE_DIR, "assets")
ICONS_DIR = os.path.join(ASSETS_DIR, "icons")
PERFIL_DIR = os.path.join(ASSETS_DIR, "perfil")
SOUNDS_DIR = os.path.join(ASSETS_DIR, "sounds")
STYLE_FILE = os.path.join(ASSETS_DIR, "style.qss")
STYLE_DARK_FILE = os.path.join(ASSETS_DIR, "style_dark.qss")


def get_user_data_dir() -> str:
    """Directorio persistente local de datos del usuario (sobrevive a actualizaciones del launcher)."""
    override = os.environ.get("POKEBINDER_DATA_DIR")
    if override:
        os.makedirs(override, exist_ok=True)
        return override
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
        path = os.path.join(base, "PokeBinder")
    else:
        path = os.path.join(os.path.expanduser("~"), ".pokebinder")
    os.makedirs(path, exist_ok=True)
    return path


USER_DATA_DIR = get_user_data_dir()
BACKUPS_DIR = os.path.join(USER_DATA_DIR, "backups")
os.makedirs(BACKUPS_DIR, exist_ok=True)
HOLO_MASKS_DIR = os.path.join(USER_DATA_DIR, "holo_masks")
os.makedirs(HOLO_MASKS_DIR, exist_ok=True)

# Carpeta de imágenes descargadas (en la ruta del ejecutable para aprovechar assets-v1 del launcher)
IMAGES_DIR = os.path.join(EXE_DIR, "assets", "images")
IMAGES_HD_DIR = os.path.join(EXE_DIR, "assets", "images_hd")
IMAGES_WEBP_DIR = os.path.join(EXE_DIR, "assets", "images_webp")
os.makedirs(IMAGES_HD_DIR, exist_ok=True)
os.makedirs(IMAGES_WEBP_DIR, exist_ok=True)

# Base de datos y persistencia de usuario en AppData/Local/PokeBinder
SEED_DB_PATH = os.path.join(BUNDLE_DIR, "PokeDatabase.db")
DB_PATH = os.path.join(USER_DATA_DIR, "PokeDatabase.db")
DATABASE_URL = f"sqlite:///{DB_PATH}"

# Configuración y Persistencia de Carpetas/Binders
SETTINGS_FILE = os.path.join(USER_DATA_DIR, "settings.json")
BINDER_DATA_FILE = os.path.join(USER_DATA_DIR, "binder_data.json")


def _find_latest_healthy_backup_db(backups_dir: str) -> str | None:
    """Devuelve el respaldo SQLite sano más reciente en `backups_dir`, priorizando uno con cuentas."""
    if not backups_dir or not os.path.isdir(backups_dir):
        return None

    candidates = []
    try:
        for fname in os.listdir(backups_dir):
            if fname.startswith("PokeDatabase_backup_") and fname.endswith(".db"):
                fpath = os.path.join(backups_dir, fname)
                if os.path.isfile(fpath) and os.path.getsize(fpath) > 0:
                    candidates.append((os.path.getmtime(fpath), fpath))
    except Exception:
        return None

    candidates.sort(key=lambda item: item[0], reverse=True)
    first_healthy = None
    for _, fpath in candidates:
        conn = None
        try:
            conn = sqlite3.connect(f"file:{fpath}?mode=ro", uri=True, timeout=3)
            cur = conn.cursor()
            rows = cur.execute("PRAGMA quick_check").fetchall()
            if not rows or rows[0][0] != "ok":
                continue
            if first_healthy is None:
                first_healthy = fpath
            has_users_tbl = cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Usuarios'"
            ).fetchone()
            if has_users_tbl and cur.execute("SELECT 1 FROM Usuarios LIMIT 1").fetchone():
                return fpath
        except Exception:
            continue
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
    return first_healthy


def ensure_user_data_initialized():
    """
    Inicializa los archivos persistentes del usuario en USER_DATA_DIR (%LOCALAPPDATA%\\PokeBinder)
    si aún no existen, priorizando respaldos existentes y migrando datos previos cuando corresponda.
    """
    os.makedirs(USER_DATA_DIR, exist_ok=True)

    # 1. Base de datos SQLite
    if not os.path.exists(DB_PATH) or os.path.getsize(DB_PATH) <= 0:
        restored_from_backup = False
        latest_backup = _find_latest_healthy_backup_db(BACKUPS_DIR)
        if latest_backup and os.path.abspath(latest_backup) != os.path.abspath(DB_PATH):
            try:
                shutil.copy2(latest_backup, DB_PATH)
                for suffix in ("-wal", "-shm", "-journal"):
                    sidecar = DB_PATH + suffix
                    if os.path.exists(sidecar):
                        try:
                            os.remove(sidecar)
                        except Exception:
                            pass
                print(f"[Storage] Base de datos recuperada en {DB_PATH} desde respaldo {latest_backup}")
                restored_from_backup = True
            except Exception as e:
                print(f"[Storage] Error recuperando DB desde respaldo {latest_backup}: {e}")

        if not restored_from_backup:
            legacy_candidates = [
                os.path.join(EXE_DIR, "PokeDatabase.db"),
                os.path.join(EXE_DIR, "_internal", "PokeDatabase.db"),
                SEED_DB_PATH,
            ]
            for cand in legacy_candidates:
                if cand and os.path.exists(cand) and os.path.abspath(cand) != os.path.abspath(DB_PATH):
                    try:
                        shutil.copy2(cand, DB_PATH)
                        print(f"[Storage] Base de datos inicializada en {DB_PATH} desde {cand}")
                        break
                    except Exception as e:
                        print(f"[Storage] Error copiando DB desde {cand}: {e}")

    # 2. Datos de Binders (binder_data.json)
    if not os.path.exists(BINDER_DATA_FILE):
        migrated = False
        legacy_binder_candidates = [
            os.path.join(EXE_DIR, "assets", "binder_data.json"),
            os.path.join(EXE_DIR, "_internal", "assets", "binder_data.json"),
            os.path.join(ASSETS_DIR, "binder_data.json"),
        ]
        for cand in legacy_binder_candidates:
            if cand and os.path.exists(cand) and os.path.abspath(cand) != os.path.abspath(BINDER_DATA_FILE):
                try:
                    with open(cand, "r", encoding="utf-8") as f:
                        content = json.load(f)
                    if isinstance(content, dict) and len(content) > 0:
                        shutil.copy2(cand, BINDER_DATA_FILE)
                        print(f"[Storage] binder_data.json migrado desde {cand}")
                        migrated = True
                        break
                except Exception:
                    pass
        if not migrated:
            try:
                with open(BINDER_DATA_FILE, "w", encoding="utf-8") as f:
                    json.dump({}, f, indent=4)
            except Exception as e:
                print(f"[Storage] Error inicializando binder_data.json: {e}")

    # 3. Configuración (settings.json)
    if not os.path.exists(SETTINGS_FILE):
        legacy_settings_candidates = [
            os.path.join(EXE_DIR, "assets", "settings.json"),
            os.path.join(ASSETS_DIR, "settings.json"),
        ]
        for cand in legacy_settings_candidates:
            if cand and os.path.exists(cand) and os.path.abspath(cand) != os.path.abspath(SETTINGS_FILE):
                try:
                    shutil.copy2(cand, SETTINGS_FILE)
                    break
                except Exception:
                    pass


ensure_user_data_initialized()
