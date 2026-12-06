"""Tests du cœur contre un faux serveur d'API (aucun appel réel)."""
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["PROMPT_QUEUE_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core  # noqa: E402

STATE = {"requests": [], "script": [], "models_calls": 0}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, payload, headers=None):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        assert self.headers["x-api-key"] == "sk-test"
        assert self.headers["anthropic-version"] == "2023-06-01"
        STATE["models_calls"] += 1
        self._send(200, {"data": [
            {"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", "lifecycle": "active", "max_tokens": 64000},
            {"id": "claude-old", "display_name": "Old", "lifecycle": "retired"},
            {"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5", "lifecycle": "active"},
        ], "has_more": False})

    def do_POST(self):
        length = int(self.headers["content-length"])
        body = json.loads(self.rfile.read(length))
        STATE["requests"].append(body)
        if self.headers["x-api-key"] != "sk-test":
            return self._send(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})
        step = STATE["script"].pop(0) if STATE["script"] else ("ok", "Réponse par défaut")
        kind = step[0]
        if kind == "ok":
            return self._send(200, {
                "id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
                "content": [{"type": "text", "text": step[1]}],
                "stop_reason": step[2] if len(step) > 2 else "end_turn",
                "usage": {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 10,
                          "cache_creation_input_tokens": 0}})
        if kind == "529":
            return self._send(529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}},
                              {"retry-after": "0"})
        if kind == "429":
            return self._send(429, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}},
                              {"retry-after": "1"})
        if kind == "400":
            return self._send(400, {"type": "error", "error": {"type": "invalid_request_error", "message": step[1]}})


server = HTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{server.server_port}"

core.load_language("fr")
db = core.Database(core.DB_PATH)
db.set_setting("model", "claude-sonnet-5-5")
db.set_setting("delay_between", "0")
db.set_api_key("sk-test")
assert db.api_key() == "sk-test", db.api_key()
api = core.ClaudeAPI(db.api_key(), base_url=URL, timeout=10)


class CB:
    def __init__(self):
        self.events = []

    def progress(self, t):
        self.events.append(("progress", t))

    def task_started(self, i):
        self.events.append(("start", i))

    def task_finished(self, i, s, n):
        self.events.append(("done", i, s, n))

    def reply(self, i, th):
        self.events.append(("reply", i, th))

    def finished(self, ok, f):
        self.events.append(("finished", ok, f))


def engine(cb=None):
    return core.SendEngine(db, api, db.get_settings(), cb or CB(), sleep=lambda s: None)


def check(name, cond):
    print(("OK   " if cond else "ÉCHEC"), name)
    if not cond:
        raise SystemExit(1)


# 1) modèles
models = api.list_models()
check("liste des modèles (sans les retirés)", [m["id"] for m in models] == ["claude-opus-5-5", "claude-sonnet-5-5"])

# 2) demande simple + pièces jointes
(TMP / "notes.txt").write_text("bonjour fichier", encoding="utf-8")
(TMP / "img.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
(TMP / "doc.pdf").write_bytes(b"%PDF-1.4 fake")
(TMP / "archive.zip").write_bytes(b"PK")
t1 = db.add_task({"title": "Simple", "prompt": "Fais X", "thread_mode": "new", "priority": 2})
for f in ("notes.txt", "img.png", "doc.pdf", "archive.zip"):
    db.add_attachment(t1, TMP / f)
STATE["script"] = [("ok", "Voici X")]
cb = CB()
engine(cb).run([t1])
req = STATE["requests"][-1]
blocks = req["messages"][0]["content"]
types = [b["type"] for b in blocks]
check("blocs envoyés : texte fichier, image, pdf, instructions", types == ["text", "image", "document", "text"])
check("fichier texte inséré", "bonjour fichier" in blocks[0]["text"] and 'name="notes.txt"' in blocks[0]["text"])
check("point de cache sur le dernier bloc", blocks[-1].get("cache_control") == {"type": "ephemeral"})
check("zip ignoré avec avertissement", any("archive.zip" in e[1] for e in cb.events if e[0] == "progress"))
t = db.get_task(t1)
check("demande terminée", t["status"] == "completed")
msgs = db.get_messages(t["thread_id"])
check("fil : 2 messages enregistrés", [m["role"] for m in msgs] == ["user", "assistant"] and msgs[1]["text"] == "Voici X")
check("jetons comptés (100+10 entrée, 50 sortie)", msgs[1]["input_tokens"] == 110 and msgs[1]["output_tokens"] == 50)
check("pas de système vide envoyé", "system" not in req)

# 3) suite dans un fil existant : l'historique est renvoyé
t2 = db.add_task({"title": "Suite", "prompt": "Et Y ?", "thread_mode": "existing", "thread_id": t["thread_id"],
                  "priority": 2})
STATE["script"] = [("ok", "Voici Y")]
engine().run([t2])
req = STATE["requests"][-1]
check("historique complet renvoyé (3 messages)", [m["role"] for m in req["messages"]] == ["user", "assistant", "user"])
check("cache seulement sur le dernier message",
      "cache_control" not in json.dumps(req["messages"][:2]) and req["messages"][2]["content"][-1].get("cache_control"))

# 4) boucle avec phrase d'arrêt
t3 = db.add_task({"title": "Lots", "prompt": "Fais 10 items", "thread_mode": "new", "priority": 3,
                  "loop_enabled": 1, "loop_message": "continue", "stop_phrase": "[FIN]"})
STATE["script"] = [("ok", "lot 1"), ("ok", "lot 2"), ("ok", "lot 3 [fin]")]
engine().run([t3])
t = db.get_task(t3)
check("boucle arrêtée par la phrase d'arrêt après 2 relances", t["status"] == "completed" and t["loop_count"] == 2)
check("relances = « continue »", STATE["requests"][-1]["messages"][-1]["content"][0]["text"] == "continue")

# 5) boucle avec maximum
t4 = db.add_task({"title": "Max", "prompt": "Go", "thread_mode": "new", "priority": 3, "loop_enabled": 1,
                  "loop_message": "suite", "loop_max": 3})
STATE["script"] = [("ok", "a")] * 10
n_before = len(STATE["requests"])
engine().run([t4])
check("boucle : 1 envoi + 3 relances", len(STATE["requests"]) - n_before == 4 and db.get_task(t4)["loop_count"] == 3)

# 6) budget : la boucle s'arrête et reste en attente, puis reprend avec la relance
db.set_setting("weekly_token_budget", str(db.tokens_this_week() + 300))   # ~2 échanges
t5 = db.add_task({"title": "Budget", "prompt": "Start", "thread_mode": "new", "priority": 3, "loop_enabled": 1,
                  "loop_message": "continue"})
STATE["script"] = [("ok", "x")] * 10
engine().run([t5])
t = db.get_task(t5)
check("budget atteint : boucle en pause (en attente)", t["status"] == "pending" and t["loop_count"] >= 1)
cnt = t["loop_count"]
db.set_setting("weekly_token_budget", "0")
STATE["script"] = [("ok", "reprise"), ("ok", "fin STOP")]
db.set_task_fields(t5, stop_phrase="stop")
n_before = len(STATE["requests"])
engine().run([t5])
first = STATE["requests"][n_before]["messages"][-1]["content"][0]["text"]
check("reprise : envoie la relance et non les instructions", first == "continue")
check("reprise : compteur continue", db.get_task(t5)["loop_count"] == cnt + 2)

# 7) erreurs : 529 puis succès (reprise automatique)
t6 = db.add_task({"title": "Retry", "prompt": "R", "thread_mode": "new", "priority": 2})
STATE["script"] = [("529",), ("429",), ("ok", "enfin")]
cb = CB()
engine(cb).run([t6])
check("reprise après 529 et 429", db.get_task(t6)["status"] == "completed")
check("messages de nouvel essai affichés", sum("nouvel essai" in e[1] for e in cb.events if e[0] == "progress") == 2)

# 8) erreur 400 : échec, fil cohérent (pas de message utilisateur orphelin)
t7 = db.add_task({"title": "Bad", "prompt": "B", "thread_mode": "new", "priority": 2})
STATE["script"] = [("400", "messages: bad request")]
engine().run([t7])
t = db.get_task(t7)
check("échec 400 noté", t["status"] == "failed" and "400" in t["last_error"])
check("fil sans message orphelin", len(db.get_messages(t["thread_id"])) == 0)

# 9) clé invalide : arrêt de toute la session
bad = core.ClaudeAPI("sk-wrong", base_url=URL, timeout=10)
t8 = db.add_task({"title": "K1", "prompt": "k", "thread_mode": "new", "priority": 2})
t9 = db.add_task({"title": "K2", "prompt": "k", "thread_mode": "new", "priority": 2})
cb = CB()
core.SendEngine(db, bad, db.get_settings(), cb, sleep=lambda s: None).run([t8, t9])
check("clé refusée : 1re en échec, 2e jamais tentée",
      db.get_task(t8)["status"] == "failed" and db.get_task(t9)["status"] == "pending")

# 10) arrêt demandé pendant une boucle
t10 = db.add_task({"title": "Stop", "prompt": "s", "thread_mode": "new", "priority": 2, "loop_enabled": 1,
                   "loop_message": "continue"})
db.set_setting("delay_between", "1")
STATE["script"] = [("ok", "y")] * 5


class StopCB(CB):
    def reply(self, i, th):
        super().reply(i, th)
        eng.stop_flag = True


eng = core.SendEngine(db, api, db.get_settings(), StopCB(), sleep=lambda s: None)
eng.run([t10])
check("arrêt : demande remise en attente", db.get_task(t10)["status"] == "pending")
db.set_setting("delay_between", "0")

# 11) ordre d'un même fil respecté malgré les priorités
th = db.create_thread("Fil")
a = db.add_task({"title": "A", "prompt": "a", "thread_mode": "existing", "thread_id": th, "priority": 3})
b = db.add_task({"title": "B", "prompt": "b", "thread_mode": "existing", "thread_id": th, "priority": 1})
q = [r["id"] for r in db.get_queue() if r["id"] in (a, b)]
check("même fil : A avant B même si B est prioritaire", q == [a, b])

# 12) planification
s = dict(core.DEFAULT_SETTINGS, schedule_enabled="1", schedule_day="1", schedule_time="12:00", catch_up_hours="6")
from datetime import datetime  # noqa: E402
tue = datetime(2026, 12, 8, 12, 1)
check("planif : due mardi 12 h 01", core.schedule_due(s, tue))
check("planif : pas due lundi", not core.schedule_due(s, datetime(2026, 12, 7, 12, 1)))
check("planif : pas due après la fenêtre", not core.schedule_due(s, datetime(2026, 12, 8, 19, 0)))
s["last_run"] = "2026-12-08 12:00:30"
check("planif : pas deux fois la même semaine", not core.schedule_due(s, tue))
check("prochain envoi = mardi suivant", core.next_run(s, tue) == datetime(2026, 12, 15, 12, 0))

# 13) export + clé chiffrée
db.export_thread_markdown(th, TMP / "fil.md")
db.export_json(TMP / "export.json")
check("exports écrits", (TMP / "fil.md").exists() and json.loads((TMP / "export.json").read_text())["tasks"])
check("clé non stockée en clair", "sk-test" not in db.get_settings()["api_key"])

# 14) langue
core.load_language("xx")
check("langue inconnue -> anglais", core.LANG == "en")

server.shutdown()
shutil.rmtree(TMP, ignore_errors=True)
print("\nTous les tests passent.")
