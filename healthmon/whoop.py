"""Fonte de dados: API oficial do WHOOP (v2), conforme a especificação OpenAPI publicada em
developer.whoop.com (lida em 09/12/2026).

Autorização (OAuth 2.0, fluxo de código de autorização):
  1. Você cria um app no painel de desenvolvedores do WHOOP e grava o Client ID e o Client Secret no servidor
     (`healthmon definir-segredo WHOOP_CLIENT_ID` e `WHOOP_CLIENT_SECRET`; digitação oculta).
  2. No painel do healthmon, "Conectar WHOOP" abre a página de consentimento do WHOOP.
  3. O WHOOP devolve um código para `<url do painel>/whoop/callback`; o servidor troca o código por um token de
     acesso (curto) e um token de renovação (escopo `offline`).
Os tokens ficam em `$HEALTHMON_HOME/whoop_tokens.json` (600), fora do banco e portanto fora dos backups.
A cada renovação o WHOOP invalida o par anterior: a gravação é atômica e protegida por trava.

Escopos pedidos (o mínimo necessário): offline, read:recovery, read:cycles, read:sleep, read:workout.
Nome, e-mail e medidas corporais do perfil NÃO são pedidos.

O que a API entrega: ciclo fisiológico (Strain, energia em kJ, FC média e máxima, passos), recuperação
(pontuação, HRV RMSSD, FC de repouso, SpO2, temperatura da pele), sono (fases, desempenho, eficiência,
consistência, frequência respiratória) e treinos.
O que a API NÃO entrega (não é inventado): estresse, frequência cardíaca contínua, idade fisiológica
(Healthspan), VO2 máx., pressão arterial e ECG.

Limites publicados: 100 requisições por minuto e 10.000 por dia. O uso típico deste sistema é de algumas dezenas
por dia. Nenhum token, segredo ou valor de saúde é escrito em log.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests

from .config import Config, write_private_file
from .db import Database
from .garmin import AuthRequired

log = logging.getLogger(__name__)

API = "https://api.prod.whoop.com/developer"
AUTH_URL = "https://api.prod.whoop.com/oauth/oauth2/auth"
TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
SCOPES = "offline read:recovery read:cycles read:sleep read:workout"
COLLECTIONS = {"whoop_cycle": "/v2/cycle", "whoop_recovery": "/v2/recovery",
               "whoop_sleep": "/v2/activity/sleep", "whoop_workout": "/v2/activity/workout"}
ENDPOINTS = list(COLLECTIONS)
NOT_IN_API = ["estresse", "frequência cardíaca contínua", "idade fisiológica (Healthspan)", "VO2 máx.",
              "pressão arterial", "ECG", "Body Battery (indicador da Garmin)"]
PAGE = 25
_lock = threading.Lock()


class RateLimited(RuntimeError):
    def __init__(self, retry_after: float | None):
        super().__init__("Limite de requisições do WHOOP atingido")
        self.retry_after = retry_after


class BudgetExceeded(RuntimeError):
    pass


class _flock:
    """Trava entre processos para tudo o que grava ou apaga os tokens (serviço e terminal rodam separados)."""

    def __init__(self, cfg: Config):
        self.path = cfg.home / ".whoop_tokens.lock"

    def __enter__(self):
        import fcntl
        self.f = open(self.path, "a")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        import fcntl
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


# ----------------------------------------------------------------------------- credenciais e tokens
def client_credentials(cfg: Config) -> tuple[str, str]:
    cid, sec = cfg.secret("WHOOP_CLIENT_ID"), cfg.secret("WHOOP_CLIENT_SECRET")
    if not cid or not sec:
        raise AuthRequired("Client ID e Client Secret do WHOOP não configurados no servidor "
                           "(healthmon definir-segredo WHOOP_CLIENT_ID / WHOOP_CLIENT_SECRET).")
    return cid, sec


def redirect_uri(cfg: Config) -> str:
    base = (cfg.get("notificacoes", "url_dashboard", "") or "").rstrip("/")
    if not base.startswith("https://"):
        raise AuthRequired("Defina o endereço HTTPS do painel ([notificacoes] url_dashboard) antes de conectar o WHOOP.")
    return base + "/whoop/callback"


def token_path(cfg: Config) -> Path:
    return cfg.home / "whoop_tokens.json"


def load_tokens(cfg: Config) -> dict[str, Any] | None:
    p = token_path(cfg)
    if not p.exists():
        return None
    try:
        t = json.loads(p.read_text(encoding="utf-8"))
        return t if isinstance(t, dict) and t.get("access_token") else None
    except ValueError:
        return None


def _save_tokens(cfg: Config, resp: dict[str, Any], previous: dict[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(resp, dict) or not resp.get("access_token"):
        raise AuthRequired("Resposta de token do WHOOP sem access_token.")
    t = {"access_token": resp["access_token"],
         "refresh_token": resp.get("refresh_token") or (previous or {}).get("refresh_token"),
         "expires_at": time.time() + max(0.0, min(86400.0, float(resp["expires_in"]) if resp.get("expires_in") is not None else 3600.0) - 60),
         "scope": resp.get("scope"), "obtido_em": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    tmp = token_path(cfg).with_name(f".whoop_tokens.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    write_private_file(tmp, json.dumps(t))
    os.replace(tmp, token_path(cfg))
    return t


def connected(cfg: Config) -> bool:
    t = load_tokens(cfg)
    return bool(t and t.get("refresh_token"))


def status(cfg: Config, db: Database | None = None) -> dict[str, Any]:
    """Estado da conexão, sem nenhum segredo."""
    t = load_tokens(cfg)
    out = {"credenciais_do_app": bool(cfg.secret("WHOOP_CLIENT_ID") and cfg.secret("WHOOP_CLIENT_SECRET")),
           "conectado": bool(t and t.get("refresh_token")), "conectado_em": (t or {}).get("obtido_em"),
           "escopos": (t or {}).get("scope")}
    try:
        out["url_de_retorno"] = redirect_uri(cfg)
    except AuthRequired as e:
        out["url_de_retorno"], out["pendencia"] = None, str(e)
    if db is not None:
        out["validado_em"] = db.get_setting("whoop_validado_em")
        out["reconectar"] = bool(db.get_setting("whoop_reconectar"))
    return out


# ----------------------------------------------------------------------------- fluxo OAuth
def _h(v: str) -> str:
    import hashlib
    return hashlib.sha256(v.encode()).hexdigest()


def start_authorization(cfg: Config, db: Database, nonce: str | None = None) -> str:
    """Gera o endereço de consentimento. O `state` é aleatório, de uso único e vale 10 minutos.
    `nonce` prende o pedido ao NAVEGADOR que o fez (o painel grava o mesmo valor num cookie): sem ele, quem
    recebesse o link de outra pessoa ligaria a própria pulseira à conta de quem gerou o link."""
    cid, _ = client_credentials(cfg)
    state = secrets.token_urlsafe(24)
    db.set_json("whoop_oauth_state", {"state": state, "expira": time.time() + 600, "nonce": _h(nonce) if nonce else None})
    return AUTH_URL + "?" + urlencode({"response_type": "code", "client_id": cid, "redirect_uri": redirect_uri(cfg),
                                       "scope": SCOPES, "state": state})


def cancel_authorization(db: Database) -> None:
    db.set_json("whoop_oauth_state", {})


def finish_authorization(cfg: Config, db: Database, code: str, state: str, session: Any = None,
                         nonce: str | None = None, require_nonce: bool = False) -> dict[str, Any]:
    saved = db.get_json("whoop_oauth_state", {}) or {}
    db.set_json("whoop_oauth_state", {})                      # uso único, mesmo em caso de falha
    if not state or not saved.get("state") or not secrets.compare_digest(str(state), str(saved["state"])) \
            or time.time() > float(saved.get("expira") or 0):
        raise AuthRequired("Pedido de conexão inválido ou expirado. Comece de novo pelo painel.")
    if (require_nonce or saved.get("nonce")) and not (nonce and saved.get("nonce")
                                                      and secrets.compare_digest(_h(nonce), str(saved["nonce"]))):
        raise AuthRequired("A autorização precisa terminar no mesmo navegador em que você tocou em Conectar WHOOP. "
                           "Comece de novo pelo painel, neste aparelho.")
    if not code or len(code) > 2000:
        raise AuthRequired("Código de autorização ausente.")
    cid, sec = client_credentials(cfg)
    r = (session or requests).post(TOKEN_URL, timeout=30, allow_redirects=False, data={
        "grant_type": "authorization_code", "code": code, "client_id": cid, "client_secret": sec,
        "redirect_uri": redirect_uri(cfg)})
    if r.status_code != 200:
        raise AuthRequired(f"O WHOOP recusou a troca do código (HTTP {r.status_code}).")
    with _lock, _flock(cfg):
        t = _save_tokens(cfg, r.json())
    if not t.get("refresh_token"):
        raise AuthRequired("O WHOOP não devolveu token de renovação (escopo offline). Refaça a conexão.")
    db.set_setting("whoop_reconectar", "")
    return {"conectado": True, "escopos": t.get("scope")}


def disconnect(cfg: Config, session: Any = None) -> dict[str, Any]:
    """Revoga o acesso no WHOOP (DELETE /v2/user/access) e apaga os tokens locais."""
    t = load_tokens(cfg)
    revoked = False
    if t:
        try:
            r = (session or requests).delete(API + "/v2/user/access", timeout=30, allow_redirects=False,
                                             headers={"Authorization": f"Bearer {t['access_token']}"})
            revoked = r.status_code in (200, 204)
        except requests.RequestException:
            revoked = False
    with _lock, _flock(cfg):
        token_path(cfg).unlink(missing_ok=True)
    return {"tokens_apagados": True, "revogado_no_whoop": revoked}


# ----------------------------------------------------------------------------- cliente
def _local(iso: str | None, offset: str | None) -> datetime | None:
    """Instante UTC da API → horário local do usuário naquele registro (campo timezone_offset)."""
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    off = (offset or "Z").strip()
    if off in ("Z", "z", ""):
        delta = timedelta(0)
    else:
        try:
            sign = -1 if off[0] == "-" else 1
            hh, mm = off.lstrip("+-").split(":")
            delta = sign * timedelta(hours=int(hh), minutes=int(mm))
        except (ValueError, IndexError):
            delta = timedelta(0)
    return (dt.astimezone(timezone.utc) + delta).replace(tzinfo=None)


def cycle_day(cycle: dict[str, Any]) -> str | None:
    """Dia a que o ciclo pertence. O ciclo fisiológico começa quando você adormece, então o dia é o do
    despertar: início local + 8 h (dormir às 23h de segunda → terça; dormir à 1h de terça → terça)."""
    st = _local(cycle.get("start"), cycle.get("timezone_offset"))
    return (st + timedelta(hours=8)).date().isoformat() if st else None


class WhoopSource:
    """Mesmo contrato das outras fontes: fetch_day(day) e fetch_range(start, end) → {dia: {endpoint: (status, payload)}}."""

    def __init__(self, cfg: Config, db: Database | None = None, session: Any = None):
        self.cfg, self.db = cfg, db
        self.http = session or requests.Session()
        self.stats = {"requisicoes": 0, "renovacoes_token": 0}

    # ---- token
    def _refresh(self, t: dict[str, Any]) -> dict[str, Any]:
        cid, sec = client_credentials(self.cfg)
        if not t.get("refresh_token"):
            raise AuthRequired("Sem token de renovação: conecte o WHOOP de novo pelo painel.")
        r = self.http.post(TOKEN_URL, timeout=30, allow_redirects=False, data={
            "grant_type": "refresh_token", "refresh_token": t["refresh_token"], "client_id": cid,
            "client_secret": sec, "scope": "offline"})
        self.stats["renovacoes_token"] += 1
        if r.status_code in (400, 401, 403):
            if self.db is not None:
                self.db.set_setting("whoop_reconectar", "1")
            raise AuthRequired("O WHOOP recusou a renovação do acesso. Conecte de novo pelo painel.")
        if r.status_code != 200:
            raise RuntimeError(f"Falha temporária ao renovar o acesso ao WHOOP (HTTP {r.status_code})")
        return _save_tokens(self.cfg, r.json(), t)

    def _token(self, force: bool = False) -> str:
        # Uma renovação por vez, também ENTRE processos (o serviço e um comando de terminal rodam em contêineres
        # diferentes): o WHOOP invalida o par anterior a cada renovação, então quem chega depois relê o arquivo.
        import fcntl
        with _lock, open(self.cfg.home / ".whoop_tokens.lock", "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                t = load_tokens(self.cfg)
                if not t:
                    raise AuthRequired("WHOOP não conectado. Abra o painel e toque em Conectar WHOOP.")
                stale = getattr(self, "_last_access", None)
                changed_elsewhere = force and stale is not None and t["access_token"] != stale
                if (force and not changed_elsewhere) or time.time() >= float(t.get("expires_at") or 0):
                    t = self._refresh(t)
                self._last_access = t["access_token"]
                return t["access_token"]
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)

    def connect(self) -> Any:
        self._token()
        return self

    # ---- orçamento e bloqueio por limite
    def _budget(self) -> None:
        if self.db is None:
            return
        until = self.db.get_setting("whoop_bloqueado_ate")
        if until and datetime.fromisoformat(until) > datetime.now(timezone.utc):
            raise RateLimited(None)
        cap = int(self.cfg.get("whoop", "max_requisicoes_dia", 2000))
        key = "whoop_req_" + datetime.now(timezone.utc).strftime("%Y%m%d")
        n = int(self.db.get_setting(key) or 0)
        if n >= cap:
            raise BudgetExceeded(f"Teto diário de {cap} requisições ao WHOOP atingido")
        self.db.set_setting(key, str(n + 1))

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        force = refreshed = False
        for attempt in range(4):
            self._budget()
            tok = self._token(force=force)
            force = False
            try:
                r = self.http.get(API + path, params=params, timeout=30, allow_redirects=False,
                                  headers={"Authorization": f"Bearer {tok}"})
            except requests.RequestException as e:
                if attempt == 3:
                    raise RuntimeError(f"Falha de rede ao consultar o WHOOP ({type(e).__name__})") from None
                time.sleep(float(self.cfg.get("whoop", "espera_base_s", 2)) * 2 ** attempt)
                continue
            self.stats["requisicoes"] += 1
            if r.status_code == 200:
                try:
                    return r.json()
                except ValueError:
                    raise RuntimeError("Resposta do WHOOP não é JSON") from None
            if r.status_code == 401 and not refreshed:
                force = refreshed = True                      # uma única renovação forçada
                continue
            if r.status_code in (401, 403):
                raise AuthRequired("O WHOOP recusou o acesso. Conecte de novo pelo painel.")
            if r.status_code == 429:
                wait = None
                try:
                    wait = float(r.headers.get("X-RateLimit-Reset") or r.headers.get("Retry-After") or 0) or None
                except ValueError:
                    pass
                if self.db is not None:
                    self.db.set_setting("whoop_bloqueado_ate", (datetime.now(timezone.utc)
                                        + timedelta(seconds=min(3600.0, max(60.0, wait or 60.0)))).isoformat())
                raise RateLimited(wait)
            if r.status_code >= 500 and attempt < 3:
                time.sleep(float(self.cfg.get("whoop", "espera_base_s", 2)) * 2 ** attempt)
                continue
            raise RuntimeError(f"WHOOP respondeu HTTP {r.status_code} em {path}")
        raise RuntimeError("Falha ao consultar o WHOOP")

    def _collection(self, path: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        token = None
        for _ in range(400):                                  # 400 páginas × 25 = 10.000 registros: teto de segurança
            params = {"limit": PAGE, "start": start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                      "end": end.strftime("%Y-%m-%dT%H:%M:%S.000Z")}
            if token:
                params["nextToken"] = token
            doc = self._get(path, params)
            recs = doc.get("records") if isinstance(doc, dict) else None
            out += [r for r in (recs or []) if isinstance(r, dict)]
            token = doc.get("next_token") if isinstance(doc, dict) else None
            if not token:
                break
        return out

    # ---- leitura
    def fetch_range(self, start: str, end: str) -> dict[str, dict[str, tuple[str, Any]]]:
        d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
        t0 = datetime(d0.year, d0.month, d0.day, tzinfo=timezone.utc) - timedelta(days=2)
        t1 = datetime(d1.year, d1.month, d1.day, tzinfo=timezone.utc) + timedelta(days=2)
        cycles = self._collection(COLLECTIONS["whoop_cycle"], t0, t1)
        recov = self._collection(COLLECTIONS["whoop_recovery"], t0, t1)
        sleeps = self._collection(COLLECTIONS["whoop_sleep"], t0, t1)
        works = self._collection(COLLECTIONS["whoop_workout"], t0, t1)
        by_cycle_day: dict[Any, str] = {}
        days: dict[str, dict[str, Any]] = {}
        cur = d0
        while cur <= d1:
            days[cur.isoformat()] = {"whoop_cycle": None, "whoop_recovery": None, "whoop_sleep": [], "whoop_workout": []}
            cur += timedelta(days=1)
        for c in cycles:
            d = cycle_day(c)
            if d is None:
                continue
            by_cycle_day[c.get("id")] = d
            if d in days and (days[d]["whoop_cycle"] is None or (c.get("start") or "") > (days[d]["whoop_cycle"].get("start") or "")):
                days[d]["whoop_cycle"] = c
        for r in recov:
            d = by_cycle_day.get(r.get("cycle_id"))
            if d in days and days[d]["whoop_cycle"] is not None and days[d]["whoop_cycle"].get("id") == r.get("cycle_id"):
                days[d]["whoop_recovery"] = r
        for s in sleeps:
            d = by_cycle_day.get(s.get("cycle_id"))
            if d is None:                                     # sono sem ciclo conhecido: dia do despertar
                en = _local(s.get("end"), s.get("timezone_offset"))
                d = en.date().isoformat() if en else None
            if d in days:
                days[d]["whoop_sleep"].append(s)
        for w in works:
            st = _local(w.get("start"), w.get("timezone_offset"))
            d = st.date().isoformat() if st else None         # treino: dia civil local em que começou
            if d in days:
                days[d]["whoop_workout"].append(w)
        out: dict[str, dict[str, tuple[str, Any]]] = {}
        for d, eps in days.items():
            out[d] = {k: (("ok", v) if v else ("vazio", None)) for k, v in eps.items()}
        return out

    def fetch_day(self, day: str) -> dict[str, tuple[str, Any]]:
        return self.fetch_range(day, day)[day]

    def close(self) -> None:
        try:
            self.http.close()
        except Exception:  # noqa: BLE001
            pass
