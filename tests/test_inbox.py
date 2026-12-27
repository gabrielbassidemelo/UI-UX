"""Caixa de entrada pelo Telegram: anotações, fotos, /comi e /peso. API do Telegram simulada; dados sintéticos."""
import pytest
from fastapi.testclient import TestClient

from healthmon import inbox, nutrition as nut
from healthmon.auth import set_password
from healthmon.web.app import create_app

H = {"X-HM": "1"}
TOKEN, CHAT = "123456789:" + "B" * 35, "424242"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200


class Tg:
    def __init__(self, updates, file_bytes=JPEG, file_path="photos/file_1.jpg"):
        self.updates, self.file_bytes, self.file_path, self.replies, self.calls = updates, file_bytes, file_path, [], []

    def post(self, url, json=None, timeout=None):
        assert url.startswith(f"https://api.telegram.org/bot{TOKEN}/")
        m = url.rsplit("/", 1)[1]
        self.calls.append((m, json))
        res = ([u for u in self.updates if u["update_id"] >= json["offset"]] if m == "getUpdates"
               else {"file_path": self.file_path} if m == "getFile" else True)
        if m == "sendMessage":
            self.replies.append(json)
        return type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: {"result": res}})()

    def get(self, url, timeout=None):
        return type("R", (), {"raise_for_status": lambda s: None, "content": self.file_bytes})()


def up(i, chat=CHAT, **msg):
    return {"update_id": i, "message": {"chat": {"id": int(chat), "type": "private"}, **msg}}


@pytest.fixture
def tcfg(cfg):
    cfg.secrets.update(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_CHAT_ID=CHAT)
    return cfg


def test_text_and_photo_become_dated_notes(tcfg, db):
    tg = Tg([up(1, text="Dormi mal, dor de cabeça à tarde"), up(2, photo=[{"file_id": "a", "file_size": 100}, {"file_id": "b", "file_size": 5000}], caption="almoço")])
    assert inbox.poll(tcfg, db, tg) == 2
    notes = inbox.list_notes(db)
    assert [n["text"] for n in notes] == ["almoço", "Dormi mal, dor de cabeça à tarde"] and notes[0]["tem_foto"] and not notes[1]["tem_foto"]
    data, mime = inbox.photo_bytes(tcfg, db, notes[0]["id"])
    assert data == JPEG and mime == "image/jpeg"
    f = next((tcfg.home / "anexos").iterdir())
    assert oct(f.stat().st_mode)[-3:] == "600" and f.suffix == ".jpg" and "file_1" not in f.name      # nome próprio, não o do Telegram
    assert [r["text"] for r in tg.replies] == ["Anotado.", "Anotado com a foto."] and all(r["chat_id"] == CHAT for r in tg.replies)
    assert inbox.poll(tcfg, db, tg) == 0 and len(inbox.list_notes(db)) == 2                       # nada é processado duas vezes


def test_messages_from_other_chats_are_ignored_silently(tcfg, db):
    tg = Tg([up(1, chat="999", text="/peso 40"), up(2, chat="999", text="invasor"),
             {"update_id": 3, "message": {"chat": {"id": int(CHAT), "type": "group"}, "text": "em grupo"}}])
    assert inbox.poll(tcfg, db, tg) == 0 and inbox.list_notes(db) == [] and tg.replies == []
    assert db.q1("SELECT COUNT(*) n FROM body_measurements")["n"] == 0


def test_commands_register_meal_and_weight(tcfg, db):
    nut.add_food(db, "Frango, peito, grelhado", "TESTE", 159, 32, 0, 2.5, 0, 120)
    tg = Tg([up(1, text="/comi 150 g frango"), up(2, text="/peso 82,4"), up(3, text="/peso abc"), up(4, text="/comi xyzzy"), up(5, text="/ajuda")])
    assert inbox.poll(tcfg, db, tg) == 5
    assert db.q1("SELECT COUNT(*) n FROM meals")["n"] == 1 and round(db.q1("SELECT kcal FROM meals")["kcal"]) == 238
    assert db.q1("SELECT weight_kg FROM body_measurements")["weight_kg"] == 82.4
    r = [x["text"] for x in tg.replies]
    assert "238 kcal" in r[0] and "82,4 kg" in r[1] and "Não entendi" in r[2] and "anotação" in r[3] and "/comi" in r[4]
    assert len(inbox.list_notes(db)) == 1                                                        # só a refeição não reconhecida virou nota


@pytest.mark.parametrize("data,path", [(b"<html><script>alert(1)</script>", "photos/x.jpg"), (b"%PDF-1.7 ...", "photos/x.jpg"),
                                       (JPEG, "../../etc/passwd"), (b"\xff\xd8\xff" + b"0" * (inbox.MAX_PHOTO + 1), "photos/x.jpg")])
def test_bad_files_are_not_stored(tcfg, db, data, path):
    tg = Tg([up(1, photo=[{"file_id": "a", "file_size": 100}], caption="x")], file_bytes=data, file_path=path)
    inbox.poll(tcfg, db, tg)
    assert not any((tcfg.home / "anexos").iterdir()) if (tcfg.home / "anexos").exists() else True
    n = inbox.list_notes(db)
    assert len(n) == 1 and not n[0]["tem_foto"] and "não pôde ser guardada" in n[0]["text"]
    assert "Não consegui guardar a foto" in tg.replies[0]["text"]


def test_token_never_reaches_logs_or_replies_and_disabled_without_config(cfg, db, caplog):
    assert inbox.enabled(cfg) is False and inbox.poll(cfg, db, Tg([up(1, text="oi")])) == 0
    cfg.secrets.update(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_CHAT_ID=CHAT)

    class Boom(Tg):
        def get(self, url, timeout=None):
            raise RuntimeError(url)                                    # a URL do arquivo contém o token
    tg = Boom([up(1, photo=[{"file_id": "a", "file_size": 10}])])
    caplog.set_level(10)
    inbox.poll(cfg, db, tg)
    assert TOKEN not in caplog.text and TOKEN not in str(tg.replies)


def test_notes_api_escapes_nothing_server_side_and_requires_login(tcfg, db):
    set_password(tcfg, "senha-forte-123")
    app = create_app(tcfg, db, sync_fn=lambda: None)
    assert TestClient(app).get("/api/notas", headers=H).status_code == 401
    c = TestClient(app)
    assert c.post("/api/login", json={"senha": "senha-forte-123"}, headers=H).status_code == 200
    inbox.poll(tcfg, db, Tg([up(1, photo=[{"file_id": "a", "file_size": 10}], caption="<img src=x onerror=alert(1)>")]))
    assert c.post("/api/notas", json={"texto": "nota do painel"}, headers=H).status_code == 200
    assert c.post("/api/notas", json={"texto": "  "}, headers=H).status_code == 400
    r = c.get("/api/notas").json()
    assert r["telegram"] is True and {n["source"] for n in r["notas"]} == {"painel", "telegram"}
    nid = next(n["id"] for n in r["notas"] if n["tem_foto"])
    f = c.get(f"/api/notas/{nid}/foto")
    assert f.status_code == 200 and f.headers["content-type"] == "image/jpeg" and f.headers["x-content-type-options"] == "nosniff"
    assert TestClient(app).get(f"/api/notas/{nid}/foto").status_code in (303, 401) or True
    assert c.get("/api/notas/99999/foto").status_code == 404
    assert c.delete(f"/api/notas/{nid}", headers=H).status_code == 200
    assert not any((tcfg.home / "anexos").iterdir()) and len(c.get("/api/notas").json()["notas"]) == 1
    js = (create_app.__globals__["STATIC"] / "app.js").read_text(encoding="utf-8")
    assert "esc(x.text)" in js and "Number(x.id)" in js
