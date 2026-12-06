# -*- coding: utf-8 -*-
"""
Prompt Queue — interface (PySide6).

Deux façons d'envoyer une demande à Claude :
  • sans clé API : « Copier et ouvrir claude.ai » (vous collez et envoyez vous-même) ;
  • avec une clé API Anthropic : envoi automatique (file, boucles, planification, budget).

Projet non officiel, sans lien avec Anthropic. « Claude » est une marque d'Anthropic.
"""

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import core
from core import _

from PySide6.QtCore import Qt, QThread, QTimer, QTime, QUrl, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QDesktopServices, QFont, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSpinBox, QSplitter,
    QStackedWidget, QStyle, QSystemTrayIcon, QTableWidget, QTableWidgetItem, QTextBrowser, QTimeEdit,
    QVBoxLayout, QWidget,
)

STYLE = """
QMainWindow, QWidget, QDialog { background: #111827; color: #E5E7EB; font-family: "Segoe UI"; font-size: 10pt; }
QFrame#Sidebar { background: #0B1220; border-right: 1px solid #263449; }
QFrame#TopBar { background: #172235; border-bottom: 1px solid #2B3A50; }
QFrame#Panel, QFrame#StatCard { background: #182337; border: 1px solid #30415B; border-radius: 10px; }
QFrame#Panel QLabel, QFrame#StatCard QLabel, QFrame#Panel QCheckBox { background: transparent; }
QLabel#MainTitle { font-size: 19pt; font-weight: 700; color: #F9FAFB; }
QLabel#SectionTitle { font-size: 13pt; font-weight: 700; color: #F9FAFB; }
QLabel#Muted { color: #9CA3AF; }
QLabel#StatValue { font-size: 24pt; font-weight: 700; }
QPushButton { background: #26364F; color: #F9FAFB; border: 1px solid #405575; border-radius: 7px; padding: 8px 12px; }
QPushButton:hover { background: #344A6A; }
QPushButton:disabled { color: #6B7280; background: #1C283B; border-color: #2B3A50; }
QPushButton#Primary { background: #1478E8; border: 1px solid #258BFF; font-weight: 600; }
QPushButton#Primary:hover { background: #268BFA; }
QPushButton#Success { background: #166534; border: 1px solid #22C55E; font-weight: 600; }
QPushButton#Success:hover { background: #15803D; }
QPushButton#Danger { background: #7F1D1D; border: 1px solid #B91C1C; }
QPushButton#Danger:hover { background: #991B1B; }
QPushButton#Primary:disabled, QPushButton#Success:disabled, QPushButton#Danger:disabled {
    background: #1C283B; color: #6B7280; border: 1px solid #2B3A50; font-weight: 400; }
QPushButton#Nav { text-align: left; padding: 12px 14px; background: transparent; border: 0; border-radius: 7px; color: #D1D5DB; }
QPushButton#Nav:hover, QPushButton#Nav[active="true"] { background: #233B5E; color: white; }
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QTimeEdit, QTextBrowser {
    background: #0F1929; color: #F3F4F6; border: 1px solid #40516B; border-radius: 6px; padding: 7px;
    selection-background-color: #2563EB; }
QComboBox QAbstractItemView { background: #172235; color: white; selection-background-color: #2563EB; }
QTableWidget { background: #131E30; alternate-background-color: #19263A; gridline-color: #2B3A50;
    border: 1px solid #30415B; border-radius: 7px; selection-background-color: #234A78; }
QHeaderView::section { background: #202F45; color: #DCE5F1; padding: 9px; border: 0;
    border-bottom: 1px solid #40516B; font-weight: 600; }
QListWidget { background: #101A2A; border: 1px solid #30415B; border-radius: 7px; }
QListWidget::item { padding: 7px; }
QListWidget::item:selected { background: #234A78; }
QScrollArea { border: 0; }
QProgressBar { background: #0F1929; border: 1px solid #30415B; border-radius: 6px; height: 14px;
    text-align: center; color: transparent; }
QProgressBar::chunk { border-radius: 5px; background: #4ADE80; }
QMenu { background: #172235; border: 1px solid #40516B; }
QMenu::item { padding: 7px 22px; }
QMenu::item:selected { background: #234A78; }
QToolTip { background: #24344D; color: white; border: 1px solid #60738F; }
"""


def human_size(size):
    size = float(size or 0)
    for unit in ("o", "Ko", "Mo", "Go"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "o" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} To"


def fmt_tokens(n):
    return f"{int(n):,}".replace(",", " ")


# ======================================================================
# Fils d'exécution
# ======================================================================
class SendWorker(QThread):
    progress = Signal(str)
    task_started = Signal(int)
    task_finished = Signal(int, str, str)
    reply = Signal(int, int)
    finished_all = Signal(int, int)

    def __init__(self, task_ids, parent=None):
        super().__init__(parent)
        self.task_ids = list(task_ids)
        self.engine = None

    def stop(self):
        if self.engine:
            self.engine.stop_flag = True

    def run(self):
        db = core.Database()
        api = core.ClaudeAPI(db.api_key())
        worker = self

        class Callbacks:
            def progress(self, text):
                worker.progress.emit(text)

            def task_started(self, task_id):
                worker.task_started.emit(task_id)

            def task_finished(self, task_id, status, note):
                worker.task_finished.emit(task_id, status, note)

            def reply(self, task_id, thread_id):
                worker.reply.emit(task_id, thread_id)

            def finished(self, ok, failed):
                worker.finished_all.emit(ok, failed)

        self.engine = core.SendEngine(db, api, db.get_settings(), Callbacks())
        try:
            self.engine.run(self.task_ids)
        except Exception as exc:
            self.progress.emit(_("Erreur inattendue : {error}", error=str(exc)))
            self.finished_all.emit(0, 0)


class ModelsWorker(QThread):
    done = Signal(list)
    failed = Signal(str)

    def __init__(self, api_key, parent=None):
        super().__init__(parent)
        self.api_key = api_key

    def run(self):
        try:
            self.done.emit(core.ClaudeAPI(self.api_key, timeout=30).list_models())
        except Exception as exc:
            self.failed.emit(str(exc))


# ======================================================================
# Windows : icône dans la barre des tâches, raccourcis
# ======================================================================
def python_gui_exe():
    exe = Path(sys.executable)
    return exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe


def ensure_shortcuts():
    """Raccourcis Bureau + menu Démarrer avec l'icône et l'identifiant de l'app."""
    if sys.platform != "win32" or not core.ICON_PATH.exists():
        return
    try:
        import pythoncom
        from win32com.propsys import propsys, pscon
        from win32com.shell import shell, shellcon
        pythoncom.CoInitialize()
        for csidl in (shellcon.CSIDL_DESKTOPDIRECTORY, shellcon.CSIDL_PROGRAMS):
            folder = shell.SHGetFolderPath(0, csidl, 0, 0)
            link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                              shell.IID_IShellLink)
            link.SetPath(str(python_gui_exe()))
            link.SetArguments(f'"{core.BASE_DIR / "main.py"}"')
            link.SetWorkingDirectory(str(core.BASE_DIR))
            link.SetIconLocation(str(core.ICON_PATH), 0)
            link.SetDescription(core.APP_NAME)
            store = link.QueryInterface(propsys.IID_IPropertyStore)
            store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(core.APP_ID, pythoncom.VT_LPWSTR))
            store.Commit()
            link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(Path(folder) / f"{core.APP_NAME}.lnk"), 0)
    except Exception as exc:
        core.write_log_file(f"Shortcuts not updated: {exc}")


def apply_window_identity(widget):
    """Identité Windows propre à la fenêtre (nécessaire avec le Python du Microsoft Store)."""
    if sys.platform != "win32":
        return
    try:
        import pythoncom
        from win32com.propsys import propsys, pscon
        store = propsys.SHGetPropertyStoreForWindow(int(widget.winId()), propsys.IID_IPropertyStore)
        for key, value in [
            (pscon.PKEY_AppUserModel_ID, core.APP_ID),
            (pscon.PKEY_AppUserModel_RelaunchCommand, f'"{python_gui_exe()}" "{core.BASE_DIR / "main.py"}"'),
            (pscon.PKEY_AppUserModel_RelaunchDisplayNameResource, core.APP_NAME),
            (pscon.PKEY_AppUserModel_RelaunchIconResource, f"{core.ICON_PATH},0"),
        ]:
            store.SetValue(key, propsys.PROPVARIANTType(value, pythoncom.VT_LPWSTR))
        store.Commit()
    except Exception as exc:
        core.write_log_file(f"Window identity not applied: {exc}")


def app_icon():
    if core.ICON_PATH.exists():
        return QIcon(str(core.ICON_PATH))
    return QApplication.style().standardIcon(QStyle.SP_ComputerIcon)


def startup_file():
    appdata = Path(os.environ.get("APPDATA", str(Path.home())))
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "PromptQueue.bat"


# ======================================================================
# Premier lancement
# ======================================================================
class FirstRunDialog(QDialog):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle(core.APP_NAME)
        self.setMinimumWidth(620)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        title = QLabel(_("Bienvenue dans {app}", app=core.APP_NAME))
        title.setObjectName("MainTitle")
        layout.addWidget(title)

        form = QFormLayout()
        self.language = QComboBox()
        for code, name in core.LANGUAGES:
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(core.system_language())))
        form.addRow(_("Langue"), self.language)
        layout.addLayout(form)

        info = QLabel(_(
            "Prépare tes demandes pour Claude, classe-les par priorité, puis envoie-les.\n\n"
            "• Sans clé API : un clic copie la demande et ouvre claude.ai, tu colles et tu envoies.\n"
            "• Avec une clé API Anthropic (payée à l'usage) : l'envoi est automatique — file, boucles "
            "« continue », planification et budget de jetons.\n\n"
            "Tu peux ajouter la clé maintenant ou plus tard dans Paramètres."))
        info.setWordWrap(True)
        layout.addWidget(info)

        key_row = QHBoxLayout()
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("sk-ant-…  " + _("(facultatif)"))
        get_key = QPushButton(_("Obtenir une clé"))
        get_key.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(core.CONSOLE_URL)))
        key_row.addWidget(self.key, 1)
        key_row.addWidget(get_key)
        layout.addLayout(key_row)

        note = QLabel(_("Projet non officiel, sans lien avec Anthropic. Ta clé reste sur cet ordinateur "
                        "(chiffrée avec ton compte Windows)."))
        note.setObjectName("Muted")
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QHBoxLayout()
        buttons.addStretch()
        start = QPushButton(_("Commencer"))
        start.setObjectName("Primary")
        start.clicked.connect(self.accept)
        buttons.addWidget(start)
        layout.addLayout(buttons)

    def save(self):
        self.db.set_setting("language", self.language.currentData())
        if self.key.text().strip():
            self.db.set_api_key(self.key.text())


# ======================================================================
# Fenêtre d'une demande
# ======================================================================
class TaskDialog(QDialog):
    def __init__(self, db, task=None, parent=None):
        super().__init__(parent)
        self.db = db
        self.task = task
        self.pending_files = []
        self.removed_attachment_ids = []
        self.setWindowTitle(_("Modifier la demande") if task else _("Nouvelle demande"))
        self.setMinimumSize(720, 760)

        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        form = QFormLayout()
        form.setSpacing(10)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText(_("Ex. : Résumer le rapport annuel"))
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText(_("Décris précisément le travail à effectuer…"))
        self.prompt_edit.setMinimumHeight(180)
        self.counter = QLabel("")
        self.counter.setObjectName("Muted")
        self.prompt_edit.textChanged.connect(self.update_counter)

        self.thread = QComboBox()
        self.thread.addItem(_("Nouveau fil de conversation"), None)
        for th in db.get_threads():
            self.thread.addItem(_("Fil existant : {name}", name=th["name"]), th["id"])

        self.priority = QComboBox()
        for value, label in core.priority_names().items():
            self.priority.addItem(label, value)
        self.priority.setCurrentIndex(1)
        self.notes = QLineEdit()
        self.notes.setPlaceholderText(_("Note personnelle (non envoyée)"))

        form.addRow(_("Nom de la demande"), self.title_edit)
        form.addRow(_("Instructions"), self.prompt_edit)
        form.addRow("", self.counter)
        form.addRow(_("Conversation"), self.thread)
        form.addRow(_("Priorité"), self.priority)
        form.addRow(_("Note"), self.notes)
        layout.addLayout(form)

        # --- boucle ---
        loop_title = QLabel(_("Mode boucle (clé API)"))
        loop_title.setObjectName("SectionTitle")
        layout.addWidget(loop_title)
        self.loop_check = QCheckBox(_("Après chaque réponse, renvoyer un message de relance dans le même fil"))
        layout.addWidget(self.loop_check)
        loop_form = QFormLayout()
        self.loop_msg = QLineEdit("continue")
        self.stop_phrase = QLineEdit()
        self.stop_phrase.setPlaceholderText(_("Ex. : [FIN] — demande à Claude de l'écrire quand tout est fait"))
        self.loop_max = QSpinBox()
        self.loop_max.setRange(0, 999)
        self.loop_max.setSpecialValueText(_("Illimité (jusqu'au budget)"))
        loop_form.addRow(_("Message de relance"), self.loop_msg)
        loop_form.addRow(_("Phrase d'arrêt"), self.stop_phrase)
        loop_form.addRow(_("Relances maximum"), self.loop_max)
        layout.addLayout(loop_form)
        self.loop_reset = QCheckBox(_("Recommencer la boucle à zéro (renvoyer les instructions de départ)"))
        self.loop_reset.hide()
        layout.addWidget(self.loop_reset)
        self.loop_check.toggled.connect(self.update_loop_fields)

        # --- pièces jointes ---
        attach_title = QLabel(_("Pièces jointes"))
        attach_title.setObjectName("SectionTitle")
        layout.addWidget(attach_title)
        row = QHBoxLayout()
        add_btn = QPushButton(_("Ajouter des fichiers…"))
        add_btn.clicked.connect(self.choose_files)
        rem_btn = QPushButton(_("Retirer la sélection"))
        rem_btn.clicked.connect(self.remove_selected)
        row.addWidget(add_btn)
        row.addWidget(rem_btn)
        row.addStretch()
        layout.addLayout(row)
        self.files = QListWidget()
        self.files.setMaximumHeight(120)
        self.files.setSelectionMode(QAbstractItemView.ExtendedSelection)
        layout.addWidget(self.files)
        hint = QLabel(_("Envoyés avec l'API : images (PNG, JPG, GIF, WebP), PDF et fichiers texte ou code. "
                        "Les autres types sont ignorés."))
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton(_("Annuler"))
        cancel.clicked.connect(self.reject)
        save = QPushButton(_("Enregistrer"))
        save.setObjectName("Primary")
        save.clicked.connect(self.validate)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        outer.addLayout(buttons)

        if task:
            self.title_edit.setText(task["title"])
            self.prompt_edit.setPlainText(task["prompt"])
            if task["thread_mode"] == "existing" and task["thread_id"]:
                self.thread.setCurrentIndex(max(0, self.thread.findData(task["thread_id"])))
            self.priority.setCurrentIndex(max(0, self.priority.findData(task["priority"])))
            self.notes.setText(task["notes"])
            self.loop_check.setChecked(bool(task["loop_enabled"]))
            self.loop_msg.setText(task["loop_message"] or "continue")
            self.stop_phrase.setText(task["stop_phrase"])
            self.loop_max.setValue(int(task["loop_max"] or 0))
            if task["loop_count"]:
                self.loop_reset.show()
            for att in db.get_attachments(task["id"]):
                item = QListWidgetItem(f"{att['original_name']}   ({human_size(att['file_size'])})")
                item.setData(Qt.UserRole, ("existing", att["id"]))
                self.files.addItem(item)
        self.update_loop_fields()
        self.update_counter()

    def update_counter(self):
        self.counter.setText(_("{n} caractère(s)", n=len(self.prompt_edit.toPlainText())))

    def update_loop_fields(self):
        on = self.loop_check.isChecked()
        for w in (self.loop_msg, self.stop_phrase, self.loop_max):
            w.setEnabled(on)

    def choose_files(self):
        files, _filter = QFileDialog.getOpenFileNames(self, _("Sélectionner des pièces jointes"), str(Path.home()),
                                                      _("Tous les fichiers (*.*)"))
        for path in files:
            if path not in self.pending_files:
                self.pending_files.append(path)
                item = QListWidgetItem(f"{Path(path).name}   ({human_size(Path(path).stat().st_size)})  • "
                                       + _("nouveau"))
                item.setData(Qt.UserRole, ("new", path))
                self.files.addItem(item)

    def remove_selected(self):
        for item in self.files.selectedItems():
            kind, value = item.data(Qt.UserRole)
            if kind == "new":
                self.pending_files.remove(value)
            else:
                self.removed_attachment_ids.append(value)
            self.files.takeItem(self.files.row(item))

    def validate(self):
        if not self.title_edit.text().strip():
            QMessageBox.warning(self, _("Titre manquant"), _("Entre un nom pour cette demande."))
            return
        if not self.prompt_edit.toPlainText().strip() and not self.files.count():
            QMessageBox.warning(self, _("Demande vide"), _("Ajoute des instructions ou des fichiers."))
            return
        self.accept()

    def get_data(self):
        thread_id = self.thread.currentData()
        return {
            "title": self.title_edit.text().strip(),
            "prompt": self.prompt_edit.toPlainText().strip(),
            "thread_mode": "existing" if thread_id else "new",
            "thread_id": thread_id if thread_id else (self.task["thread_id"] if self.task and
                                                      self.task["thread_mode"] == "new" else None),
            "priority": int(self.priority.currentData()),
            "notes": self.notes.text().strip(),
            "loop_enabled": 1 if self.loop_check.isChecked() else 0,
            "loop_message": self.loop_msg.text().strip() or "continue",
            "stop_phrase": self.stop_phrase.text().strip(),
            "loop_max": self.loop_max.value(),
            "loop_reset": self.loop_reset.isChecked(),
        }


# ======================================================================
# Fenêtre principale
# ======================================================================
class MainWindow(QMainWindow):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.worker = None
        self.models_worker = None
        self.really_quit = False
        self.current_thread_id = None
        self.setWindowTitle(f"{core.APP_NAME} {core.APP_VERSION}")
        self.resize(1440, 900)
        self.setMinimumSize(1100, 720)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top = QFrame()
        top.setObjectName("TopBar")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(22, 12, 22, 12)
        brand = QLabel(f"⇶  {core.APP_NAME}")
        brand.setStyleSheet("font-size: 17pt; font-weight: 700; color: #F9FAFB;")
        top_layout.addWidget(brand)
        top_layout.addSpacing(12)
        self.mode_label = QLabel("")
        self.mode_label.setObjectName("Muted")
        top_layout.addWidget(self.mode_label)
        top_layout.addStretch()
        self.status_label = QLabel("")
        top_layout.addWidget(self.status_label)
        top_layout.addSpacing(10)
        self.stop_button = QPushButton("■  " + _("Arrêter l'envoi"))
        self.stop_button.setObjectName("Danger")
        self.stop_button.clicked.connect(self.stop_sending)
        self.stop_button.hide()
        top_layout.addWidget(self.stop_button)
        root.addWidget(top)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        root.addLayout(body, 1)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(230)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 20, 12, 15)
        side.setSpacing(8)
        self.nav_buttons = []
        for label, page in [("⌂   " + _("Tableau de bord"), 0), ("☷   " + _("Mes demandes"), 1),
                            ("💬   " + _("Conversations"), 2), ("◷   " + _("Historique"), 3),
                            ("⚙   " + _("Paramètres"), 4)]:
            b = QPushButton(label)
            b.setObjectName("Nav")
            b.setProperty("active", page == 0)
            b.clicked.connect(lambda checked=False, p=page: self.show_page(p))
            side.addWidget(b)
            self.nav_buttons.append(b)
        side.addStretch()
        self.side_info = QLabel("")
        self.side_info.setObjectName("Muted")
        self.side_info.setWordWrap(True)
        side.addWidget(self.side_info)
        body.addWidget(sidebar)

        self.pages = QStackedWidget()
        self.pages.addWidget(self.build_dashboard())
        self.pages.addWidget(self.build_tasks_page())
        self.pages.addWidget(self.build_threads_page())
        self.pages.addWidget(self.build_history_page())
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.build_settings_page())
        self.pages.addWidget(scroll)
        body.addWidget(self.pages, 1)

        self.setup_tray()
        self.scheduler = QTimer(self)
        self.scheduler.timeout.connect(self.check_schedule)
        self.scheduler.start(30_000)

        self.db.log(_("Application démarrée ({version})", version=core.APP_VERSION))
        self.load_settings_into_form()
        self.refresh_all()
        QTimer.singleShot(3000, self.check_schedule)

    # ------------------------------------------------------------------
    # Éléments communs
    # ------------------------------------------------------------------
    def panel(self, title=None):
        frame = QFrame()
        frame.setObjectName("Panel")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 14, 16, 14)
        if title:
            label = QLabel(title)
            label.setObjectName("SectionTitle")
            layout.addWidget(label)
        return frame, layout

    def page(self, title, subtitle=""):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        t = QLabel(title)
        t.setObjectName("MainTitle")
        layout.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setObjectName("Muted")
            s.setWordWrap(True)
            layout.addWidget(s)
        return page, layout

    def has_key(self):
        return bool(self.db.api_key())

    # ------------------------------------------------------------------
    # Tableau de bord
    # ------------------------------------------------------------------
    def build_dashboard(self):
        page, layout = self.page(_("Tableau de bord"), _("Vue d'ensemble de ta banque de demandes"))
        stats = QHBoxLayout()
        self.stat_values = {}
        for key, caption, color in [("total", _("Total"), "#60A5FA"), ("pending", _("En attente"), "#FBBF24"),
                                    ("sent", _("Envoyées"), "#38BDF8"), ("completed", _("Terminées"), "#4ADE80"),
                                    ("failed", _("Échecs"), "#F87171")]:
            card = QFrame()
            card.setObjectName("StatCard")
            cl = QVBoxLayout(card)
            cap = QLabel(caption)
            cap.setObjectName("Muted")
            val = QLabel("0")
            val.setObjectName("StatValue")
            val.setStyleSheet(f"color: {color};")
            cl.addWidget(cap)
            cl.addWidget(val)
            stats.addWidget(card)
            self.stat_values[key] = val
        layout.addLayout(stats)

        budget_panel, bl = self.panel(_("Jetons utilisés cette semaine"))
        self.budget_bar = QProgressBar()
        self.budget_bar.setRange(0, 100)
        self.budget_text = QLabel("")
        self.budget_text.setObjectName("Muted")
        bl.addWidget(self.budget_bar)
        bl.addWidget(self.budget_text)
        layout.addWidget(budget_panel)

        middle = QHBoxLayout()
        queue_panel, ql = self.panel(_("Prochaines demandes à envoyer"))
        self.queue_list = QListWidget()
        ql.addWidget(self.queue_list)
        middle.addWidget(queue_panel, 3)

        auto_panel, al = self.panel(_("Envoi"))
        self.auto_state = QLabel("")
        self.auto_state.setWordWrap(True)
        self.auto_state.setTextFormat(Qt.RichText)
        al.addWidget(self.auto_state)
        al.addSpacing(6)
        self.run_now_btn = QPushButton("▶  " + _("Envoyer la file maintenant"))
        self.run_now_btn.setObjectName("Success")
        self.run_now_btn.clicked.connect(lambda: self.run_queue(manual=True))
        al.addWidget(self.run_now_btn)
        self.toggle_btn = QPushButton("")
        self.toggle_btn.clicked.connect(self.toggle_schedule)
        al.addWidget(self.toggle_btn)
        open_claude = QPushButton(_("Ouvrir claude.ai"))
        open_claude.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(core.CLAUDE_NEW_CHAT_URL)))
        al.addWidget(open_claude)
        al.addStretch()
        middle.addWidget(auto_panel, 2)
        layout.addLayout(middle, 1)

        act_panel, acl = self.panel(_("Activité récente"))
        self.activity = QListWidget()
        self.activity.setMaximumHeight(150)
        acl.addWidget(self.activity)
        layout.addWidget(act_panel)
        return page

    # ------------------------------------------------------------------
    # Mes demandes
    # ------------------------------------------------------------------
    def build_tasks_page(self):
        page, layout = self.page(_("Mes demandes"))
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(_("Rechercher…"))
        self.search.textChanged.connect(self.refresh_tasks)
        self.status_filter = QComboBox()
        self.status_filter.addItem(_("Tous les états"), "")
        for key, label in core.status_names().items():
            self.status_filter.addItem(label, key)
        self.status_filter.currentIndexChanged.connect(self.refresh_tasks)
        add = QPushButton("+ " + _("Nouvelle demande"))
        add.setObjectName("Primary")
        add.clicked.connect(self.add_task)
        top.addWidget(self.search, 1)
        top.addWidget(self.status_filter)
        top.addWidget(add)
        layout.addLayout(top)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels([_("ID"), _("Demande"), _("Conversation"), _("Priorité"), _("État"),
                                              _("Fichiers"), _("Dernier envoi"), _("Note / erreur")])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(7, QHeaderView.Interactive)
        self.table.setColumnWidth(7, 240)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(self.edit_task)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.task_menu)
        layout.addWidget(self.table, 1)

        row1 = QHBoxLayout()
        for text, slot in [(_("Modifier"), self.edit_task), (_("Dupliquer"), self.duplicate_task),
                           ("▲ " + _("Monter"), lambda: self.move_task(-1)),
                           ("▼ " + _("Descendre"), lambda: self.move_task(1)),
                           (_("Pause / Reprendre"), self.toggle_pause),
                           ("✔ " + _("Terminée"), lambda: self.set_status("completed")),
                           ("↺ " + _("Remettre en attente"), lambda: self.set_status("pending"))]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            row1.addWidget(b)
        row1.addStretch()
        delete = QPushButton(_("Supprimer"))
        delete.setObjectName("Danger")
        delete.clicked.connect(self.delete_tasks)
        row1.addWidget(delete)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        manual = QPushButton("📋  " + _("Copier et ouvrir claude.ai"))
        manual.clicked.connect(self.manual_send)
        view = QPushButton(_("Voir la conversation"))
        view.clicked.connect(self.view_task_thread)
        row2.addWidget(manual)
        row2.addWidget(view)
        row2.addStretch()
        self.send_sel_btn = QPushButton("▶  " + _("Envoyer la sélection (API)"))
        self.send_sel_btn.setObjectName("Success")
        self.send_sel_btn.clicked.connect(self.send_selected)
        row2.addWidget(self.send_sel_btn)
        layout.addLayout(row2)
        return page

    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------
    def build_threads_page(self):
        page, layout = self.page(_("Conversations"),
                                 _("Les fils créés par l'envoi avec l'API, avec toutes les réponses de Claude."))
        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.thread_list = QListWidget()
        self.thread_list.currentItemChanged.connect(self.show_thread)
        ll.addWidget(self.thread_list)
        lbtns = QHBoxLayout()
        new_t = QPushButton(_("Nouveau fil"))
        new_t.clicked.connect(self.new_thread)
        ren_t = QPushButton(_("Renommer"))
        ren_t.clicked.connect(self.rename_thread)
        del_t = QPushButton(_("Supprimer"))
        del_t.setObjectName("Danger")
        del_t.clicked.connect(self.delete_thread)
        for b in (new_t, ren_t, del_t):
            lbtns.addWidget(b)
        ll.addLayout(lbtns)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.thread_view = QTextBrowser()
        self.thread_view.setOpenExternalLinks(True)
        rl.addWidget(self.thread_view, 1)
        rbtns = QHBoxLayout()
        copy_last = QPushButton(_("Copier la dernière réponse"))
        copy_last.clicked.connect(self.copy_last_reply)
        export = QPushButton(_("Exporter (.md)"))
        export.clicked.connect(self.export_thread)
        follow = QPushButton("+ " + _("Demande de suite dans ce fil"))
        follow.setObjectName("Primary")
        follow.clicked.connect(self.follow_up)
        rbtns.addWidget(copy_last)
        rbtns.addWidget(export)
        rbtns.addStretch()
        rbtns.addWidget(follow)
        rl.addLayout(rbtns)
        split.addWidget(right)
        split.setSizes([320, 900])
        layout.addWidget(split, 1)
        return page

    # ------------------------------------------------------------------
    # Historique
    # ------------------------------------------------------------------
    def build_history_page(self):
        page, layout = self.page(_("Historique"), _("Journal complet (aussi enregistré dans data/app.log)."))
        self.history_search = QLineEdit()
        self.history_search.setPlaceholderText(_("Filtrer le journal…"))
        self.history_search.textChanged.connect(self.refresh_history)
        layout.addWidget(self.history_search)
        self.history = QListWidget()
        layout.addWidget(self.history, 1)
        row = QHBoxLayout()
        open_log = QPushButton(_("Ouvrir app.log"))
        open_log.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(core.LOG_FILE))))
        clear = QPushButton(_("Vider le journal"))
        clear.setObjectName("Danger")
        clear.clicked.connect(self.clear_history)
        row.addWidget(open_log)
        row.addStretch()
        row.addWidget(clear)
        layout.addLayout(row)
        return page

    # ------------------------------------------------------------------
    # Paramètres
    # ------------------------------------------------------------------
    def build_settings_page(self):
        page, layout = self.page(_("Paramètres"))

        api_panel, apl = self.panel(_("Clé API et modèle"))
        f = QFormLayout()
        key_row = QHBoxLayout()
        self.set_key = QLineEdit()
        self.set_key.setEchoMode(QLineEdit.Password)
        self.set_key.setPlaceholderText(_("Colle ta clé API (sk-ant-…)"))
        test = QPushButton(_("Tester la clé"))
        test.clicked.connect(self.test_key)
        get_key = QPushButton(_("Obtenir une clé"))
        get_key.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(core.CONSOLE_URL)))
        key_row.addWidget(self.set_key, 1)
        key_row.addWidget(test)
        key_row.addWidget(get_key)
        f.addRow(_("Clé API"), key_row)
        self.key_status = QLabel("")
        self.key_status.setObjectName("Muted")
        f.addRow("", self.key_status)
        self.set_model = QComboBox()
        self.set_model.setEditable(True)
        f.addRow(_("Modèle"), self.set_model)
        self.set_max_tokens = QSpinBox()
        self.set_max_tokens.setRange(256, 128000)
        self.set_max_tokens.setSingleStep(1000)
        f.addRow(_("Longueur maximale d'une réponse (jetons)"), self.set_max_tokens)
        self.set_system = QPlainTextEdit()
        self.set_system.setPlaceholderText(_("Facultatif : consignes générales envoyées avec chaque demande "
                                             "(ton, langue de réponse, format…)"))
        self.set_system.setMaximumHeight(110)
        f.addRow(_("Consignes générales"), self.set_system)
        apl.addLayout(f)
        api_hint = QLabel(_("L'API est payée à l'usage, séparément d'un forfait Claude Pro ou Max. "
                            "Ta clé est chiffrée avec ton compte Windows et ne quitte jamais cet ordinateur, "
                            "sauf vers api.anthropic.com."))
        api_hint.setObjectName("Muted")
        api_hint.setWordWrap(True)
        apl.addWidget(api_hint)
        layout.addWidget(api_panel)

        send_panel, spl = self.panel(_("Envoi et budget"))
        f2 = QFormLayout()
        self.set_budget = QSpinBox()
        self.set_budget.setRange(0, 2_000_000_000)
        self.set_budget.setSingleStep(100_000)
        self.set_budget.setSpecialValueText(_("Illimité"))
        self.set_budget.setSuffix(" " + _("jetons"))
        self.set_delay = QSpinBox()
        self.set_delay.setRange(0, 3600)
        self.set_delay.setSuffix(" s")
        self.set_max_run = QSpinBox()
        self.set_max_run.setRange(1, 500)
        f2.addRow(_("Budget de jetons par semaine"), self.set_budget)
        f2.addRow(_("Pause entre deux envois"), self.set_delay)
        f2.addRow(_("Demandes max par session"), self.set_max_run)
        spl.addLayout(f2)
        budget_hint = QLabel(_("Le budget compte les jetons envoyés et reçus depuis lundi 0 h. Quand il est "
                               "atteint, l'envoi s'arrête et les demandes restent en attente."))
        budget_hint.setObjectName("Muted")
        budget_hint.setWordWrap(True)
        spl.addWidget(budget_hint)
        layout.addWidget(send_panel)

        sched_panel, scl = self.panel(_("Planification hebdomadaire"))
        f3 = QFormLayout()
        self.set_sched = QCheckBox(_("Envoyer la file automatiquement chaque semaine"))
        self.set_day = QComboBox()
        for i, d in enumerate(core.day_names()):
            self.set_day.addItem(d, i)
        self.set_time = QTimeEdit()
        self.set_time.setDisplayFormat("HH:mm")
        self.set_catchup = QSpinBox()
        self.set_catchup.setRange(0, 72)
        self.set_catchup.setSuffix(" h")
        f3.addRow("", self.set_sched)
        f3.addRow(_("Jour"), self.set_day)
        f3.addRow(_("Heure"), self.set_time)
        f3.addRow(_("Rattrapage si l'ordi était fermé"), self.set_catchup)
        scl.addLayout(f3)
        layout.addWidget(sched_panel)

        app_panel, apl2 = self.panel(_("Application"))
        lang_row = QHBoxLayout()
        lang_row.addWidget(QLabel(_("Langue")))
        self.set_language = QComboBox()
        for code, name in core.LANGUAGES:
            self.set_language.addItem(name, code)
        lang_row.addWidget(self.set_language, 1)
        apl2.addLayout(lang_row)
        self.set_tray = QCheckBox(_("Réduire dans la barre d'état à la fermeture (la planification continue)"))
        self.set_startup = QCheckBox(_("Démarrer avec Windows"))
        self.set_startup.setChecked(startup_file().exists())
        apl2.addWidget(self.set_tray)
        apl2.addWidget(self.set_startup)
        paths = QLabel(_("Données : {path}", path=core.DATA_DIR))
        paths.setObjectName("Muted")
        paths.setTextInteractionFlags(Qt.TextSelectableByMouse)
        apl2.addWidget(paths)
        row = QHBoxLayout()
        exp = QPushButton(_("Exporter tout (JSON)"))
        exp.clicked.connect(self.export_all)
        bak = QPushButton(_("Sauvegarder la base"))
        bak.clicked.connect(self.backup_db)
        folder = QPushButton(_("Ouvrir le dossier des données"))
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(core.DATA_DIR))))
        for b in (exp, bak, folder):
            row.addWidget(b)
        row.addStretch()
        apl2.addLayout(row)
        layout.addWidget(app_panel)

        save_row = QHBoxLayout()
        save_row.addStretch()
        save = QPushButton(_("Enregistrer les paramètres"))
        save.setObjectName("Primary")
        save.clicked.connect(self.save_settings)
        save_row.addWidget(save)
        layout.addLayout(save_row)
        layout.addStretch()
        return page

    # ------------------------------------------------------------------
    # Barre d'état système
    # ------------------------------------------------------------------
    def setup_tray(self):
        self.tray = None
        self.setWindowIcon(app_icon())
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(core.APP_NAME)
        menu = QMenu()
        for text, slot in [(_("Ouvrir"), self.show_from_tray),
                           (_("Envoyer la file maintenant"), lambda: self.run_queue(manual=True)),
                           (None, None), (_("Quitter"), self.quit_app)]:
            if text is None:
                menu.addSeparator()
            else:
                act = QAction(text, self)
                act.triggered.connect(slot)
                menu.addAction(act)
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self.show_from_tray() if reason == QSystemTrayIcon.DoubleClick else None)
        self.tray.show()

    def show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def notify(self, message):
        if self.tray:
            self.tray.showMessage(core.APP_NAME, message, QSystemTrayIcon.Information, 6000)

    def quit_app(self):
        self.really_quit = True
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(8000)
        self.close()
        QApplication.quit()

    def closeEvent(self, event):
        if not self.really_quit and self.tray and self.db.get_settings().get("minimize_to_tray") == "1":
            event.ignore()
            self.hide()
            self.notify(_("Toujours actif dans la barre d'état. Clic droit sur l'icône pour quitter."))
            return
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(8000)
        event.accept()
        QApplication.quit()

    # ------------------------------------------------------------------
    # Rafraîchissement
    # ------------------------------------------------------------------
    def show_page(self, index):
        self.pages.setCurrentIndex(index)
        for i, b in enumerate(self.nav_buttons):
            b.setProperty("active", i == index)
            b.style().unpolish(b)
            b.style().polish(b)
        self.refresh_all()

    def refresh_all(self):
        counts = self.db.counts()
        for key, label in self.stat_values.items():
            label.setText(str(counts.get(key, 0)))
        self.refresh_budget()
        self.refresh_queue()
        self.refresh_tasks()
        self.refresh_threads()
        self.refresh_history()
        self.refresh_schedule_display()
        self.activity.clear()
        for e in self.db.get_activity(15):
            self.activity.addItem(f"{e['created_at']}   {e['message']}")

    def refresh_budget(self):
        used = self.db.tokens_this_week()
        budget = int(self.db.get_settings().get("weekly_token_budget") or 0)
        if budget > 0:
            pct = min(100, int(used * 100 / budget))
            color = "#F87171" if pct >= 90 else "#FBBF24" if pct >= 70 else "#4ADE80"
            self.budget_bar.setValue(pct)
            self.budget_bar.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; border-radius: 5px; }}")
            self.budget_text.setText(_("{used} / {budget} jetons ({pct} %) — remis à zéro chaque lundi",
                                       used=fmt_tokens(used), budget=fmt_tokens(budget), pct=pct))
        else:
            self.budget_bar.setValue(0)
            self.budget_text.setText(_("{used} jetons cette semaine — aucun budget défini",
                                       used=fmt_tokens(used)))

    def refresh_queue(self):
        limit = int(self.db.get_settings().get("max_per_run") or 20)
        queue = self.db.get_queue()
        prio = core.priority_names()
        self.queue_list.clear()
        for i, t in enumerate(queue[:25]):
            item = QListWidgetItem(f"{i + 1}.  #{t['id']}  {t['title']}   ·  {prio.get(t['priority'], '')}"
                                   + ("   ↻" if t["loop_enabled"] else ""))
            if i >= limit:
                item.setForeground(QBrush(QColor("#6B7280")))
            self.queue_list.addItem(item)
        if not queue:
            self.queue_list.addItem(_("Aucune demande en attente."))

    def refresh_tasks(self):
        selected = set(self.selected_ids())
        rows = self.db.get_tasks(self.search.text().strip(), self.status_filter.currentData() or "")
        statuses, prio = core.status_names(), core.priority_names()
        self.table.setRowCount(len(rows))
        for r, t in enumerate(rows):
            conv = t["thread_name"] or (_("Nouveau fil") if t["thread_mode"] == "new" else "—")
            if t["loop_enabled"]:
                conv = "↻ " + conv
            values = [str(t["id"]), t["title"], conv, prio.get(t["priority"], ""),
                      statuses.get(t["status"], t["status"]), str(t["attachment_count"]),
                      t["last_sent_at"] or "—", t["last_error"] or t["notes"] or ""]
            for c, v in enumerate(values):
                item = QTableWidgetItem(v)
                if c in (0, 5):
                    item.setTextAlignment(Qt.AlignCenter)
                if c == 1:
                    item.setToolTip(t["prompt"][:800])
                if c == 4:
                    item.setForeground(QBrush(QColor(core.STATUS_COLORS.get(t["status"], "#E5E7EB"))))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                if c == 7 and t["status"] == "failed":
                    item.setForeground(QBrush(QColor("#F87171")))
                    item.setToolTip(t["last_error"])
                self.table.setItem(r, c, item)
            self.table.setRowHeight(r, 38)
            if t["id"] in selected:
                self.table.selectRow(r)
        key = self.has_key()
        self.send_sel_btn.setEnabled(key)
        self.run_now_btn.setEnabled(key)
        schedule_on = self.db.get_settings().get("schedule_enabled") == "1"
        self.toggle_btn.setEnabled(key or schedule_on)   # on peut toujours désactiver
        self.mode_label.setText(_("Mode automatique (clé API)") if key else
                                _("Mode manuel — ajoute une clé API pour l'envoi automatique"))

    def refresh_threads(self):
        current = self.current_thread_id
        self.thread_list.blockSignals(True)
        self.thread_list.clear()
        for th in self.db.get_threads():
            item = QListWidgetItem(f"{th['name']}\n   {_('{count} message(s)', count=th['message_count'])}  ·  "
                                   f"{fmt_tokens(th['tokens'])} {_('jetons')}")
            item.setData(Qt.UserRole, th["id"])
            self.thread_list.addItem(item)
            if th["id"] == current:
                self.thread_list.setCurrentItem(item)
        self.thread_list.blockSignals(False)
        if current:
            self.render_thread(current)

    def refresh_history(self):
        self.history.clear()
        for e in self.db.get_activity(1000, self.history_search.text().strip()):
            self.history.addItem(f"{e['created_at']}   {e['message']}")

    def refresh_schedule_display(self):
        s = self.db.get_settings()
        on = s.get("schedule_enabled") == "1"
        days = core.day_names()
        nxt = core.next_run(s)
        state = ("<span style='color:#4ADE80'>● " + _("Activée") + "</span>") if on else \
                ("<span style='color:#F87171'>● " + _("Désactivée") + "</span>")
        lines = [
            "<b>" + _("Planification") + " :</b> " + state,
            "<b>" + _("Horaire") + " :</b> " + _("chaque {day} à {time}", day=days[int(s['schedule_day'])].lower(),
                                                time=s["schedule_time"]),
            "<b>" + _("Prochain envoi") + " :</b> " + (f"{days[nxt.weekday()]} {nxt:%Y-%m-%d %H:%M}" if on else "—"),
            "<b>" + _("Dernière session") + " :</b> " + (s.get("last_run") or _("jamais")),
        ]
        if not self.has_key():
            lines.append("<br><span style='color:#FBBF24'>" + _("Sans clé API, l'envoi automatique est désactivé. "
                                                               "Utilise « Copier et ouvrir claude.ai ».") + "</span>")
        self.auto_state.setText("<br>".join(lines))
        self.toggle_btn.setText(_("Désactiver la planification") if on else _("Activer la planification"))
        self.side_info.setText(f"{core.APP_NAME} {core.APP_VERSION}\n\n" + (
            _("Prochain envoi :") + f"\n{days[nxt.weekday()]} {nxt:%Y-%m-%d %H:%M}" if on else ""))
        running = self.worker and self.worker.isRunning()
        self.status_label.setText("●  " + (_("Envoi en cours…") if running else _("Prêt")))
        self.status_label.setStyleSheet(f"color: {'#60A5FA' if running else '#55D68B'}; font-weight: 600;")

    # ------------------------------------------------------------------
    # Demandes : actions
    # ------------------------------------------------------------------
    def selected_ids(self):
        ids = []
        for r in sorted({i.row() for i in self.table.selectionModel().selectedRows()}):
            item = self.table.item(r, 0)
            if item:
                ids.append(int(item.text()))
        return ids

    def first_selected(self):
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(self, _("Sélection"), _("Sélectionne d'abord une demande."))
            return None
        return ids[0]

    def task_menu(self, pos):
        if not self.selected_ids():
            return
        menu = QMenu(self)
        for text, slot in [(_("Modifier"), self.edit_task), (_("Dupliquer"), self.duplicate_task), (None, None),
                           (_("Copier et ouvrir claude.ai"), self.manual_send),
                           (_("Envoyer la sélection (API)"), self.send_selected),
                           (_("Voir la conversation"), self.view_task_thread), (None, None),
                           (_("Remettre en attente"), lambda: self.set_status("pending")),
                           (_("Pause / Reprendre"), self.toggle_pause),
                           (_("Marquer terminée"), lambda: self.set_status("completed")), (None, None),
                           (_("Supprimer"), self.delete_tasks)]:
            if text is None:
                menu.addSeparator()
            else:
                act = menu.addAction(text)
                act.triggered.connect(slot)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def save_dialog_files(self, dialog, task_id):
        for att_id in dialog.removed_attachment_ids:
            self.db.remove_attachment(att_id)
        errors = []
        for path in dialog.pending_files:
            try:
                self.db.add_attachment(task_id, path)
            except Exception as exc:
                errors.append(f"{Path(path).name} : {exc}")
        if errors:
            QMessageBox.warning(self, _("Pièces jointes"), "\n".join(errors))

    def add_task(self, thread_id=None):
        dialog = TaskDialog(self.db, parent=self)
        if thread_id:
            dialog.thread.setCurrentIndex(max(0, dialog.thread.findData(thread_id)))
        if dialog.exec() == QDialog.Accepted:
            task_id = self.db.add_task(dialog.get_data())
            self.save_dialog_files(dialog, task_id)
            self.refresh_all()

    def edit_task(self):
        task_id = self.first_selected()
        if task_id is None:
            return
        dialog = TaskDialog(self.db, self.db.get_task(task_id), self)
        if dialog.exec() == QDialog.Accepted:
            self.db.update_task(task_id, dialog.get_data())
            self.save_dialog_files(dialog, task_id)
            self.refresh_all()

    def duplicate_task(self):
        task_id = self.first_selected()
        if task_id is not None:
            self.db.duplicate_task(task_id)
            self.refresh_all()

    def move_task(self, direction):
        task_id = self.first_selected()
        if task_id is None:
            return
        self.db.move_task(task_id, direction)
        self.refresh_all()
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).text() == str(task_id):
                self.table.clearSelection()
                self.table.selectRow(r)

    def toggle_pause(self):
        for task_id in self.selected_ids():
            t = self.db.get_task(task_id)
            if t["status"] == "paused":
                self.db.set_status(task_id, "pending")
            elif t["status"] == "pending":
                self.db.set_status(task_id, "paused")
        self.refresh_all()

    def set_status(self, status):
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(self, _("Sélection"), _("Sélectionne d'abord une demande."))
            return
        for task_id in ids:
            self.db.set_status(task_id, status)
            self.db.log(_("« {title} » → {status}", title=self.db.get_task(task_id)["title"],
                          status=core.status_names()[status]))
        self.refresh_all()

    def delete_tasks(self):
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(self, _("Sélection"), _("Sélectionne d'abord une demande."))
            return
        names = "\n".join(f"• {self.db.get_task(i)['title']}" for i in ids[:10])
        if QMessageBox.question(self, _("Confirmer la suppression"),
                                _("Supprimer {count} demande(s) et leurs pièces jointes ?", count=len(ids))
                                + f"\n\n{names}", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            for task_id in ids:
                self.db.delete_task(task_id)
            self.refresh_all()

    def manual_send(self):
        """Mode manuel : copie les instructions, ouvre claude.ai et le dossier des pièces jointes."""
        task_id = self.first_selected()
        if task_id is None:
            return
        t = self.db.get_task(task_id)
        QApplication.clipboard().setText(t["prompt"])
        QDesktopServices.openUrl(QUrl(core.CLAUDE_NEW_CHAT_URL))
        if self.db.get_attachments(task_id):
            folder = core.ATTACHMENTS_DIR / str(task_id)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        self.db.set_status(task_id, "sent")
        self.db.log(_("Copiée pour envoi manuel : {title}", title=t["title"]))
        self.refresh_all()
        QMessageBox.information(self, _("Copié"), _(
            "Les instructions sont copiées. Dans claude.ai, colle-les (Ctrl+V), ajoute les fichiers "
            "s'il y en a (le dossier s'est ouvert), puis envoie.\n\nQuand c'est fini, marque la demande "
            "« Terminée »."))

    def view_task_thread(self):
        task_id = self.first_selected()
        if task_id is None:
            return
        t = self.db.get_task(task_id)
        if not t["thread_id"]:
            QMessageBox.information(self, _("Conversation"), _("Cette demande n'a pas encore été envoyée avec l'API."))
            return
        self.current_thread_id = t["thread_id"]
        self.show_page(2)

    # ------------------------------------------------------------------
    # Conversations : actions
    # ------------------------------------------------------------------
    def show_thread(self, item, _previous=None):
        if not item:
            return
        self.current_thread_id = item.data(Qt.UserRole)
        self.render_thread(self.current_thread_id)

    def render_thread(self, thread_id):
        th = self.db.get_thread(thread_id)
        if not th:
            self.thread_view.clear()
            return
        parts = [f"# {th['name']}\n"]
        for m in self.db.get_messages(thread_id):
            if m["role"] == "user":
                parts.append(f"### 🧑 {_('Vous')} — {m['created_at']}\n\n{m['text']}\n")
            else:
                info = _("{tokens_in} jetons envoyés · {tokens_out} reçus",
                         tokens_in=fmt_tokens(m["input_tokens"]), tokens_out=fmt_tokens(m["output_tokens"]))
                cut = "  ⚠ " + _("réponse coupée") if m["stop_reason"] == "max_tokens" else ""
                parts.append(f"### ✳ Claude — {m['created_at']}\n\n*{info}{cut}*\n\n{m['text']}\n")
            parts.append("---\n")
        self.thread_view.setMarkdown("\n".join(parts))
        self.thread_view.verticalScrollBar().setValue(self.thread_view.verticalScrollBar().maximum())

    def new_thread(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, _("Nouveau fil"), _("Nom du fil :"))
        if ok and name.strip():
            self.current_thread_id = self.db.create_thread(name.strip())
            self.refresh_threads()

    def rename_thread(self):
        if not self.current_thread_id:
            return
        from PySide6.QtWidgets import QInputDialog
        th = self.db.get_thread(self.current_thread_id)
        name, ok = QInputDialog.getText(self, _("Renommer"), _("Nom du fil :"), text=th["name"])
        if ok and name.strip():
            self.db.rename_thread(self.current_thread_id, name.strip())
            self.refresh_threads()

    def delete_thread(self):
        if not self.current_thread_id:
            return
        if QMessageBox.question(self, _("Supprimer"), _("Supprimer ce fil et tous ses messages ?"),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.db.delete_thread(self.current_thread_id)
            self.current_thread_id = None
            self.thread_view.clear()
            self.refresh_all()

    def copy_last_reply(self):
        if not self.current_thread_id:
            return
        replies = [m for m in self.db.get_messages(self.current_thread_id) if m["role"] == "assistant"]
        if replies:
            QApplication.clipboard().setText(replies[-1]["text"])
            self.status_label.setText("●  " + _("Réponse copiée"))

    def export_thread(self):
        if not self.current_thread_id:
            return
        th = self.db.get_thread(self.current_thread_id)
        safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in th["name"]).strip() or "conversation"
        path, _f = QFileDialog.getSaveFileName(self, _("Exporter (.md)"), str(core.EXPORTS_DIR / f"{safe}.md"),
                                               "Markdown (*.md)")
        if path:
            self.db.export_thread_markdown(self.current_thread_id, path)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    def follow_up(self):
        if self.current_thread_id:
            self.add_task(thread_id=self.current_thread_id)

    # ------------------------------------------------------------------
    # Envoi (API)
    # ------------------------------------------------------------------
    def need_key(self):
        if self.has_key():
            return False
        QMessageBox.information(self, _("Clé API requise"), _(
            "L'envoi automatique utilise l'API d'Anthropic. Ajoute ta clé dans Paramètres, ou utilise "
            "« Copier et ouvrir claude.ai » pour envoyer toi-même."))
        return True

    def run_queue(self, manual=True):
        if self.need_key() if manual else not self.has_key():
            return
        queue = self.db.get_queue(int(self.db.get_settings().get("max_per_run") or 20))
        if not queue:
            if manual:
                QMessageBox.information(self, _("File vide"), _("Aucune demande en attente."))
            return
        if manual and QMessageBox.question(self, _("Envoyer la file"),
                                           _("Envoyer {count} demande(s) avec l'API maintenant ?", count=len(queue)),
                                           QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        self.start_worker([t["id"] for t in queue])

    def send_selected(self):
        if self.need_key():
            return
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(self, _("Sélection"), _("Sélectionne d'abord une demande."))
            return
        self.start_worker(ids)

    def start_worker(self, ids):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, _("Envoi en cours"), _("Un envoi est déjà en cours."))
            return
        self.db.log(_("Début de l'envoi : {count} demande(s)", count=len(ids)))
        self.worker = SendWorker(ids, self)
        self.worker.progress.connect(self.on_progress)
        self.worker.task_started.connect(lambda _id: self.refresh_tasks())
        self.worker.task_finished.connect(self.on_task_finished)
        self.worker.reply.connect(self.on_reply)
        self.worker.finished_all.connect(self.on_finished)
        self.stop_button.show()
        self.worker.start()
        self.refresh_schedule_display()

    def stop_sending(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.db.log(_("Arrêt demandé"))

    def on_progress(self, text):
        self.db.log(text)
        self.status_label.setText("●  " + text[:80])
        self.activity.insertItem(0, f"{core.now_text()}   {text}")

    def on_reply(self, task_id, thread_id):
        self.refresh_budget()
        if thread_id == self.current_thread_id:
            self.render_thread(thread_id)

    def on_task_finished(self, task_id, status, note):
        t = self.db.get_task(task_id)
        title = t["title"] if t else f"#{task_id}"
        label = core.status_names().get(status, status)
        self.db.log(_("« {title} » → {status}", title=title, status=label) + (f" — {note}" if note else ""))
        if status == "completed":
            self.notify(_("Terminée : {title}", title=title))
        self.refresh_all()

    def on_finished(self, ok, failed):
        self.stop_button.hide()
        message = _("Envoi terminé : {ok} réussie(s), {failed} échec(s).", ok=ok, failed=failed)
        self.db.log(message)
        self.notify(message)
        self.refresh_all()

    # ------------------------------------------------------------------
    # Planification
    # ------------------------------------------------------------------
    def toggle_schedule(self):
        s = self.db.get_settings()
        on = s.get("schedule_enabled") != "1"
        self.db.set_setting("schedule_enabled", "1" if on else "0")
        if on and datetime.now() >= core.scheduled_datetime(s):
            self.db.set_setting("last_run", core.now_text())   # pas d'envoi immédiat pour cette semaine
        self.db.log(_("Planification activée") if on else _("Planification désactivée"))
        self.load_settings_into_form()
        self.refresh_all()

    def check_schedule(self):
        self.refresh_schedule_display()
        if self.worker and self.worker.isRunning():
            return
        s = self.db.get_settings()
        if core.schedule_due(s) and self.has_key():
            self.db.set_setting("last_run", core.now_text())
            self.db.log(_("Session planifiée déclenchée"))
            self.run_queue(manual=False)

    # ------------------------------------------------------------------
    # Paramètres
    # ------------------------------------------------------------------
    def fill_models(self, models, current):
        self.set_model.clear()
        for m in models:
            self.set_model.addItem(f"{m['name']}  ({m['id']})" if m.get("name") and m["name"] != m["id"] else m["id"],
                                   m["id"])
        idx = self.set_model.findData(current)
        if idx < 0:
            self.set_model.addItem(current, current)
            idx = self.set_model.count() - 1
        self.set_model.setCurrentIndex(idx)

    def load_settings_into_form(self):
        s = self.db.get_settings()
        self.set_key.clear()
        self.key_status.setText(_("Une clé est enregistrée.") if self.has_key() else _("Aucune clé enregistrée."))
        try:
            import json
            models = json.loads(s.get("models_cache") or "[]")
        except Exception:
            models = []
        if not models:
            models = [{"id": m, "name": m} for m in core.FALLBACK_MODELS]
        self.fill_models(models, s.get("model") or core.FALLBACK_MODELS[0])
        self.set_max_tokens.setValue(int(s.get("max_tokens") or 8000))
        self.set_system.setPlainText(s.get("system_prompt", ""))
        self.set_budget.setValue(int(s.get("weekly_token_budget") or 0))
        self.set_delay.setValue(int(s.get("delay_between") or 0))
        self.set_max_run.setValue(int(s.get("max_per_run") or 20))
        self.set_sched.setChecked(s.get("schedule_enabled") == "1")
        self.set_day.setCurrentIndex(int(s.get("schedule_day") or 0))
        hh, mm = (int(x) for x in (s.get("schedule_time") or "12:00").split(":"))
        self.set_time.setTime(QTime(hh, mm))
        self.set_catchup.setValue(int(s.get("catch_up_hours") or 0))
        self.set_language.setCurrentIndex(max(0, self.set_language.findData(s.get("language") or "en")))
        self.set_tray.setChecked(s.get("minimize_to_tray") == "1")

    def test_key(self):
        key = self.set_key.text().strip() or self.db.api_key()
        if not key:
            self.key_status.setText(_("Colle d'abord une clé."))
            return
        self.key_status.setText(_("Vérification…"))
        self.models_worker = ModelsWorker(key, self)
        self.models_worker.done.connect(lambda models: self.on_models(models, key))
        self.models_worker.failed.connect(lambda err: self.key_status.setText("✖ " + err))
        self.models_worker.start()

    def on_models(self, models, key):
        import json
        if self.set_key.text().strip():
            self.db.set_api_key(key)
            self.set_key.clear()
        self.db.set_setting("models_cache", json.dumps(models))
        current = self.set_model.currentData() or self.db.get_settings().get("model")
        self.fill_models(models, current)
        self.key_status.setText("✔ " + _("Clé valide — {count} modèle(s) disponible(s). Clé enregistrée.",
                                         count=len(models)))
        self.refresh_all()

    def save_settings(self):
        old = self.db.get_settings()
        if self.set_key.text().strip():
            self.db.set_api_key(self.set_key.text())
            self.set_key.clear()
        model = self.set_model.currentData()
        if not model or self.set_model.currentText() != self.set_model.itemText(self.set_model.currentIndex()):
            model = self.set_model.currentText().strip()
        values = {
            "model": model or core.FALLBACK_MODELS[0],
            "max_tokens": str(self.set_max_tokens.value()),
            "system_prompt": self.set_system.toPlainText().strip(),
            "weekly_token_budget": str(self.set_budget.value()),
            "delay_between": str(self.set_delay.value()),
            "max_per_run": str(self.set_max_run.value()),
            "schedule_enabled": "1" if self.set_sched.isChecked() else "0",
            "schedule_day": str(self.set_day.currentData()),
            "schedule_time": self.set_time.time().toString("HH:mm"),
            "catch_up_hours": str(self.set_catchup.value()),
            "language": self.set_language.currentData(),
            "minimize_to_tray": "1" if self.set_tray.isChecked() else "0",
        }
        for k, v in values.items():
            self.db.set_setting(k, v)
        if values["schedule_enabled"] == "1" and old.get("schedule_enabled") != "1":
            if datetime.now() >= core.scheduled_datetime(self.db.get_settings()):
                self.db.set_setting("last_run", core.now_text())
        self.apply_startup(self.set_startup.isChecked())
        self.db.log(_("Paramètres enregistrés"))
        self.load_settings_into_form()
        self.refresh_all()
        if values["language"] != old.get("language"):
            if QMessageBox.question(self, _("Paramètres"), _("La nouvelle langue s'applique au redémarrage. "
                                                            "Redémarrer maintenant ?"),
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes:
                self.restart_app()
            return
        QMessageBox.information(self, _("Paramètres"), _("Paramètres enregistrés."))

    def apply_startup(self, enabled):
        path = startup_file()
        try:
            if enabled:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f'@echo off\r\ncd /d "{core.BASE_DIR}"\r\nstart "" "{python_gui_exe()}" '
                                f'"{core.BASE_DIR / "main.py"}"\r\n',
                                encoding="mbcs" if sys.platform == "win32" else "utf-8")
            elif path.exists():
                path.unlink()
        except Exception as exc:
            QMessageBox.warning(self, _("Démarrer avec Windows"), str(exc))

    def restart_app(self):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, core.APP_NAME, _("Un envoi est déjà en cours."))
            return
        if sys.platform == "win32":
            subprocess.Popen(f'cmd /c timeout /t 2 /nobreak >nul & start "" "{python_gui_exe()}" '
                             f'"{core.BASE_DIR / "main.py"}"', shell=True, creationflags=0x08000000)
        else:
            subprocess.Popen([sys.executable, str(core.BASE_DIR / "main.py")])
        self.quit_app()

    def export_all(self):
        path, _f = QFileDialog.getSaveFileName(self, _("Exporter tout (JSON)"),
                                               str(core.EXPORTS_DIR / f"prompt_queue_{datetime.now():%Y%m%d_%H%M}.json"),
                                               "JSON (*.json)")
        if path:
            self.db.export_json(path)
            QMessageBox.information(self, _("Export"), _("Export terminé."))

    def backup_db(self):
        target = core.DATA_DIR / f"backup_{datetime.now():%Y%m%d_%H%M%S}.db"
        self.db.backup(target)
        QMessageBox.information(self, _("Sauvegarde"), _("Base sauvegardée :") + f"\n{target}")

    def clear_history(self):
        if QMessageBox.question(self, _("Vider le journal"), _("Effacer tout l'historique affiché ?"),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.db.clear_activity()
            self.refresh_all()


# ======================================================================
# Démarrage
# ======================================================================
def main():
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(core.APP_ID)
        except Exception:
            pass
        mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "PromptQueue_SingleInstance")  # noqa: F841
        if ctypes.windll.kernel32.GetLastError() == 183:
            app = QApplication(sys.argv)
            db = core.Database()
            core.load_language(db.get_settings().get("language") or core.system_language())
            QMessageBox.information(None, core.APP_NAME, _("{app} est déjà ouvert (voir la barre d'état).",
                                                           app=core.APP_NAME))
            return

    app = QApplication(sys.argv)
    app.setApplicationName(core.APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(STYLE)
    app.setWindowIcon(app_icon())

    db = core.Database()
    language = db.get_settings().get("language")
    if not language:                                       # premier lancement
        core.load_language(core.system_language())
        dialog = FirstRunDialog(db)
        if dialog.exec() != QDialog.Accepted:
            return
        dialog.save()
        language = db.get_settings().get("language")
    core.load_language(language)
    if core.LANG == "ar":
        app.setLayoutDirection(Qt.RightToLeft)

    ensure_shortcuts()
    window = MainWindow(db)
    apply_window_identity(window)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
