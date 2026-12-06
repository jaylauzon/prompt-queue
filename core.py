# -*- coding: utf-8 -*-
"""
Prompt Queue — cœur de l'application (sans interface).

Base de données, fils de conversation, client de l'API Claude (Anthropic),
pièces jointes, budget de jetons et moteur d'envoi (avec boucles).
Ce module n'importe pas Qt : il peut être testé seul.
"""

import base64
import json
import mimetypes
import os
import sqlite3
import shutil
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta
from pathlib import Path

APP_NAME = "Prompt Queue"
APP_VERSION = "1.0.0"
APP_ID = "PromptQueue.Desktop"          # identité Windows (barre des tâches, raccourcis)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("PROMPT_QUEUE_DATA", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "prompt_queue.db"
ATTACHMENTS_DIR = DATA_DIR / "attachments"
EXPORTS_DIR = DATA_DIR / "exports"
LOG_FILE = DATA_DIR / "app.log"
LANG_DIR = BASE_DIR / "lang"
ICON_PATH = BASE_DIR / "icon.ico"

API_URL = "https://api.anthropic.com"
API_VERSION = "2023-06-01"
CONSOLE_URL = "https://console.anthropic.com/settings/keys"
CLAUDE_NEW_CHAT_URL = "https://claude.ai/new"

# Modèles proposés tant que la liste n'a pas été lue avec la clé API
FALLBACK_MODELS = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]

TEXT_EXTENSIONS = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml", ".html", ".htm", ".css",
    ".js", ".ts", ".py", ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs", ".rb", ".php", ".sql",
    ".sh", ".bat", ".ps1", ".ini", ".cfg", ".toml", ".log", ".dart", ".kt", ".swift", ".vb", ".bas",
}
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".gif": "image/gif", ".webp": "image/webp"}
MAX_FILE_BYTES = 30 * 1024 * 1024

for _folder in (DATA_DIR, ATTACHMENTS_DIR, EXPORTS_DIR):
    _folder.mkdir(parents=True, exist_ok=True)


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_dt(text):
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def write_log_file(message):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{now_text()}  {message}\n")
    except Exception:
        pass


# ======================================================================
# Langues
# ======================================================================
LANGUAGES = [
    ("fr", "Français"),
    ("en", "English"),
    ("zh", "中文（简体）"),
    ("hi", "हिन्दी"),
    ("es", "Español"),
    ("ar", "العربية"),
    ("bn", "বাংলা"),
    ("pt", "Português"),
    ("ru", "Русский"),
    ("id", "Bahasa Indonesia"),
]
_TR = {}
LANG = "fr"


def load_language(code):
    """Charge les traductions (le français est la langue de référence)."""
    global _TR, LANG
    LANG = code if code in dict(LANGUAGES) else "en"
    _TR = {}
    if LANG != "fr":
        try:
            _TR = json.loads((LANG_DIR / f"{LANG}.json").read_text(encoding="utf-8"))
        except Exception:
            _TR = {}


def system_language():
    """Langue de Windows (ou du système), si elle fait partie des 10 langues."""
    code = ""
    try:
        if sys.platform == "win32":
            import ctypes
            import locale
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            code = locale.windows_locale.get(lang_id, "")
        else:
            code = os.environ.get("LANG", "")
    except Exception:
        code = ""
    code = code.split("_")[0].split("-")[0].lower()
    return code if code in dict(LANGUAGES) else "en"


def _(text, **values):
    translated = _TR.get(text) or text
    if values:
        try:
            return translated.format(**values)
        except Exception:
            return text.format(**values)
    return translated


def status_names():
    return {
        "pending": _("En attente"),
        "paused": _("En pause"),
        "running": _("En cours"),
        "sent": _("Envoyée"),
        "completed": _("Terminée"),
        "failed": _("Échec"),
    }


def priority_names():
    return {1: _("Haute"), 2: _("Normale"), 3: _("Basse")}


def day_names():
    return [_("Lundi"), _("Mardi"), _("Mercredi"), _("Jeudi"), _("Vendredi"), _("Samedi"), _("Dimanche")]


STATUS_COLORS = {
    "pending": "#FBBF24", "paused": "#9CA3AF", "running": "#60A5FA",
    "sent": "#38BDF8", "completed": "#4ADE80", "failed": "#F87171",
}

# ======================================================================
# Clé API (chiffrée avec le compte Windows quand c'est possible)
# ======================================================================


def protect_secret(value):
    if not value:
        return ""
    if sys.platform == "win32":
        try:
            import win32crypt
            blob = win32crypt.CryptProtectData(value.encode("utf-8"), APP_NAME, None, None, None, 0)
            return "dpapi:" + base64.b64encode(blob).decode("ascii")
        except Exception:
            pass
    return "plain:" + base64.b64encode(value.encode("utf-8")).decode("ascii")


def reveal_secret(stored):
    if not stored:
        return ""
    try:
        kind, data = stored.split(":", 1)
        raw = base64.b64decode(data)
        if kind == "dpapi":
            import win32crypt
            return win32crypt.CryptUnprotectData(raw, None, None, None, 0)[1].decode("utf-8")
        return raw.decode("utf-8")
    except Exception:
        return ""


# ======================================================================
# Base de données
# ======================================================================
DEFAULT_SETTINGS = {
    "language": "",                 # vide = premier lancement
    "api_key": "",
    "model": FALLBACK_MODELS[0],
    "models_cache": "",
    "max_tokens": "8000",
    "system_prompt": "",
    "weekly_token_budget": "0",     # 0 = illimité
    "delay_between": "10",          # secondes entre deux appels
    "max_per_run": "20",
    "schedule_enabled": "0",
    "schedule_day": "1",
    "schedule_time": "12:00",
    "catch_up_hours": "6",
    "last_run": "",
    "minimize_to_tray": "1",
}


class Database:
    def __init__(self, path=DB_PATH):
        self.path = str(path)
        self.initialize()

    def connect(self):
        con = sqlite3.connect(self.path, timeout=15)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        return con

    def initialize(self):
        with self.connect() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    prompt TEXT NOT NULL DEFAULT '',
                    thread_mode TEXT NOT NULL DEFAULT 'new',
                    thread_id INTEGER,
                    priority INTEGER NOT NULL DEFAULT 2,
                    status TEXT NOT NULL DEFAULT 'pending',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    notes TEXT NOT NULL DEFAULT '',
                    loop_enabled INTEGER NOT NULL DEFAULT 0,
                    loop_message TEXT NOT NULL DEFAULT 'continue',
                    loop_max INTEGER NOT NULL DEFAULT 0,
                    loop_count INTEGER NOT NULL DEFAULT 0,
                    stop_phrase TEXT NOT NULL DEFAULT '',
                    last_sent_at TEXT NOT NULL DEFAULT '',
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS attachments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    original_name TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS threads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id INTEGER NOT NULL,
                    task_id INTEGER,
                    role TEXT NOT NULL,
                    content_json TEXT NOT NULL,
                    text TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    stop_reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(thread_id) REFERENCES threads(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS activity (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
            """)
            for key, value in DEFAULT_SETTINGS.items():
                con.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value))
            # Une demande « en cours » lors d'un arrêt brutal redevient « en attente »
            con.execute("UPDATE tasks SET status='pending' WHERE status='running'")

    # ---------- paramètres ----------
    def get_settings(self):
        with self.connect() as con:
            rows = con.execute("SELECT key, value FROM settings").fetchall()
        data = dict(DEFAULT_SETTINGS)
        data.update({r["key"]: r["value"] for r in rows})
        return data

    def set_setting(self, key, value):
        with self.connect() as con:
            con.execute("INSERT INTO settings(key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    def api_key(self):
        return reveal_secret(self.get_settings().get("api_key", "")) or os.environ.get("ANTHROPIC_API_KEY", "")

    def set_api_key(self, key):
        self.set_setting("api_key", protect_secret(key.strip()))

    # ---------- journal ----------
    def log(self, message):
        write_log_file(message)
        with self.connect() as con:
            con.execute("INSERT INTO activity(message, created_at) VALUES (?, ?)", (message, now_text()))

    def get_activity(self, limit=15, search=""):
        with self.connect() as con:
            if search:
                return con.execute("SELECT * FROM activity WHERE message LIKE ? ORDER BY id DESC LIMIT ?",
                                   (f"%{search}%", limit)).fetchall()
            return con.execute("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def clear_activity(self):
        with self.connect() as con:
            con.execute("DELETE FROM activity")

    # ---------- demandes ----------
    def add_task(self, data):
        with self.connect() as con:
            order = con.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM tasks").fetchone()[0]
            cur = con.execute("""
                INSERT INTO tasks (title, prompt, thread_mode, thread_id, priority, status, sort_order,
                                   notes, loop_enabled, loop_message, loop_max, stop_phrase,
                                   created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?)
            """, (data["title"], data["prompt"], data["thread_mode"], data.get("thread_id"),
                  data["priority"], order, data.get("notes", ""), int(data.get("loop_enabled", 0)),
                  data.get("loop_message") or "continue", int(data.get("loop_max", 0)),
                  data.get("stop_phrase", ""), now_text(), now_text()))
            task_id = cur.lastrowid
        self.log(_("Demande créée : {title}", title=data["title"]))
        return task_id

    def update_task(self, task_id, data):
        with self.connect() as con:
            con.execute("""
                UPDATE tasks SET title=?, prompt=?, thread_mode=?, thread_id=?, priority=?, notes=?,
                    loop_enabled=?, loop_message=?, loop_max=?, stop_phrase=?, updated_at=?
                WHERE id=?
            """, (data["title"], data["prompt"], data["thread_mode"], data.get("thread_id"),
                  data["priority"], data.get("notes", ""), int(data.get("loop_enabled", 0)),
                  data.get("loop_message") or "continue", int(data.get("loop_max", 0)),
                  data.get("stop_phrase", ""), now_text(), task_id))
            if data.get("loop_reset"):
                con.execute("UPDATE tasks SET loop_count=0, last_error='' WHERE id=?", (task_id,))
        self.log(_("Demande modifiée : {title}", title=data["title"]))

    def set_status(self, task_id, status, note=None):
        with self.connect() as con:
            if status == "sent":
                con.execute("UPDATE tasks SET status=?, last_sent_at=?, updated_at=? WHERE id=?",
                            (status, now_text(), now_text(), task_id))
            else:
                con.execute("UPDATE tasks SET status=?, updated_at=? WHERE id=?", (status, now_text(), task_id))
            if note is not None:
                con.execute("UPDATE tasks SET last_error=? WHERE id=?", (note, task_id))

    def set_task_fields(self, task_id, **fields):
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.connect() as con:
            con.execute(f"UPDATE tasks SET {cols}, updated_at=? WHERE id=?",
                        (*fields.values(), now_text(), task_id))

    def get_task(self, task_id):
        with self.connect() as con:
            return con.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()

    def get_tasks(self, search="", status_filter=""):
        query = """SELECT t.*, (SELECT COUNT(*) FROM attachments a WHERE a.task_id=t.id) AS attachment_count,
                          (SELECT name FROM threads th WHERE th.id=t.thread_id) AS thread_name
                   FROM tasks t WHERE 1=1"""
        params = []
        if search:
            query += " AND (t.title LIKE ? OR t.prompt LIKE ?)"
            params += [f"%{search}%"] * 2
        if status_filter:
            query += " AND t.status = ?"
            params.append(status_filter)
        query += """ ORDER BY CASE t.status WHEN 'running' THEN 0 WHEN 'pending' THEN 1 WHEN 'paused' THEN 2
                     WHEN 'failed' THEN 3 WHEN 'sent' THEN 4 ELSE 5 END, t.priority, t.sort_order, t.id"""
        with self.connect() as con:
            return con.execute(query, params).fetchall()

    def get_queue(self, limit=None):
        with self.connect() as con:
            rows = list(con.execute("SELECT * FROM tasks WHERE status='pending' "
                                    "ORDER BY priority, sort_order, id").fetchall())
        # Pour un même fil de conversation, l'ordre de la liste est toujours respecté
        groups = {}
        for i, r in enumerate(rows):
            if r["thread_mode"] == "existing" and r["thread_id"]:
                groups.setdefault(r["thread_id"], []).append(i)
        for positions in groups.values():
            ordered = sorted((rows[i] for i in positions), key=lambda r: (r["sort_order"], r["id"]))
            for pos, row in zip(positions, ordered):
                rows[pos] = row
        return rows[:int(limit)] if limit else rows

    def move_task(self, task_id, direction):
        task = self.get_task(task_id)
        if not task:
            return False
        with self.connect() as con:
            if direction < 0:
                other = con.execute("""SELECT * FROM tasks WHERE status=? AND priority=? AND
                    (sort_order < ? OR (sort_order = ? AND id < ?)) ORDER BY sort_order DESC, id DESC LIMIT 1""",
                                    (task["status"], task["priority"], task["sort_order"],
                                     task["sort_order"], task_id)).fetchone()
            else:
                other = con.execute("""SELECT * FROM tasks WHERE status=? AND priority=? AND
                    (sort_order > ? OR (sort_order = ? AND id > ?)) ORDER BY sort_order, id LIMIT 1""",
                                    (task["status"], task["priority"], task["sort_order"],
                                     task["sort_order"], task_id)).fetchone()
            if not other:
                return False
            a, b = task["sort_order"], other["sort_order"]
            if a == b:
                b = a + (1 if direction > 0 else -1)
            con.execute("UPDATE tasks SET sort_order=? WHERE id=?", (b, task_id))
            con.execute("UPDATE tasks SET sort_order=? WHERE id=?", (a, other["id"]))
        return True

    def duplicate_task(self, task_id):
        t = self.get_task(task_id)
        if not t:
            return None
        new_id = self.add_task({
            "title": _("{title} (copie)", title=t["title"]), "prompt": t["prompt"],
            "thread_mode": t["thread_mode"], "thread_id": t["thread_id"] if t["thread_mode"] == "existing" else None,
            "priority": t["priority"], "notes": t["notes"], "loop_enabled": t["loop_enabled"],
            "loop_message": t["loop_message"], "loop_max": t["loop_max"], "stop_phrase": t["stop_phrase"],
        })
        for att in self.get_attachments(task_id):
            if Path(att["stored_path"]).exists():
                self.add_attachment(new_id, att["stored_path"], att["original_name"], log=False)
        return new_id

    def delete_task(self, task_id):
        with self.connect() as con:
            con.execute("DELETE FROM attachments WHERE task_id=?", (task_id,))
            con.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        shutil.rmtree(ATTACHMENTS_DIR / str(task_id), ignore_errors=True)
        self.log(_("Demande #{task_id} supprimée", task_id=task_id))

    # ---------- pièces jointes ----------
    def add_attachment(self, task_id, source_path, original_name=None, log=True):
        source = Path(source_path)
        name = original_name or source.name
        folder = ATTACHMENTS_DIR / str(task_id)
        folder.mkdir(parents=True, exist_ok=True)
        destination = folder / f"{uuid.uuid4().hex[:8]}_{name}"
        shutil.copy2(source, destination)
        with self.connect() as con:
            con.execute("INSERT INTO attachments(task_id, original_name, stored_path, file_size) VALUES (?, ?, ?, ?)",
                        (task_id, name, str(destination), destination.stat().st_size))
        if log:
            self.log(_("Pièce jointe ajoutée à la demande #{task_id} : {name}", task_id=task_id, name=name))

    def remove_attachment(self, attachment_id):
        with self.connect() as con:
            row = con.execute("SELECT * FROM attachments WHERE id=?", (attachment_id,)).fetchone()
            if not row:
                return
            con.execute("DELETE FROM attachments WHERE id=?", (attachment_id,))
        try:
            Path(row["stored_path"]).unlink(missing_ok=True)
        except Exception:
            pass

    def get_attachments(self, task_id):
        with self.connect() as con:
            return con.execute("SELECT * FROM attachments WHERE task_id=? ORDER BY id", (task_id,)).fetchall()

    # ---------- fils de conversation ----------
    def create_thread(self, name):
        with self.connect() as con:
            cur = con.execute("INSERT INTO threads(name, created_at, updated_at) VALUES (?, ?, ?)",
                              (name, now_text(), now_text()))
            return cur.lastrowid

    def rename_thread(self, thread_id, name):
        with self.connect() as con:
            con.execute("UPDATE threads SET name=?, updated_at=? WHERE id=?", (name, now_text(), thread_id))

    def delete_thread(self, thread_id):
        with self.connect() as con:
            con.execute("DELETE FROM messages WHERE thread_id=?", (thread_id,))
            con.execute("DELETE FROM threads WHERE id=?", (thread_id,))
            con.execute("UPDATE tasks SET thread_id=NULL, thread_mode='new' WHERE thread_id=?", (thread_id,))

    def get_threads(self):
        with self.connect() as con:
            return con.execute("""SELECT th.*, (SELECT COUNT(*) FROM messages m WHERE m.thread_id=th.id) AS message_count,
                                         (SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM messages m
                                          WHERE m.thread_id=th.id) AS tokens
                                  FROM threads th ORDER BY th.updated_at DESC""").fetchall()

    def get_thread(self, thread_id):
        with self.connect() as con:
            return con.execute("SELECT * FROM threads WHERE id=?", (thread_id,)).fetchone()

    def get_messages(self, thread_id):
        with self.connect() as con:
            return con.execute("SELECT * FROM messages WHERE thread_id=? ORDER BY id", (thread_id,)).fetchall()

    def add_message(self, thread_id, role, content, text, task_id=None, model="",
                    input_tokens=0, output_tokens=0, stop_reason=""):
        with self.connect() as con:
            cur = con.execute("""INSERT INTO messages(thread_id, task_id, role, content_json, text, model,
                                 input_tokens, output_tokens, stop_reason, created_at)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                              (thread_id, task_id, role, json.dumps(content, ensure_ascii=False), text, model,
                               input_tokens, output_tokens, stop_reason, now_text()))
            con.execute("UPDATE threads SET updated_at=? WHERE id=?", (now_text(), thread_id))
            return cur.lastrowid

    def delete_last_message(self, thread_id):
        """Retire le dernier message (utilisé si l'appel API échoue, pour garder un fil valide)."""
        with self.connect() as con:
            con.execute("DELETE FROM messages WHERE id=(SELECT MAX(id) FROM messages WHERE thread_id=?)",
                        (thread_id,))

    def export_thread_markdown(self, thread_id, path):
        thread = self.get_thread(thread_id)
        lines = [f"# {thread['name']}", ""]
        for m in self.get_messages(thread_id):
            who = _("Vous") if m["role"] == "user" else "Claude"
            lines += [f"## {who} — {m['created_at']}", "", m["text"], ""]
        Path(path).write_text("\n".join(lines), encoding="utf-8")

    # ---------- jetons ----------
    @staticmethod
    def week_start(now=None):
        now = now or datetime.now()
        return (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)

    def tokens_this_week(self):
        start = self.week_start().strftime("%Y-%m-%d %H:%M:%S")
        with self.connect() as con:
            return int(con.execute("SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM messages "
                                   "WHERE created_at >= ?", (start,)).fetchone()[0])

    def budget_left(self):
        """Jetons restants cette semaine, ou None si illimité."""
        budget = int(self.get_settings().get("weekly_token_budget") or 0)
        if budget <= 0:
            return None
        return max(0, budget - self.tokens_this_week())

    # ---------- divers ----------
    def counts(self):
        with self.connect() as con:
            rows = con.execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status").fetchall()
        result = {r["status"]: r["n"] for r in rows}
        result["total"] = sum(result.values())
        return result

    def export_json(self, path):
        with self.connect() as con:
            data = {
                "exported_at": now_text(),
                "app": f"{APP_NAME} {APP_VERSION}",
                "tasks": [dict(r) for r in con.execute("SELECT * FROM tasks")],
                "threads": [dict(r) for r in con.execute("SELECT * FROM threads")],
                "messages": [dict(r) for r in con.execute(
                    "SELECT id, thread_id, task_id, role, text, model, input_tokens, output_tokens, "
                    "stop_reason, created_at FROM messages")],
            }
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def backup(self, target):
        with self.connect() as src, sqlite3.connect(str(target)) as dst:
            src.backup(dst)


# ======================================================================
# Pièces jointes -> blocs de contenu de l'API
# ======================================================================
def attachment_blocks(paths):
    """Retourne (blocs, avertissements). Images et PDF en base64, fichiers texte insérés en texte."""
    blocks, warnings = [], []
    for p in paths:
        path = Path(p)
        if not path.exists():
            warnings.append(_("Fichier introuvable : {name}", name=path.name))
            continue
        size = path.stat().st_size
        ext = path.suffix.lower()
        if size > MAX_FILE_BYTES:
            warnings.append(_("Fichier trop gros (plus de 30 Mo), ignoré : {name}", name=path.name))
            continue
        clean_name = path.name.split("_", 1)[1] if "_" in path.name else path.name
        if ext in IMAGE_TYPES:
            data = base64.b64encode(path.read_bytes()).decode("ascii")
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": IMAGE_TYPES[ext], "data": data}})
        elif ext == ".pdf":
            data = base64.b64encode(path.read_bytes()).decode("ascii")
            blocks.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                          "data": data}, "title": clean_name})
        elif ext in TEXT_EXTENSIONS or (mimetypes.guess_type(path.name)[0] or "").startswith("text/"):
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                content = path.read_text(encoding="latin-1")
            blocks.append({"type": "text", "text": f"<file name=\"{clean_name}\">\n{content}\n</file>"})
        else:
            warnings.append(_("Type de fichier non pris en charge par l'API, ignoré : {name}", name=path.name))
    return blocks, warnings


# ======================================================================
# Client de l'API Claude
# ======================================================================
class ApiError(Exception):
    def __init__(self, message, status=0, retryable=False, retry_after=0, fatal=False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable
        self.retry_after = retry_after
        self.fatal = fatal            # clé invalide, crédit épuisé… : inutile de continuer la session


class ClaudeAPI:
    def __init__(self, api_key, base_url=API_URL, timeout=600):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, method, path, body=None):
        if not self.api_key:
            raise ApiError(_("Aucune clé API. Ajoute-la dans Paramètres."), fatal=True)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers={
            "x-api-key": self.api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
            "user-agent": f"PromptQueue/{APP_VERSION}",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8"))
                detail = (payload.get("error") or {}).get("message", "")
            except Exception:
                detail = ""
            try:
                retry_after = int(float(exc.headers.get("retry-after") or 0))
            except Exception:
                retry_after = 0
            code = exc.code
            if code == 401:
                raise ApiError(_("Clé API refusée (invalide ou révoquée)."), code, fatal=True)
            if code == 403:
                raise ApiError(_("Accès refusé par l'API : {detail}", detail=detail), code, fatal=True)
            if code == 400 and "credit" in detail.lower():
                raise ApiError(_("Crédit API insuffisant : {detail}", detail=detail), code, fatal=True)
            if code in (429, 500, 502, 503, 504, 529):
                raise ApiError(_("API surchargée ou limite atteinte ({code}) : {detail}", code=code, detail=detail),
                               code, retryable=True, retry_after=retry_after)
            raise ApiError(_("Erreur de l'API ({code}) : {detail}", code=code, detail=detail), code)
        except urllib.error.URLError as exc:
            raise ApiError(_("Pas de connexion Internet : {reason}", reason=exc.reason), retryable=True)
        except TimeoutError:
            raise ApiError(_("L'API ne répond pas (délai dépassé)."), retryable=True)

    def list_models(self):
        data = self._request("GET", "/v1/models?limit=100")
        models = []
        for m in data.get("data", []):
            if m.get("lifecycle", "active") == "retired":
                continue
            models.append({"id": m.get("id"), "name": m.get("display_name") or m.get("id"),
                           "max_tokens": m.get("max_tokens") or 0})
        return models

    def create_message(self, model, messages, max_tokens, system=""):
        body = {"model": model, "max_tokens": int(max_tokens), "messages": messages}
        if system.strip():
            body["system"] = system
        return self._request("POST", "/v1/messages", body)


def with_cache_breakpoint(messages):
    """Copie des messages avec un point de cache sur le dernier bloc : les appels suivants du même
    fil relisent l'historique depuis le cache (moins cher et plus rapide)."""
    out = json.loads(json.dumps(messages))
    if out:
        content = out[-1]["content"]
        if isinstance(content, str):
            out[-1]["content"] = content = [{"type": "text", "text": content}]
        if content:
            content[-1]["cache_control"] = {"type": "ephemeral"}
    return out


def reply_text(response):
    return "\n".join(b.get("text", "") for b in response.get("content", []) if b.get("type") == "text").strip()


# ======================================================================
# Moteur d'envoi (indépendant de l'interface)
# ======================================================================
class StopRequested(Exception):
    pass


class SendEngine:
    """Envoie une liste de demandes, une à la fois, avec boucles et arrêt sur budget.

    callbacks : objet avec les méthodes (toutes optionnelles)
        progress(text), task_started(task_id), task_finished(task_id, status, note),
        reply(task_id, thread_id), finished(ok_count, fail_count)
    """

    def __init__(self, db, api, settings, callbacks=None, sleep=time.sleep):
        self.db = db
        self.api = api
        self.s = settings
        self.cb = callbacks
        self._sleep = sleep
        self.stop_flag = False
        self.max_retries = 4

    # ----- utilitaires -----
    def emit(self, name, *args):
        fn = getattr(self.cb, name, None) if self.cb else None
        if fn:
            fn(*args)

    def wait(self, seconds):
        end = time.time() + float(seconds)
        while True:
            if self.stop_flag:
                raise StopRequested()
            left = end - time.time()
            if left <= 0:
                return
            self._sleep(min(0.2, left))

    def budget_ok(self):
        left = self.db.budget_left()
        return left is None or left > 0

    # ----- un appel avec reprises -----
    def call(self, messages):
        attempt = 0
        while True:
            try:
                return self.api.create_message(self.s.get("model") or FALLBACK_MODELS[0],
                                               with_cache_breakpoint(messages),
                                               int(self.s.get("max_tokens") or 8000),
                                               self.s.get("system_prompt", ""))
            except ApiError as exc:
                attempt += 1
                if not exc.retryable or attempt > self.max_retries:
                    raise
                pause = max(exc.retry_after, min(120, 5 * 2 ** (attempt - 1)))
                self.emit("progress", _("{error} — nouvel essai dans {seconds} s…", error=str(exc), seconds=pause))
                self.wait(pause)

    def thread_history(self, thread_id):
        return [{"role": m["role"], "content": json.loads(m["content_json"])}
                for m in self.db.get_messages(thread_id)]

    def exchange(self, task, thread_id, content):
        """Ajoute un message utilisateur, appelle l'API, enregistre la réponse. Retourne la réponse."""
        texts = [b.get("text", "") for b in content if b.get("type") == "text"]
        user_text = texts[-1] if texts else ""
        extra = len(content) - 1
        if extra > 0:
            user_text = _("📎 {count} fichier(s) joint(s)", count=extra) + "\n\n" + user_text
        self.db.add_message(thread_id, "user", content, user_text, task_id=task["id"])
        try:
            response = self.call(self.thread_history(thread_id))
        except BaseException:
            self.db.delete_last_message(thread_id)   # le fil reste cohérent pour la prochaine fois
            raise
        usage = response.get("usage") or {}
        tokens_in = int(usage.get("input_tokens") or 0) + int(usage.get("cache_creation_input_tokens") or 0) \
            + int(usage.get("cache_read_input_tokens") or 0)
        text = reply_text(response)
        self.db.add_message(thread_id, "assistant", response.get("content") or [{"type": "text", "text": text}],
                            text, task_id=task["id"], model=response.get("model", ""),
                            input_tokens=tokens_in, output_tokens=int(usage.get("output_tokens") or 0),
                            stop_reason=response.get("stop_reason") or "")
        self.emit("reply", task["id"], thread_id)
        return response

    # ----- une demande -----
    def run_task(self, task):
        task_id = task["id"]
        # Fil de conversation
        thread_id = task["thread_id"]
        if not thread_id or not self.db.get_thread(thread_id):
            thread_id = self.db.create_thread(task["title"])
            self.db.set_task_fields(task_id, thread_id=thread_id)
        task = self.db.get_task(task_id)

        loop = bool(task["loop_enabled"])
        count = int(task["loop_count"] or 0)
        loop_message = task["loop_message"] or "continue"
        stop_phrase = (task["stop_phrase"] or "").strip().lower()
        maximum = int(task["loop_max"] or 0)

        # Premier message : les instructions (ou la relance si la boucle reprend)
        if loop and count > 0:
            self.emit("progress", _("Reprise de la boucle ({count} relance(s) déjà envoyée(s))", count=count))
            content = [{"type": "text", "text": loop_message}]
        else:
            files = [a["stored_path"] for a in self.db.get_attachments(task_id)]
            blocks, warnings = attachment_blocks(files)
            for w in warnings:
                self.emit("progress", w)
            content = blocks + [{"type": "text", "text": task["prompt"] or "."}]
        self.db.set_status(task_id, "sent")
        response = self.exchange(task, thread_id, content)
        if loop and count > 0:
            count += 1
            self.db.set_task_fields(task_id, loop_count=count)

        if not loop:
            note = _("Réponse coupée (limite de jetons atteinte)") if response.get("stop_reason") == "max_tokens" else ""
            return "completed", note

        # Boucle : relancer jusqu'à la phrase d'arrêt, le maximum, le budget ou un arrêt
        while True:
            text = reply_text(response).lower()
            if stop_phrase and stop_phrase in text:
                return "completed", _("Boucle terminée : phrase d'arrêt trouvée après {count} relance(s).", count=count)
            if maximum and count >= maximum:
                return "completed", _("Boucle terminée : {count} relance(s) envoyée(s).", count=count)
            if not self.budget_ok():
                return "pending", _("Budget de la semaine atteint : boucle en pause après {count} relance(s).",
                                    count=count)
            delay = int(self.s.get("delay_between") or 0)
            if delay:
                self.emit("progress", _("Boucle : pause de {seconds} s, puis « {message} »…",
                                        seconds=delay, message=loop_message))
                self.wait(delay)
            response = self.exchange(task, thread_id, [{"type": "text", "text": loop_message}])
            count += 1
            self.db.set_task_fields(task_id, loop_count=count,
                                    last_error=_("↻ {count} relance(s)", count=count))
            self.emit("progress", _("Boucle « {title} » : relance {count} terminée", title=task["title"], count=count))

    # ----- une file -----
    def run(self, task_ids):
        ok = failed = 0
        blocked_threads = set()
        for index, task_id in enumerate(task_ids):
            if self.stop_flag:
                break
            task = self.db.get_task(task_id)
            if not task or task["status"] not in ("pending", "failed", "paused", "sent", "completed"):
                continue
            if not self.budget_ok():
                self.emit("progress", _("Budget de jetons de la semaine atteint : arrêt, {remaining} demande(s) "
                                        "restent en attente.", remaining=len(task_ids) - index))
                break
            if task["thread_mode"] == "existing" and task["thread_id"] in blocked_threads:
                self.db.set_status(task_id, "pending",
                                   _("Non envoyée : la demande précédente de ce fil a échoué."))
                self.emit("task_finished", task_id, "pending", "")
                continue

            self.db.set_status(task_id, "running")
            self.emit("task_started", task_id)
            self.emit("progress", _("Envoi de #{task_id} « {title} »", task_id=task_id, title=task["title"]))
            try:
                status, note = self.run_task(task)
                self.db.set_status(task_id, status, note)
                self.emit("task_finished", task_id, status, note)
                ok += 1
            except StopRequested:
                self.db.set_status(task_id, "pending", _("Arrêtée par toi."))
                self.emit("task_finished", task_id, "pending", "")
                break
            except ApiError as exc:
                failed += 1
                self.db.set_status(task_id, "failed", str(exc))
                self.emit("task_finished", task_id, "failed", str(exc))
                if task["thread_mode"] == "existing":
                    blocked_threads.add(task["thread_id"])
                if exc.fatal:
                    self.emit("progress", _("Arrêt de la session : {error}", error=str(exc)))
                    break
            except Exception as exc:          # erreur imprévue : on note et on continue
                failed += 1
                self.db.set_status(task_id, "failed", str(exc))
                self.emit("task_finished", task_id, "failed", str(exc))
            if index < len(task_ids) - 1 and not self.stop_flag:
                try:
                    self.wait(int(self.s.get("delay_between") or 0))
                except StopRequested:
                    break
        self.emit("finished", ok, failed)
        return ok, failed


# ======================================================================
# Planification
# ======================================================================
def scheduled_datetime(settings, now=None):
    now = now or datetime.now()
    day = int(settings.get("schedule_day") or 0)
    hh, mm = (int(x) for x in (settings.get("schedule_time") or "12:00").split(":"))
    monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return monday + timedelta(days=day, hours=hh, minutes=mm)


def schedule_due(settings, now=None):
    """True si la session planifiée de cette semaine doit partir maintenant."""
    if settings.get("schedule_enabled") != "1":
        return False
    now = now or datetime.now()
    sched = scheduled_datetime(settings, now)
    last = parse_dt(settings.get("last_run", ""))
    window_end = sched + timedelta(hours=max(0, int(settings.get("catch_up_hours") or 0)), minutes=5)
    return sched <= now <= window_end and (not last or last < sched)


def next_run(settings, now=None):
    now = now or datetime.now()
    sched = scheduled_datetime(settings, now)
    last = parse_dt(settings.get("last_run", ""))
    window_end = sched + timedelta(hours=max(0, int(settings.get("catch_up_hours") or 0)), minutes=5)
    if (last and last >= sched) or now > window_end:
        return sched + timedelta(days=7)
    return sched
