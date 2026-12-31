"""Caixa de entrada pelo Telegram: o que você manda para o SEU bot vira registro no painel.

- Texto comum ou foto (com ou sem legenda) → anotação datada (tabela `notes`; a foto fica em `anexos/` na pasta da conta).
- `/comi 150 g frango, 200 g arroz` → refeição do dia (mesmo leitor de texto do painel).
- `/peso 82,4` → pesagem do dia.
Só são aceitas mensagens da conversa configurada em `configurar-telegram` (TELEGRAM_CHAT_ID); qualquer outra é
ignorada sem resposta. Nenhuma imagem é analisada: a foto é só guardada. O que você envia passa pelos servidores
do Telegram. As fotos ficam fora do backup do banco (como os arquivos de exames).
"""
from __future__ import annotations

import logging
import re
import secrets
from datetime import date, datetime
from pathlib import Path
from typing import Any

import requests

from .config import Config, ensure_private_dir, write_private_file
from .db import Database, utcnow

log = logging.getLogger(__name__)
MAX_TEXT, MAX_PHOTO = 2000, 10 * 1024 * 1024
MAGIC = {b"\xff\xd8\xff": "jpg", b"\x89PNG\r\n\x1a\n": "png", b"RIFF": "webp"}
HELP = ("Recebo anotações e fotos e guardo no seu painel.\n/comi 150 g frango, 200 g arroz — registra a refeição\n"
        "/peso 82,4 — registra o peso\nQualquer outro texto ou foto vira anotação do dia.")


def enabled(cfg: Config) -> bool:
    return bool(cfg.secret("TELEGRAM_BOT_TOKEN") and cfg.secret("TELEGRAM_CHAT_ID"))


def attachments_dir(cfg: Config) -> Path:
    d = cfg.home / "anexos"
    ensure_private_dir(d)
    return d


def add_note(db: Database, day: str, text: str, photo: str | None = None, source: str = "telegram", hhmm: str | None = None) -> int:
    return db.insert("notes", {"date": day, "time": hhmm, "text": (text or "")[:MAX_TEXT], "photo": photo, "source": source,
                               "created_at": utcnow()})


def list_notes(db: Database, limit: int = 100) -> list[dict[str, Any]]:
    return db.q("SELECT id, date, time, text, photo IS NOT NULL AS tem_foto, source FROM notes ORDER BY date DESC, id DESC LIMIT ?", (limit,))


def photo_bytes(cfg: Config, db: Database, note_id: int) -> tuple[bytes, str] | None:
    r = db.q1("SELECT photo FROM notes WHERE id=?", (note_id,))
    if not r or not r["photo"] or not re.fullmatch(r"[0-9a-f]{24}\.(jpg|png|webp)", r["photo"]):
        return None
    f = attachments_dir(cfg) / r["photo"]
    return (f.read_bytes(), {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[f.suffix[1:]]) if f.is_file() else None


def delete_note(cfg: Config, db: Database, note_id: int) -> None:
    r = db.q1("SELECT photo FROM notes WHERE id=?", (note_id,))
    if r and r["photo"] and re.fullmatch(r"[0-9a-f]{24}\.(jpg|png|webp)", r["photo"]):
        (attachments_dir(cfg) / r["photo"]).unlink(missing_ok=True)
    db.x("DELETE FROM notes WHERE id=?", (note_id,))


def _api(cfg: Config, method: str, http: Any, **params) -> Any:
    r = http.post(f"https://api.telegram.org/bot{cfg.secret('TELEGRAM_BOT_TOKEN')}/{method}", json=params, timeout=30)
    r.raise_for_status()
    return r.json().get("result")


def _download_photo(cfg: Config, http: Any, sizes: list[dict]) -> str | None:
    best = max((s for s in sizes if isinstance(s, dict) and (s.get("file_size") or 0) <= MAX_PHOTO), key=lambda s: s.get("file_size") or 0, default=None)
    if not best:
        return None
    info = _api(cfg, "getFile", http, file_id=best["file_id"])
    path = (info or {}).get("file_path") or ""
    if not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}", path) or ".." in path:
        return None
    r = http.get(f"https://api.telegram.org/file/bot{cfg.secret('TELEGRAM_BOT_TOKEN')}/{path}", timeout=60)
    r.raise_for_status()
    data = r.content
    ext = next((e for m, e in MAGIC.items() if data.startswith(m)), None)        # confere o conteúdo, não o nome
    if ext is None or len(data) > MAX_PHOTO or (ext == "webp" and data[8:12] != b"WEBP"):
        return None
    name = f"{secrets.token_hex(12)}.{ext}"
    write_private_file(attachments_dir(cfg) / name, data)
    return name


def handle(cfg: Config, db: Database, msg: dict[str, Any], http: Any = requests) -> str | None:
    """Processa UMA mensagem já autenticada pela conversa. Devolve o texto da resposta."""
    from . import nutrition, profile
    now = datetime.now(cfg.tz)
    day, hhmm = now.date().isoformat(), now.strftime("%H:%M")
    text = str(msg.get("text") or msg.get("caption") or "").strip()[:MAX_TEXT]
    low = text.lower()
    if low in ("/start", "/ajuda", "/help"):
        return HELP
    if low.startswith("/comi"):
        body = text[5:].strip()
        if not body:
            return "Escreva o que comeu depois de /comi. Ex.: /comi 150 g frango grelhado, 200 g arroz cozido"
        try:
            r = nutrition.log_meal_text(db, day, body[:600], hhmm)
        except ValueError as e:
            add_note(db, day, text, hhmm=hhmm)
            return f"Não consegui registrar como refeição ({e}) Guardei como anotação."
        miss = r.get("nao_encontrados") or []
        return f"Refeição registrada: {round(r['total']['kcal'])} kcal." + (f" Não reconheci: {', '.join(miss)}." if miss else "")
    if low.startswith("/peso"):
        m = re.search(r"(\d{2,3}(?:[.,]\d{1,2})?)", text[5:])
        try:
            if not m:
                raise ValueError
            kg = float(m.group(1).replace(",", "."))
            profile.record_weight(db, day, kg, source="telegram")
        except ValueError:
            return "Não entendi o peso. Ex.: /peso 82,4"
        return f"Peso registrado: {str(kg).replace('.', ',')} kg."
    if text and not msg.get("photo"):
        from . import coach
        reply = coach.understand(db, cfg, text, date.fromisoformat(day))
        if reply:
            coach.say(db, date.fromisoformat(day), "voce", text, channel="telegram")
            coach.say(db, date.fromisoformat(day), "coach", reply, channel="telegram")
            return reply
    photo = None
    if isinstance(msg.get("photo"), list) and msg["photo"]:
        try:
            photo = _download_photo(cfg, http, msg["photo"])
        except Exception:  # noqa: BLE001 — falha de rede ou arquivo recusado: nada do token vai para log
            photo = None
        if photo is None:
            add_note(db, day, (text + " " if text else "") + "[foto não pôde ser guardada]", hhmm=hhmm)
            return "Não consegui guardar a foto (formato não aceito ou maior que 10 MB). Guardei só o texto."
    if not text and not photo:
        return "Só consigo guardar texto e fotos."
    add_note(db, day, text, photo, hhmm=hhmm)
    return "Anotado" + (" com a foto." if photo else ".")


def poll(cfg: Config, db: Database, http: Any = requests) -> int:
    """Busca mensagens novas do bot e processa as da conversa configurada. Devolve quantas foram processadas."""
    if not enabled(cfg):
        return 0
    chat = str(cfg.secret("TELEGRAM_CHAT_ID"))
    offset = int(db.get_setting("telegram_offset") or 0)
    ups = _api(cfg, "getUpdates", http, offset=offset, timeout=0, allowed_updates=["message"]) or []
    n = 0
    for u in ups[:50]:
        db.set_setting("telegram_offset", str(int(u.get("update_id", 0)) + 1))      # avança ANTES de processar: nada em laço
        msg = u.get("message")
        if not isinstance(msg, dict) or str((msg.get("chat") or {}).get("id")) != chat or (msg.get("chat") or {}).get("type") != "private":
            continue                                                               # outra conversa: ignorada em silêncio
        try:
            reply = handle(cfg, db, msg, http)
        except Exception as e:  # noqa: BLE001
            log.warning("Mensagem do Telegram não processada: %s", type(e).__name__)
            reply = "Não consegui processar essa mensagem."
        n += 1
        if reply:
            try:
                _api(cfg, "sendMessage", http, chat_id=chat, text=reply, disable_web_page_preview=True)
            except Exception:  # noqa: BLE001
                pass
    return n
