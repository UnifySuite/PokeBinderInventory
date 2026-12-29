"""Vista principal de configuración y ajustes de PokeBinder."""

import hashlib
import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSlider, QComboBox, QSizePolicy, QFrame, QApplication, QMessageBox,
    QDialog, QListWidget, QListWidgetItem, QGridLayout, QLineEdit, QFileDialog,
    QScrollArea, QListView
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QPixmap, QPainter, QPainterPath, QColor, QIcon, QPalette

from MyQtApp.config import (
    STYLE_FILE, STYLE_DARK_FILE, load_settings, save_settings,
    DEFAULT_SETTINGS, OPTIONAL_CARD_LANGUAGES, get_enabled_optional_card_languages,
    SUPPORTED_CURRENCIES, get_available_music_tracks, MUSIC_TRACK_NAMES,
    PROJECT_ROOT, BUNDLE_DIR, EXE_DIR, ICONS_DIR, PERFIL_DIR
)
from MyQtApp.i18n import t, language_manager
from MyQtApp.app.backup import create_database_backup, list_backups, restore_database_backup
from MyQtApp.session import SessionLocal
from MyQtApp.models import Usuarios
from MyQtApp.ui.ajustes.ui_helpers import (
    PRESET_AVATARS,
    resolve_avatar_path,
    _get_circular_avatar,
    _make_divider,
    _make_section_card,
    _make_setting_row,
    _style_settings_combobox,
    _make_slider_row,
)
from MyQtApp.ui.ajustes.account_dialogs import (
    AvatarPickerDialog,
    EditUsernameDialog,
    PasswordConfigDialog,
    DeleteAccountDialog,
)
from MyQtApp.ui.ajustes.system_dialogs import (
    RestoreBackupDialog,
    PokeBinderInfoDialog,
)


class AjustesWidget(QWidget):
    """Pantalla de ajustes (UI, lógica de temas, y señales de cambio de estado)."""

    music_volume_changed = pyqtSignal(int)
    sound_volume_changed = pyqtSignal(int)
    music_track_changed = pyqtSignal(int)
    animations_toggled = pyqtSignal(bool)
    theme_toggled = pyqtSignal(bool)
    card_size_changed = pyqtSignal(str)
    screen_mode_changed = pyqtSignal(str)
    currency_changed = pyqtSignal(str)
    logout_requested = pyqtSignal()
    username_changed = pyqtSignal(str)

    def __init__(self, usuario=None, parent=None):
        super().__init__(parent)
        self.setObjectName("ajustes_root")
        self.usuario = usuario
        self.settings = load_settings()
        self.user_avatar_path = None
        self.user_has_password = False

        self._load_user_profile_data()

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        # Contenedor central acotado (max 1080 px) para que en pantallas grandes
        # el encabezado, la grilla Bento de 2 columnas y el pie queden siempre proporcionados
        shell_row = QHBoxLayout()
        shell_row.setContentsMargins(0, 0, 0, 0)
        shell_row.addStretch(1)

        content_shell = QWidget()
        content_shell.setMaximumWidth(1220)
        content_shell.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        content_shell.setStyleSheet("background: transparent;")
        shell_layout = QVBoxLayout(content_shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(14)

        shell_row.addWidget(content_shell, stretch=10)
        shell_row.addStretch(1)
        root.addLayout(shell_row, stretch=1)

        # ───── Título + Botón "Información de PokeBinder" ──────────────────────
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        self.title_lbl = QLabel(f"⚙️  {t('Ajustes')}")
        self.title_lbl.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet("color: #a3364a;")
        title_row.addWidget(self.title_lbl)
        title_row.addStretch()

        self.btn_info_app = QPushButton(t("Información de PokeBinder"))
        self.btn_info_app.setFixedHeight(34)
        self.btn_info_app.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_info_app.setStyleSheet("""
            QPushButton {
                background-color: #ffffff;
                color: #a3364a;
                font-size: 12px;
                font-weight: 700;
                border: 1.5px solid #f29ca4;
                border-radius: 10px;
                padding: 4px 16px;
            }
            QPushButton:hover {
                background-color: #f7a8b8;
                color: #ffffff;
                border-color: #f56b7b;
            }
        """)
        self.btn_info_app.clicked.connect(self.abrir_info_pokebinder)
        title_row.addWidget(self.btn_info_app)
        shell_layout.addLayout(title_row)

        # Contenedor desplazable para mantener márgenes y evitar recortes en pantallas pequeñas
        cards_scroll = QScrollArea()
        cards_scroll.setWidgetResizable(True)
        cards_scroll.setFrameShape(QFrame.Shape.NoFrame)
        cards_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        cards_scroll.setStyleSheet("""
            QScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 8px;
                margin: 2px 0px 2px 0px;
            }
            QScrollBar::handle:vertical {
                background: rgba(242, 156, 164, 0.65);
                border-radius: 4px;
                min-height: 28px;
            }
            QScrollBar::handle:vertical:hover {
                background: rgba(226, 91, 112, 0.85);
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        cards_container = QWidget()
        cards_container.setStyleSheet("background: transparent;")
        cards_layout = QVBoxLayout(cards_container)
        cards_layout.setContentsMargins(2, 2, 8, 8)
        cards_layout.setSpacing(14)

        bento_grid = QGridLayout()
        bento_grid.setContentsMargins(0, 0, 0, 0)
        bento_grid.setHorizontalSpacing(14)
        bento_grid.setVerticalSpacing(14)
        bento_grid.setColumnStretch(0, 1)
        bento_grid.setColumnStretch(1, 1)

        # ───── Sección 0: Perfil de Usuario ────────────────────────────────────
        if self.usuario:
            prof_card, prof_layout, self.lbl_sec_perfil = _make_section_card(t("Perfil de Usuario"), "👤")

            prof_row = QHBoxLayout()
            prof_row.setSpacing(16)

            # Avatar preview widget
            self.avatar_preview_lbl = QLabel()
            self.avatar_preview_lbl.setFixedSize(56, 56)
            self._update_avatar_preview()
            prof_row.addWidget(self.avatar_preview_lbl)

            # User details & actions
            info_layout = QVBoxLayout()
            info_layout.setSpacing(4)

            self.user_name_lbl = QLabel(f"<b>{self.usuario}</b>")
            self.user_name_lbl.setFont(QFont("Segoe UI", 11))
            self.user_name_lbl.setStyleSheet("color: #5a2a3a; border: none; background: transparent;")
            info_layout.addWidget(self.user_name_lbl)

            btn_sub_layout = QHBoxLayout()
            btn_sub_layout.setSpacing(10)

            self.btn_change_avatar = QPushButton(f"✨  {t('Cambiar Avatar')}")
            self.btn_change_avatar.setProperty("class", "pill")
            self.btn_change_avatar.setFixedHeight(30)
            self.btn_change_avatar.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_change_avatar.clicked.connect(self._open_avatar_picker)
            btn_sub_layout.addWidget(self.btn_change_avatar)

            self.btn_change_name = QPushButton(f"✏️  {t('Cambiar Nombre')}")
            self.btn_change_name.setProperty("class", "pill")
            self.btn_change_name.setFixedHeight(30)
            self.btn_change_name.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_change_name.clicked.connect(self._open_username_config)
            btn_sub_layout.addWidget(self.btn_change_name)

            self.btn_change_pwd = QPushButton()
            self._refresh_pwd_btn_text()
            self.btn_change_pwd.setProperty("class", "pill")
            self.btn_change_pwd.setFixedHeight(30)
            self.btn_change_pwd.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_change_pwd.clicked.connect(self._open_password_config)
            btn_sub_layout.addWidget(self.btn_change_pwd)

            self.btn_delete_acc = QPushButton(f"🗑️  {t('Eliminar Cuenta')}")
            self.btn_delete_acc.setProperty("class", "pill")
            self.btn_delete_acc.setStyleSheet("""
                QPushButton {
                    background-color: #fee2e2;
                    color: #dc2626;
                    border: 1.5px solid #fca5a5;
                    font-weight: 600;
                }
                QPushButton:hover {
                    background-color: #fecaca;
                    border-color: #ef4444;
                }
            """)
            self.btn_delete_acc.setFixedHeight(30)
            self.btn_delete_acc.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_delete_acc.clicked.connect(self._open_delete_account)
            btn_sub_layout.addWidget(self.btn_delete_acc)

            btn_sub_layout.addStretch()
            info_layout.addLayout(btn_sub_layout)

            prof_row.addLayout(info_layout)
            prof_card.layout().addLayout(prof_row)
            cards_layout.addWidget(prof_card)
        else:
            self.lbl_sec_perfil = None

        # ───── Sección 1: Audio ────────────────────────────────────────────────
        audio_card, audio_layout, self.lbl_sec_audio = _make_section_card(t("Audio"), "🎵")

        row_musica, self.slider_musica, self.lbl_musica = _make_slider_row(
            t("Música de fondo"), "🎶", self.settings["volumen_musica"], self.on_music_volume
        )
        row_sonido, self.slider_sonido, self.lbl_sonido = _make_slider_row(
            t("Efectos de sonido"), "🔊", self.settings["volumen_sonido"], self.on_sound_volume
        )
        audio_layout.addLayout(row_musica)
        audio_layout.addLayout(row_sonido)

        # Fila: Pista musical (botones circulares en grilla compacta de 6 por fila para no desbordar)
        track_row = QHBoxLayout()
        track_row.setSpacing(10)
        self.lbl_track = QLabel(t("Pista de música"))
        self.lbl_track.setFont(QFont("Segoe UI", 10))
        self.lbl_track.setStyleSheet("color: #5a2a3a; border: none; background: transparent;")
        self.lbl_track.setFixedWidth(130)
        self.lbl_track.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        track_row.addWidget(self.lbl_track)

        CIRCLE_BASE = """
            QPushButton {
                background-color: #fff0f3;
                color: #b05060;
                border: 2px solid #f29ca4;
                border-radius: 16px;
                padding: 0px;
                min-width: 32px;
                max-width: 32px;
                min-height: 32px;
                max-height: 32px;
                font-size: 10pt;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #fad8de;
                border-color: #e25b70;
            }
        """
        CIRCLE_ACTIVE = """
            QPushButton {
                background-color: #e25b70;
                color: white;
                border: 2px solid #c94358;
                border-radius: 16px;
                padding: 0px;
                min-width: 32px;
                max-width: 32px;
                min-height: 32px;
                max-height: 32px;
                font-size: 10pt;
                font-weight: bold;
            }
        """
        tracks_grid_widget = QWidget()
        tracks_grid_widget.setStyleSheet("background: transparent;")
        tracks_grid = QGridLayout(tracks_grid_widget)
        tracks_grid.setContentsMargins(0, 0, 0, 0)
        tracks_grid.setHorizontalSpacing(8)
        tracks_grid.setVerticalSpacing(8)

        self._track_btns = []
        current_track = self.settings.get("pista_musica", 1)
        available_tracks = get_available_music_tracks()
        cols_tracks = 6
        for idx_t, i in enumerate(available_tracks):
            btn = QPushButton(str(i))
            btn.setFixedSize(32, 32)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            track_name = MUSIC_TRACK_NAMES.get(i)
            if track_name:
                btn.setToolTip(f"Pista {i}: {track_name}")
            else:
                btn.setToolTip(f"Pista {i}")
            btn.setStyleSheet(CIRCLE_ACTIVE if i == current_track else CIRCLE_BASE)
            btn.setProperty("track_num", i)
            btn.clicked.connect(lambda checked=False, n=i: self.select_music_track(n))
            tracks_grid.addWidget(btn, idx_t // cols_tracks, idx_t % cols_tracks)
            self._track_btns.append(btn)

        self._circle_base_style = CIRCLE_BASE
        self._circle_active_style = CIRCLE_ACTIVE
        track_row.addWidget(tracks_grid_widget)
        track_row.addStretch()
        track_row.setContentsMargins(0, 2, 0, 4)
        audio_layout.addLayout(track_row)
        audio_layout.addStretch()
        audio_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # ───── Sección 2: Apariencia y Pantalla ────────────────────────────────
        ap_card, ap_layout, self.lbl_sec_apariencia = _make_section_card(t("Apariencia"), "🎨")

        # Fila: Tema
        self.btn_tema = QPushButton(t("Tema Oscuro") if self.settings["tema_oscuro"] else t("Tema Claro"))
        self.btn_tema.setProperty("class", "pill")
        self.btn_tema.setFixedHeight(34)
        self.btn_tema.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tema.clicked.connect(self.toggle_theme)
        row_tema, self.lbl_tema = _make_setting_row(t("Tema de color"), self.btn_tema, label_width=130)
        ap_layout.addLayout(row_tema)

        # Fila: Modo de Pantalla (Ventana | Sin bordes | Pantalla completa)
        screen_seg = QWidget()
        screen_seg.setStyleSheet("background: transparent;")
        screen_seg_lay = QHBoxLayout(screen_seg)
        screen_seg_lay.setContentsMargins(0, 0, 0, 0)
        screen_seg_lay.setSpacing(6)

        self._screen_mode_base_style = """
            QPushButton {
                background-color: #fff0f3;
                color: #5a2a3a;
                border: 1.5px solid #f29ca4;
                border-radius: 8px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #fad8de;
                border-color: #e25b70;
            }
        """
        self._screen_mode_active_style = """
            QPushButton {
                background-color: #e25b70;
                color: #ffffff;
                border: 1.5px solid #c94358;
                border-radius: 8px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 800;
            }
        """

        self._screen_mode_btns: dict[str, QPushButton] = {}
        current_screen_mode = str(self.settings.get("modo_pantalla", "ventana") or "ventana").lower()
        for mode_key, mode_label in (
            ("ventana", "Ventana"),
            ("sin_bordes", "Sin bordes"),
            ("pantalla_completa", "Pantalla completa"),
        ):
            mbtn = QPushButton(t(mode_label))
            mbtn.setFixedHeight(32)
            mbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            mbtn.setStyleSheet(
                self._screen_mode_active_style
                if mode_key == current_screen_mode
                else self._screen_mode_base_style
            )
            mbtn.clicked.connect(lambda checked=False, mk=mode_key: self.select_screen_mode(mk))
            screen_seg_lay.addWidget(mbtn, 1)
            self._screen_mode_btns[mode_key] = mbtn

        row_screen, self.lbl_modo_pantalla = _make_setting_row(t("Pantalla"), screen_seg, label_width=130)
        ap_layout.addLayout(row_screen)

        # Fila: Tamaño de cartas
        tam_cart_val = self.settings.get("tamano_cartas", "Normal")
        self.btn_tamcart = QPushButton(t(tam_cart_val))
        self.btn_tamcart.setProperty("class", "pill")
        self.btn_tamcart.setFixedHeight(34)
        self.btn_tamcart.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tamcart.clicked.connect(self.toggle_card_size)
        row_tamcart, self.lbl_tamcart = _make_setting_row(t("Tamaño de cartas"), self.btn_tamcart, label_width=130)
        ap_layout.addLayout(row_tamcart)

        # Fila: Tamaño de fuente con slider
        row_font, self.font_slider, self.lbl_fuente = _make_slider_row(
            t("Tamaño de fuente"), "🔡", self.settings["tamano_fuente"], self.on_font_size_changed
        )
        self.font_slider.setRange(8, 30)
        self.font_slider.setValue(self.settings["tamano_fuente"])
        ap_layout.addLayout(row_font)
        ap_layout.addStretch()
        ap_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        bento_grid.addWidget(ap_card, 0, 0)
        bento_grid.addWidget(audio_card, 0, 1)

        # ───── Sección 3: Sistema ──────────────────────────────────────────────
        sys_card, sys_layout, self.lbl_sec_sistema = _make_section_card(t("Sistema"), "🖥️")

        # Fila: Animaciones
        encendido = self.settings["animaciones"]
        self.btn_anim_si = QPushButton(t("SI") if encendido else t("NO"))
        self.btn_anim_si.setProperty("class", "pill selected" if encendido else "pill")
        self.btn_anim_si.setFixedHeight(34)
        self.btn_anim_si.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_anim_si.clicked.connect(self.toggle_animations)
        row_anim, self.lbl_anim = _make_setting_row(t("Animaciones UI"), self.btn_anim_si)
        sys_layout.addLayout(row_anim)

        # Fila: Ritmo de Animaciones (Etapa 1)
        self.combo_anim_speed = QComboBox()
        self.combo_anim_speed.addItem(f"{t('Rápido')} (1.5x)", "Rápido")
        self.combo_anim_speed.addItem(f"{t('Equilibrado')} (1.0x)", "Equilibrado")
        self.combo_anim_speed.addItem(f"{t('Cinematográfico')} (0.7x)", "Cinematográfico")
        cur_speed = self.settings.get("velocidad_animaciones", "Equilibrado")
        idx_speed = self.combo_anim_speed.findData(cur_speed)
        if idx_speed >= 0:
            self.combo_anim_speed.setCurrentIndex(idx_speed)
        self.combo_anim_speed.setFixedHeight(34)
        self.combo_anim_speed.setEnabled(encendido)
        _style_settings_combobox(self.combo_anim_speed)
        self.combo_anim_speed.currentIndexChanged.connect(self.on_anim_speed_changed)
        row_anim_speed, self.lbl_anim_speed = _make_setting_row(t("Ritmo de Animaciones"), self.combo_anim_speed)
        sys_layout.addLayout(row_anim_speed)

        # Fila: Idioma
        self.combo_lang = QComboBox()
        self.combo_lang.addItems(["Español", "English", "日本語", "Français", "Português"])
        current_lang = self.settings.get("idioma", "Español")
        self.combo_lang.setCurrentText(current_lang)
        self.combo_lang.setFixedHeight(34)
        _style_settings_combobox(self.combo_lang)
        self.combo_lang.currentIndexChanged.connect(self.on_language_changed)
        row_lang, self.lbl_idioma = _make_setting_row(t("Idioma"), self.combo_lang)
        sys_layout.addLayout(row_lang)

        # Fila: Idiomas de cartas opcionales (Francés / Portugués)
        opt_langs_wrap = QWidget()
        opt_langs_lay = QHBoxLayout(opt_langs_wrap)
        opt_langs_lay.setContentsMargins(0, 0, 0, 0)
        opt_langs_lay.setSpacing(6)
        enabled_opt_langs = set(get_enabled_optional_card_languages(self.settings))
        self._opt_card_lang_btns: dict[str, QPushButton] = {}
        for lang_code, lang_label in (("fr", "🇫🇷 Français"), ("pt", "🇵🇹 Português")):
            is_on = lang_code in enabled_opt_langs
            btn_opt = QPushButton(lang_label)
            btn_opt.setProperty("class", "pill selected" if is_on else "pill")
            btn_opt.setFixedHeight(32)
            btn_opt.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_opt.setToolTip(t("Activa idiomas opcionales en Buscar (se descargan bajo demanda)"))
            btn_opt.clicked.connect(lambda checked=False, lc=lang_code: self.toggle_optional_card_language(lc))
            opt_langs_lay.addWidget(btn_opt, 1)
            self._opt_card_lang_btns[lang_code] = btn_opt
        row_opt_langs, self.lbl_opt_card_langs = _make_setting_row(t("Idiomas de cartas"), opt_langs_wrap)
        sys_layout.addLayout(row_opt_langs)

        # Fila: Moneda (Issue #66)
        self.combo_moneda = QComboBox()
        for code, info in SUPPORTED_CURRENCIES.items():
            self.combo_moneda.addItem(info["name"], code)
        current_currency = str(self.settings.get("moneda", "USD") or "USD").upper()
        idx_curr = self.combo_moneda.findData(current_currency)
        if idx_curr >= 0:
            self.combo_moneda.setCurrentIndex(idx_curr)
        self.combo_moneda.setFixedHeight(34)
        _style_settings_combobox(self.combo_moneda)
        self.combo_moneda.currentIndexChanged.connect(self.on_currency_changed)
        row_moneda, self.lbl_moneda = _make_setting_row(t("Moneda"), self.combo_moneda)
        sys_layout.addLayout(row_moneda)

        # Fila: API Key opcional de TCGMatch
        tcgm_wrap = QWidget()
        tcgm_lay = QHBoxLayout(tcgm_wrap)
        tcgm_lay.setContentsMargins(0, 0, 0, 0)
        tcgm_lay.setSpacing(6)
        self.txt_tcgmatch_key = QLineEdit()
        self.txt_tcgmatch_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_tcgmatch_key.setPlaceholderText(t("Opcional (developers.tcgmatch.cl/cuenta)"))
        self.txt_tcgmatch_key.setText(str(self.settings.get("tcgmatch_api_key", "") or ""))
        self.txt_tcgmatch_key.setFixedHeight(32)
        self.txt_tcgmatch_key.setMinimumWidth(140)
        self.txt_tcgmatch_key.setStyleSheet("""
            QLineEdit {
                border: 1.5px solid #f29ca4;
                border-radius: 6px;
                padding: 2px 8px;
                font-size: 10pt;
            }
        """)
        self.txt_tcgmatch_key.textChanged.connect(self._on_tcgmatch_key_changed)

        self.btn_toggle_tcgm_key = QPushButton(t("Ver"))
        self.btn_toggle_tcgm_key.setProperty("class", "pill")
        self.btn_toggle_tcgm_key.setFixedHeight(32)
        self.btn_toggle_tcgm_key.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_tcgm_key.setCheckable(True)
        self.btn_toggle_tcgm_key.toggled.connect(self._toggle_tcgmatch_key_visibility)

        tcgm_lay.addWidget(self.txt_tcgmatch_key, 1)
        tcgm_lay.addWidget(self.btn_toggle_tcgm_key)
        row_tcgm, self.lbl_tcgmatch_key = _make_setting_row(t("API Key TCGMatch"), tcgm_wrap)
        sys_layout.addLayout(row_tcgm)
        sys_layout.addStretch()
        sys_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # ───── Sección 4: Base de Datos y Respaldos ───────────────────────────
        db_card, db_layout, self.lbl_sec_db = _make_section_card(t("Base de Datos y Respaldos"), "🗄️")

        lbl_db_hint = QLabel(
            t("Exporta o restaura tu colección, carpetas, binders, mazos y ajustes en un archivo .zip portable.")
        )
        lbl_db_hint.setWordWrap(True)
        lbl_db_hint.setStyleSheet("color: #7c4d5b; font-size: 11px; border: none; background: transparent;")
        db_layout.addWidget(lbl_db_hint)

        btn_backup_layout = QVBoxLayout()
        btn_backup_layout.setSpacing(10)

        self.btn_export_portable = QPushButton(f"📤  {t('Exportar datos')}")
        self.btn_export_portable.setProperty("class", "pill")
        self.btn_export_portable.setFixedHeight(38)
        self.btn_export_portable.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_portable.clicked.connect(self.exportar_datos_portables)

        self.btn_import_portable = QPushButton(f"📥  {t('Importar copia de seguridad')}")
        self.btn_import_portable.setProperty("class", "pill")
        self.btn_import_portable.setFixedHeight(38)
        self.btn_import_portable.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_import_portable.clicked.connect(self.importar_copia_portable)

        btn_backup_layout.addWidget(self.btn_export_portable)
        btn_backup_layout.addWidget(self.btn_import_portable)

        db_layout.addLayout(btn_backup_layout)
        db_layout.addStretch()
        db_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        bento_grid.addWidget(sys_card, 1, 0)
        bento_grid.addWidget(db_card, 1, 1)
        cards_layout.addLayout(bento_grid)
        cards_layout.addStretch()

        cards_scroll.setWidget(cards_container)
        shell_layout.addWidget(cards_scroll, stretch=1)

        # ───── Footer: Acciones ────────────────────────────────────────────────
        footer = QHBoxLayout()
        footer.setSpacing(10)

        self.btn_logout = QPushButton(f"🚪 {t('Cerrar sesión')}")
        self.btn_logout.setProperty("class", "pill logout_btn")
        self.btn_logout.setFixedHeight(36)
        self.btn_logout.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_logout.setStyleSheet("""
            QPushButton {
                background-color: #fee2e2;
                color: #b91c1c;
                border: 1.5px solid #fca5a5;
                border-radius: 10px;
                padding: 4px 16px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #dc2626;
                color: #ffffff;
                border-color: #b91c1c;
            }
        """)
        self.btn_logout.clicked.connect(self.logout_requested.emit)

        footer.addWidget(self.btn_logout)
        footer.addStretch()

        self.btn_rest = QPushButton(f"↩️ {t('Restaurar valores')}")
        self.btn_save = QPushButton(f"💾 {t('Guardar')}")
        for b in (self.btn_rest, self.btn_save):
            b.setProperty("class", "pill")
            b.setFixedHeight(36)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            footer.addWidget(b)

        self.btn_rest.clicked.connect(self.restaurar_valores)
        self.btn_save.clicked.connect(self.guardar_valores)

        shell_layout.addLayout(footer)
        self.setMinimumWidth(620)

        # Conectar a los cambios de idioma para retraducir dinámicamente esta pantalla
        language_manager.language_changed.connect(self.retranslate_ui)

    def _load_user_profile_data(self):
        if not self.usuario:
            return
        db = SessionLocal()
        try:
            user = db.query(Usuarios).filter(Usuarios.nombre == self.usuario).first()
            if user:
                self.user_avatar_path = user.avatar
                self.user_has_password = bool(user.password_hash)
        except Exception:
            pass
        finally:
            db.close()

    def _update_avatar_preview(self):
        if hasattr(self, 'avatar_preview_lbl') and self.avatar_preview_lbl:
            pix = _get_circular_avatar(self.user_avatar_path, size=56)
            self.avatar_preview_lbl.setPixmap(pix)

    def _refresh_pwd_btn_text(self):
        if hasattr(self, 'btn_change_pwd') and self.btn_change_pwd:
            if self.user_has_password:
                self.btn_change_pwd.setText(f"🔑  {t('Cambiar/Quitar Contraseña')}")
            else:
                self.btn_change_pwd.setText(f"🔒  {t('Añadir Contraseña')}")

    def _open_avatar_picker(self):
        dlg = AvatarPickerDialog(current_avatar=self.user_avatar_path, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_avatar = dlg.selected_path
            db = SessionLocal()
            try:
                user = db.query(Usuarios).filter(Usuarios.nombre == self.usuario).first()
                if user:
                    user.avatar = new_avatar
                    db.commit()
                    self.user_avatar_path = new_avatar
                    self._update_avatar_preview()
                    from MyQtApp.ui.toast import show_toast
                    show_toast(t("Tu nuevo avatar ha sido guardado exitosamente."), "success", 2600)
            except Exception as e:
                db.rollback()
                QMessageBox.critical(self, "Error", f"Error al guardar el avatar: {e}")
            finally:
                db.close()

    def _open_password_config(self):
        dlg = PasswordConfigDialog(username=self.usuario, has_password=self.user_has_password, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._load_user_profile_data()
            self._refresh_pwd_btn_text()

    def _open_username_config(self):
        dlg = EditUsernameDialog(username=self.usuario, has_password=self.user_has_password, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.new_username:
            old_name = self.usuario
            self.usuario = dlg.new_username
            self.user_name_lbl.setText(f"<b>{self.usuario}</b>")
            self._load_user_profile_data()
            self.username_changed.emit(self.usuario)

    def _open_delete_account(self):
        dlg = DeleteAccountDialog(username=self.usuario, has_password=self.user_has_password, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.account_deleted:
            self.logout_requested.emit()

    def retranslate_ui(self):
        self.title_lbl.setText(f"⚙️  {t('Ajustes')}")
        if hasattr(self, 'lbl_sec_perfil') and self.lbl_sec_perfil:
            self.lbl_sec_perfil.setText(f"  👤  {t('Perfil de Usuario')}")
        if hasattr(self, 'btn_change_avatar') and self.btn_change_avatar:
            self.btn_change_avatar.setText(f"✨  {t('Cambiar Avatar')}")
        if hasattr(self, 'btn_change_name') and self.btn_change_name:
            self.btn_change_name.setText(f"✏️  {t('Cambiar Nombre')}")
        if hasattr(self, 'btn_delete_acc') and self.btn_delete_acc:
            self.btn_delete_acc.setText(f"🗑️  {t('Eliminar Cuenta')}")
        self._refresh_pwd_btn_text()
        if self.lbl_sec_audio:
            self.lbl_sec_audio.setText(f"  🎵  {t('Audio')}")
        self.lbl_musica.setText(t("Música de fondo"))
        self.lbl_sonido.setText(t("Efectos de sonido"))
        self.lbl_track.setText(t("Pista de música"))

        if self.lbl_sec_apariencia:
            self.lbl_sec_apariencia.setText(f"  🎨  {t('Apariencia')}")
        self.lbl_tema.setText(t("Tema de color"))
        self.lbl_tamcart.setText(t("Tamaño de cartas"))
        self.lbl_fuente.setText(t("Tamaño de fuente"))

        if self.lbl_sec_sistema:
            self.lbl_sec_sistema.setText(f"  🖥️  {t('Sistema')}")
        self.lbl_anim.setText(t("Animaciones UI"))
        if hasattr(self, "lbl_anim_speed") and self.lbl_anim_speed:
            self.lbl_anim_speed.setText(t("Ritmo de Animaciones"))
        self.lbl_idioma.setText(t("Idioma"))
        if hasattr(self, "lbl_opt_card_langs") and self.lbl_opt_card_langs:
            self.lbl_opt_card_langs.setText(t("Idiomas de cartas"))
        if hasattr(self, "_opt_card_lang_btns"):
            tip_txt = t("Activa idiomas opcionales en Buscar (se descargan bajo demanda)")
            for b in self._opt_card_lang_btns.values():
                b.setToolTip(tip_txt)
        if hasattr(self, "lbl_moneda") and self.lbl_moneda:
            self.lbl_moneda.setText(t("Moneda"))
        if hasattr(self, "lbl_tcgmatch_key") and self.lbl_tcgmatch_key:
            self.lbl_tcgmatch_key.setText(t("API Key TCGMatch"))
        if hasattr(self, "txt_tcgmatch_key") and self.txt_tcgmatch_key:
            self.txt_tcgmatch_key.setPlaceholderText(t("Opcional (developers.tcgmatch.cl/cuenta)"))
        if hasattr(self, "btn_toggle_tcgm_key") and self.btn_toggle_tcgm_key:
            self.btn_toggle_tcgm_key.setText(t("Ocultar") if self.btn_toggle_tcgm_key.isChecked() else t("Ver"))

        if hasattr(self, 'lbl_sec_db') and self.lbl_sec_db:
            self.lbl_sec_db.setText(f"  🗄️  {t('Base de Datos y Respaldos')}")
        if hasattr(self, 'btn_export_portable') and self.btn_export_portable:
            self.btn_export_portable.setText(f"📤 {t('Exportar datos')}")
        if hasattr(self, 'btn_import_portable') and self.btn_import_portable:
            self.btn_import_portable.setText(f"📥 {t('Importar copia de seguridad')}")

        es_oscuro = self.settings.get("tema_oscuro", False)
        self.btn_tema.setText(t("Tema Oscuro") if es_oscuro else t("Tema Claro"))

        tam_cart_val = self.settings.get("tamano_cartas", "Normal")
        self.btn_tamcart.setText(t(tam_cart_val))

        encendido = self.settings.get("animaciones", True)
        self.btn_anim_si.setText(t("SI") if encendido else t("NO"))

        self.btn_logout.setText(t("Cerrar sesión"))
        self.btn_rest.setText(f"↩️ {t('Restaurar valores')}")
        self.btn_save.setText(f"💾 {t('Guardar')}")

    def crear_respaldo_manual(self):
        path = create_database_backup(tag="manual")
        if path:
            QMessageBox.information(
                self,
                t("Respaldo Creado"),
                f"{t('Copia de seguridad guardada con éxito en:')}\n{path}"
            )
        else:
            QMessageBox.critical(
                self,
                "Error",
                t("No se pudo crear la copia de seguridad de la base de datos.")
            )

    def restaurar_respaldo_manual(self):
        dlg = RestoreBackupDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_backup:
            if restore_database_backup(dlg.selected_backup):
                QMessageBox.information(
                    self,
                    t("Restauración Completada"),
                    t("La base de datos de perfiles ha sido restaurada con éxito. Por favor, reinicia la aplicación para refrescar todos los datos.")
                )
            else:
                QMessageBox.critical(
                    self,
                    "Error",
                    t("Ocurrió un error al restaurar la base de datos.")
                )

    # ── Callbacks Instantáneos ─────────────────────────────────────────────────
    def on_music_volume(self, val):
        self.settings["volumen_musica"] = val
        save_settings(self.settings)
        self.music_volume_changed.emit(val)

    def on_sound_volume(self, val):
        self.settings["volumen_sonido"] = val
        save_settings(self.settings)
        self.sound_volume_changed.emit(val)

    def on_music_track(self, val):
        self.settings["pista_musica"] = val
        save_settings(self.settings)
        self.music_track_changed.emit(val)

    def select_music_track(self, track_num: int):
        """Selecciona la pista musical y actualiza visualmente los botones circulares."""
        self.settings["pista_musica"] = track_num
        save_settings(self.settings)
        for btn in self._track_btns:
            n = btn.property("track_num")
            btn.setStyleSheet(self._circle_active_style if n == track_num else self._circle_base_style)
        self.music_track_changed.emit(track_num)

    def on_font_size_changed(self, val):
        self.settings["tamano_fuente"] = val
        save_settings(self.settings)
        app = QApplication.instance()
        if app:
            from MyQtApp.config import apply_global_style
            apply_global_style(app)

    def on_language_changed(self, index):
        selected_lang = self.combo_lang.currentText()
        language_manager.set_language(selected_lang)

    def _refresh_optional_card_lang_buttons(self):
        enabled = set(get_enabled_optional_card_languages(self.settings))
        for lc, btn in getattr(self, "_opt_card_lang_btns", {}).items():
            is_on = lc in enabled
            btn.setProperty("class", "pill selected" if is_on else "pill")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def toggle_optional_card_language(self, lang_code: str):
        if lang_code not in OPTIONAL_CARD_LANGUAGES:
            return
        current = set(get_enabled_optional_card_languages(self.settings))
        if lang_code in current:
            current.remove(lang_code)
        else:
            current.add(lang_code)
        ordered = [lc for lc in OPTIONAL_CARD_LANGUAGES if lc in current]
        self.settings["idiomas_cartas_opcionales"] = ordered
        save_settings(self.settings)
        self._refresh_optional_card_lang_buttons()
        language_manager.card_languages_changed.emit(ordered)

    def on_currency_changed(self, _index):
        code = self.combo_moneda.currentData()
        if code and code in SUPPORTED_CURRENCIES:
            self.settings["moneda"] = code
            save_settings(self.settings)
            self.currency_changed.emit(code)

    def _on_tcgmatch_key_changed(self, text: str):
        self.settings["tcgmatch_api_key"] = str(text or "").strip()
        save_settings(self.settings)

    def _toggle_tcgmatch_key_visibility(self, checked: bool):
        if hasattr(self, "txt_tcgmatch_key"):
            self.txt_tcgmatch_key.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        if hasattr(self, "btn_toggle_tcgm_key"):
            self.btn_toggle_tcgm_key.setText(t("Ocultar") if checked else t("Ver"))

    def toggle_card_size(self):
        sizes = ["Pequeño", "Normal", "Grande"]
        current = self.settings.get("tamano_cartas", "Normal")
        try:
            next_idx = (sizes.index(current) + 1) % len(sizes)
        except ValueError:
            next_idx = 1
        next_size = sizes[next_idx]
        self.settings["tamano_cartas"] = next_size
        self.btn_tamcart.setText(t(next_size))
        save_settings(self.settings)
        self.card_size_changed.emit(next_size)

    def toggle_animations(self):
        self.settings["animaciones"] = not self.settings["animaciones"]
        encendido = self.settings["animaciones"]
        self.btn_anim_si.setText(t("SI") if encendido else t("NO"))
        self.btn_anim_si.setProperty("class", "pill selected" if encendido else "pill")
        self.btn_anim_si.style().unpolish(self.btn_anim_si)
        self.btn_anim_si.style().polish(self.btn_anim_si)
        if hasattr(self, "combo_anim_speed"):
            self.combo_anim_speed.setEnabled(encendido)
        save_settings(self.settings)
        self.animations_toggled.emit(encendido)

    def on_anim_speed_changed(self, _index):
        val = self.combo_anim_speed.currentData()
        if val:
            self.settings["velocidad_animaciones"] = val
            save_settings(self.settings)

    def toggle_theme(self):
        app = QApplication.instance()
        if not app:
            return
        self.settings["tema_oscuro"] = not self.settings["tema_oscuro"]
        es_oscuro = self.settings["tema_oscuro"]
        self.btn_tema.setText(t("Tema Oscuro") if es_oscuro else t("Tema Claro"))
        save_settings(self.settings)
        from MyQtApp.config import apply_global_style
        apply_global_style(app)
        self.theme_toggled.emit(es_oscuro)

    # ── Persistencia ──────────────────────────────────────────────────────────
    def restaurar_valores(self):
        self.settings = DEFAULT_SETTINGS.copy()
        save_settings(self.settings)

        for w in (self.slider_musica, self.slider_sonido, self.font_slider, self.combo_lang):
            w.blockSignals(True)

        self.slider_musica.setValue(self.settings["volumen_musica"])
        self.slider_sonido.setValue(self.settings["volumen_sonido"])
        self.font_slider.setValue(self.settings["tamano_fuente"])
        self.combo_lang.setCurrentText(self.settings["idioma"])
        language_manager.set_language(self.settings["idioma"])
        self._refresh_optional_card_lang_buttons()
        language_manager.card_languages_changed.emit(get_enabled_optional_card_languages(self.settings))
        self.btn_tamcart.setText(t(self.settings["tamano_cartas"]))

        # Actualizar botones circulares de pista
        default_track = self.settings["pista_musica"]
        for btn in self._track_btns:
            n = btn.property("track_num")
            btn.setStyleSheet(self._circle_active_style if n == default_track else self._circle_base_style)

        for w in (self.slider_musica, self.slider_sonido, self.font_slider, self.combo_lang):
            w.blockSignals(False)

        if hasattr(self, "txt_tcgmatch_key"):
            self.txt_tcgmatch_key.blockSignals(True)
            self.txt_tcgmatch_key.setText(str(self.settings.get("tcgmatch_api_key", "") or ""))
            self.txt_tcgmatch_key.blockSignals(False)

        self.btn_tema.setText(t("Tema Claro"))
        self.btn_anim_si.setText(t("SI"))
        self.btn_anim_si.setProperty("class", "pill selected")
        self.btn_anim_si.style().unpolish(self.btn_anim_si)
        self.btn_anim_si.style().polish(self.btn_anim_si)
        if hasattr(self, "combo_anim_speed"):
            self.combo_anim_speed.blockSignals(True)
            idx_sp = self.combo_anim_speed.findData(self.settings.get("velocidad_animaciones", "Equilibrado"))
            if idx_sp >= 0:
                self.combo_anim_speed.setCurrentIndex(idx_sp)
            self.combo_anim_speed.setEnabled(True)
            self.combo_anim_speed.blockSignals(False)

        if hasattr(self, "combo_moneda"):
            self.combo_moneda.blockSignals(True)
            idx_cur = self.combo_moneda.findData(self.settings.get("moneda", "USD"))
            if idx_cur >= 0:
                self.combo_moneda.setCurrentIndex(idx_cur)
            self.combo_moneda.blockSignals(False)

        if hasattr(self, "_screen_mode_btns"):
            def_mode = self.settings.get("modo_pantalla", "ventana")
            for mk, mbtn in self._screen_mode_btns.items():
                mbtn.setStyleSheet(
                    self._screen_mode_active_style if mk == def_mode else self._screen_mode_base_style
                )

        app = QApplication.instance()
        if app:
            from MyQtApp.config import apply_global_style
            apply_global_style(app)

        self.music_volume_changed.emit(self.settings["volumen_musica"])
        self.sound_volume_changed.emit(self.settings["volumen_sonido"])
        self.music_track_changed.emit(self.settings["pista_musica"])
        self.animations_toggled.emit(self.settings["animaciones"])
        self.theme_toggled.emit(self.settings["tema_oscuro"])
        self.card_size_changed.emit(self.settings["tamano_cartas"])
        self.screen_mode_changed.emit(self.settings.get("modo_pantalla", "ventana"))
        self.currency_changed.emit(self.settings.get("moneda", "USD"))
        self.retranslate_ui()

    def select_screen_mode(self, mode_key: str):
        """Aplica y guarda el modo de pantalla elegido ('ventana', 'sin_bordes', 'pantalla_completa')."""
        mode_norm = str(mode_key or "ventana").strip().lower()
        if mode_norm not in ("ventana", "sin_bordes", "pantalla_completa"):
            mode_norm = "ventana"
        self.settings["modo_pantalla"] = mode_norm
        save_settings(self.settings)
        for mk, mbtn in self._screen_mode_btns.items():
            mbtn.setStyleSheet(
                self._screen_mode_active_style if mk == mode_norm else self._screen_mode_base_style
            )
        self.screen_mode_changed.emit(mode_norm)

    def guardar_valores(self):
        save_settings(self.settings)
        from MyQtApp.ui.toast import show_toast
        show_toast(t("Ajustes Guardados"), "success", 2400)

    def abrir_info_pokebinder(self):
        """Abre la ventana informativa de PokeBinder (APIs, mercados, música y almacenamiento local)."""
        dlg = PokeBinderInfoDialog(self)
        dlg.exec()

    def exportar_datos_portables(self):
        """Exporta colección, carpetas, binders, mazos, portamazos 3D y ajustes a un archivo .zip portable."""
        if not self.usuario:
            QMessageBox.warning(self, t("Exportar datos"), "No hay una sesión de usuario activa.")
            return

        from datetime import datetime
        from MyQtApp.app.portable_backup import export_user_backup_zip

        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        default_name = os.path.join(
            os.path.expanduser("~/Desktop"),
            f"PokeBinder_Respaldo_{self.usuario}_{stamp}.zip",
        )
        zip_path, _ = QFileDialog.getSaveFileName(
            self,
            t("Exportar datos de PokeBinder"),
            default_name,
            "Copia de seguridad PokeBinder (*.zip)",
        )
        if not zip_path:
            return
        if not zip_path.lower().endswith(".zip"):
            zip_path += ".zip"

        try:
            counts = export_user_backup_zip(self.usuario, zip_path)
            QMessageBox.information(
                self,
                t("Exportación completada"),
                (
                    f"Tus datos fueron exportados correctamente en:\n{zip_path}\n\n"
                    f"• Cartas en colección: {counts['collection_cards']}\n"
                    f"• Carpetas de colección: {counts['collection_folders']}\n"
                    f"• Binders: {counts['binders']}\n"
                    f"• Mazos / Portamazos: {counts['decks']}\n\n"
                    "Puedes guardar este archivo en Google Drive, un pendrive o disco duro."
                ),
            )
        except Exception as e:
            QMessageBox.critical(self, t("Error al exportar"), f"No se pudo crear el archivo de respaldo:\n{e}")

    def importar_copia_portable(self):
        """Importa una copia de seguridad portable (.zip) en la sesión actual del usuario."""
        if not self.usuario:
            QMessageBox.warning(self, t("Importar copia de seguridad"), "No hay una sesión de usuario activa.")
            return

        from MyQtApp.app.portable_backup import import_user_backup_zip

        zip_path, _ = QFileDialog.getOpenFileName(
            self,
            t("Importar copia de seguridad de PokeBinder"),
            os.path.expanduser("~/Desktop"),
            "Copia de seguridad PokeBinder (*.zip)",
        )
        if not zip_path:
            return

        reply = QMessageBox.question(
            self,
            t("Confirmar importación"),
            (
                f"¿Deseas importar la copia de seguridad en la sesión actual ('{self.usuario}')?\n\n"
                "Se restaurarán tus cartas de colección, carpetas, binders, mazos y diseños de portamazos "
                "sin borrar el catálogo global."
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            from MyQtApp.app.portable_backup import refresh_main_window_after_import
            counts = import_user_backup_zip(self.usuario, zip_path)
            # Refrescar vistas principales en vivo en la ventana padre
            win = self.window()
            refresh_main_window_after_import(win)
            if win:
                for attr, method in (
                    ("inventario_widget", "actualizar_galeria"),
                    ("inventario_widget", "cargar_categorias_combo"),
                    ("binder_widget", "load_binder_data"),
                    ("binder_widget", "render_folders_grid"),
                    ("mazos_widget", "cargar_mazos"),
                ):
                    sub = getattr(win, attr, None)
                    if sub and hasattr(sub, method):
                        try:
                            getattr(sub, method)()
                        except Exception:
                            pass

            QMessageBox.information(
                self,
                t("Copia de seguridad importada"),
                (
                    f"Datos restaurados correctamente en tu cuenta '{self.usuario}':\n\n"
                    f"• Cartas agregadas a colección: {counts['collection_cards']}\n"
                    f"• Carpetas restauradas: {counts['collection_folders']}\n"
                    f"• Binders restaurados: {counts['binders']}\n"
                    f"• Mazos / Portamazos restaurados: {counts['decks']}"
                ),
            )
        except Exception as e:
            QMessageBox.critical(self, t("Error al importar"), f"No se pudo importar la copia de seguridad:\n{e}")
