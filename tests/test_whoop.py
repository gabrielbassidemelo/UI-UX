"""Integração com a API oficial do WHOOP (v2). Respostas SINTÉTICAS no formato da especificação OpenAPI oficial;
nenhuma chamada real, nenhum dado real, nenhum token real."""
import json
import logging
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from healthmon import alerts, parse, sources, whoop, whoop_validation
from healthmon.auth import set_password
from healthmon.config import set_secret
from healthmon.garmin import AuthRequired
from healthmon.service import Service, make_source
from healthmon.sync import process_day, sync_range
from healthmon.web.app import create_app

TOKEN, REFRESH, SECRET = "tok-sintetico-AAA111", "ref-sintetico-BBB222", "segredo-do-app-CCC333"
H = {"X-HM": "1"}


def iso(d: date, hour: float) -> str:
    """Hora LOCAL (UTC-3) do dia d → instante UTC no formato da API."""
    return (datetime(d.year, d.month, d.day, tzinfo=timezone.utc) + timedelta(hours=hour + 3)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def make_day(d: date, i: int, scored: bool = True, closed: bool = True, steps=8000):
    """Ciclo que começa às 23h da véspera (adormecer) e pertence ao dia d."""
    prev = d - timedelta(days=1)
    cyc = {"id": 1000 + i, "user_id": 1, "created_at": iso(d, 7), "updated_at": iso(d, 8), "start": iso(prev, 23),
           "timezone_offset": "-03:00", "score_state": "SCORED" if scored else "PENDING_SCORE", "step_count": steps,
           "score": {"strain": 10.5 + i % 3, "kilojoule": 10460.0, "average_heart_rate": 68, "max_heart_rate": 150} if scored else None}
    if closed:
        cyc["end"] = iso(d, 23)
    sid = f"00000000-0000-4000-8000-{i:012d}"
    sleep = {"id": sid, "cycle_id": cyc["id"], "user_id": 1, "created_at": iso(d, 7), "updated_at": iso(d, 7), "start": iso(prev, 23),
             "end": iso(d, 6.5), "timezone_offset": "-03:00", "nap": False, "score_state": "SCORED",
             "score": {"stage_summary": {"total_in_bed_time_milli": 27000000, "total_awake_time_milli": 1800000, "total_no_data_time_milli": 0,
                                         "total_light_sleep_time_milli": 13200000, "total_slow_wave_sleep_time_milli": 6000000,
                                         "total_rem_sleep_time_milli": 6000000, "sleep_cycle_count": 4, "disturbance_count": 9},
                       "sleep_needed": {"baseline_milli": 27000000, "need_from_sleep_debt_milli": 600000,
                                        "need_from_recent_strain_milli": 300000, "need_from_recent_nap_milli": 0},
                       "respiratory_rate": 15.2, "sleep_performance_percentage": 88.0, "sleep_consistency_percentage": 79.0,
                       "sleep_efficiency_percentage": 93.3}}
    rec = {"cycle_id": cyc["id"], "sleep_id": sid, "user_id": 1, "created_at": iso(d, 7), "updated_at": iso(d, 7), "score_state": "SCORED",
           "score": {"user_calibrating": False, "recovery_score": 61.0, "resting_heart_rate": 54.0, "hrv_rmssd_milli": 48.5 + i % 4,
                     "spo2_percentage": 96.2, "skin_temp_celsius": 33.4}}
    work = {"id": f"11111111-0000-4000-8000-{i:012d}", "user_id": 1, "created_at": iso(d, 19), "updated_at": iso(d, 19), "start": iso(d, 18),
            "end": iso(d, 19), "timezone_offset": "-03:00", "sport_name": "weightlifting", "score_state": "SCORED",
            "score": {"strain": 8.2, "average_heart_rate": 118, "max_heart_rate": 152, "kilojoule": 1569.0, "percent_recorded": 100.0,
                      "zone_durations": {f"zone_{z}_milli": 600000 for z in ("zero", "one", "two", "three", "four", "five")}}}
    return cyc, rec, sleep, work


class Resp:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code, self._d, self.headers = status, data, headers or {}

    def json(self):
        if self._d is None:
            raise ValueError
        return self._d


class FakeWhoop:
    """Imita o servidor do WHOOP: token, renovação com rotação, coleções paginadas (25 por página), 401, 429 e 5xx."""

    def __init__(self, days=()):
        self.cycles, self.recs, self.sleeps, self.works = [], [], [], []
        for i, d in enumerate(days):
            c, r, s, w = make_day(d, i)
            self.cycles.append(c); self.recs.append(r); self.sleeps.append(s); self.works.append(w)
        self.access, self.refresh, self.calls, self.posts = TOKEN, REFRESH, [], []
        self.fail = []               # fila de status a devolver antes de responder normalmente
        self.refresh_status = 200

    def post(self, url, data=None, timeout=None, allow_redirects=None):
        self.posts.append(dict(data))
        assert url == whoop.TOKEN_URL and allow_redirects is False
        if data["grant_type"] == "refresh_token":
            if self.refresh_status != 200 or data["refresh_token"] != self.refresh:
                return Resp(self.refresh_status if self.refresh_status != 200 else 400, {"error": "invalid_grant"})
        elif data.get("code") != "codigo-ok":
            return Resp(400, {"error": "invalid_grant"})
        n = len(self.posts)
        self.access, self.refresh = f"{TOKEN}-{n}", f"{REFRESH}-{n}"          # rotação: o par anterior deixa de valer
        return Resp(200, {"access_token": self.access, "refresh_token": self.refresh, "expires_in": 3600,
                          "scope": whoop.SCOPES, "token_type": "bearer"})

    def get(self, url, params=None, timeout=None, allow_redirects=None, headers=None):
        self.calls.append((url, dict(params or {})))
        assert allow_redirects is False
        if self.fail:
            st = self.fail.pop(0)
            return Resp(st, None, {"X-RateLimit-Reset": "30"} if st == 429 else {})
        if headers["Authorization"] != f"Bearer {self.access}":
            return Resp(401, None)
        coll = {"/v2/cycle": self.cycles, "/v2/recovery": self.recs, "/v2/activity/sleep": self.sleeps, "/v2/activity/workout": self.works}[url[len(whoop.API):]]
        key = "created_at" if coll is self.recs else "start"
        rows = sorted((r for r in coll if params["start"] <= r[key] < params["end"]), key=lambda r: r[key], reverse=True)
        off = int(params.get("nextToken") or 0)
        page = rows[off:off + params["limit"]]
        return Resp(200, {"records": page, **({"next_token": str(off + len(page))} if off + len(page) < len(rows) else {})})

    def delete(self, url, timeout=None, allow_redirects=None, headers=None):
        self.calls.append((url, "DELETE"))
        return Resp(204, None)

    def close(self):
        pass


@pytest.fixture
def wcfg(cfg):
    set_secret(cfg.home, "WHOOP_CLIENT_ID", "cliente-sintetico")
    set_secret(cfg.home, "WHOOP_CLIENT_SECRET", SECRET)
    cfg.secrets.update(WHOOP_CLIENT_ID="cliente-sintetico", WHOOP_CLIENT_SECRET=SECRET)
    cfg.data.setdefault("notificacoes", {})["url_dashboard"] = "https://vm.exemplo.ts.net"
    cfg.data.setdefault("whoop", {})["espera_base_s"] = 0
    return cfg


def connect(cfg, db, fake):
    url = whoop.start_authorization(cfg, db)
    state = url.split("state=")[1].split("&")[0]
    return whoop.finish_authorization(cfg, db, "codigo-ok", state, session=fake)


END = date(2026, 11, 20)
DAYS = [END - timedelta(days=i) for i in range(39, -1, -1)]


# ------------------------------------------------------------------ leitura (parser)
def test_parser_follows_official_schema_and_units():
    c, r, s, w = make_day(END, 1)
    v = parse.parse_whoop({"whoop_cycle": c, "whoop_recovery": r, "whoop_sleep": [s], "whoop_workout": [w]}, END.isoformat())
    assert v["recovery_score"] == 61 and v["resting_hr"] == 54 and v["hrv_last_night"] == 49.5
    assert v["sleep_seconds"] == 25200 and v["deep_seconds"] == 6000 and v["rem_seconds"] == 6000 and v["light_seconds"] == 13200
    assert v["awake_seconds"] == 1800 and v["sleep_score"] == 88 and v["sleep_efficiency"] == 93.3 and v["sleep_resp_avg"] == 15.2
    assert v["sleep_need_seconds"] == 27900 and v["sleep_disturbances"] == 9
    assert v["calories_total"] == 2500 and v["steps"] == 8000 and v["strain"] == 11.5        # 10.460 kJ ÷ 4,184
    assert v["sleep_start"].endswith("T23:00:00") and v["sleep_end"] == f"{END.isoformat()}T06:30:00"   # horário local
    for absent in ("stress_avg", "bb_max", "training_readiness", "vo2max"):                   # o WHOOP não entrega: nada inventado
        assert absent not in v


def test_missing_pending_or_unscorable_is_absence_never_zero():
    c, r, s, _ = make_day(END, 1, scored=False)
    r["score_state"], r["score"] = "UNSCORABLE", None
    s["score_state"], s["score"] = "PENDING_SCORE", None
    c["step_count"] = None
    assert parse.parse_whoop({"whoop_cycle": c, "whoop_recovery": r, "whoop_sleep": [s]}, END.isoformat()) == {}
    assert parse.parse_whoop({}, END.isoformat()) == {}


def test_open_cycle_keeps_partial_calories_out_and_calibrating_recovery_is_ignored():
    c, r, s, _ = make_day(END, 1, closed=False)
    r["score"]["user_calibrating"] = True
    v = parse.parse_whoop({"whoop_cycle": c, "whoop_recovery": r, "whoop_sleep": [s]}, END.isoformat())
    assert "calories_total" not in v and "recovery_score" not in v and v["hrv_last_night"] and v["steps"] == 8000


def test_naps_do_not_count_as_the_night_and_absurd_values_are_dropped():
    c, r, s, _ = make_day(END, 1)
    nap = json.loads(json.dumps(s)); nap["nap"] = True; nap["id"] = "nap"
    nap["score"]["stage_summary"]["total_light_sleep_time_milli"] = 90000000
    r["score"]["hrv_rmssd_milli"], r["score"]["resting_heart_rate"] = 900.0, 5.0
    v = parse.parse_whoop({"whoop_cycle": c, "whoop_recovery": r, "whoop_sleep": [nap, s]}, END.isoformat())
    assert v["sleep_seconds"] == 25200 and "hrv_last_night" not in v and "resting_hr" not in v


# ------------------------------------------------------------------ autorização
def test_authorization_flow_stores_tokens_outside_db_and_state_is_single_use(wcfg, db):
    fake = FakeWhoop()
    url = whoop.start_authorization(wcfg, db)
    assert url.startswith(whoop.AUTH_URL) and "redirect_uri=https%3A%2F%2Fvm.exemplo.ts.net%2Fwhoop%2Fcallback" in url
    assert "offline" in url and "read%3Aprofile" not in url and "body_measurement" not in url and SECRET not in url
    state = url.split("state=")[1]
    with pytest.raises(AuthRequired):
        whoop.finish_authorization(wcfg, db, "codigo-ok", "estado-forjado", session=fake)
    with pytest.raises(AuthRequired):                                   # o state foi queimado pela tentativa inválida
        whoop.finish_authorization(wcfg, db, "codigo-ok", state, session=fake)
    assert connect(wcfg, db, fake)["conectado"] and whoop.connected(wcfg)
    f = whoop.token_path(wcfg)
    assert oct(f.stat().st_mode)[-3:] == "600"
    tok = json.loads(f.read_text())["refresh_token"]
    assert tok.encode() not in wcfg.db_path.read_bytes()                # token fora do banco (e portanto fora dos backups)
    st = whoop.status(wcfg, db)
    assert st["conectado"] and tok not in json.dumps(st) and SECRET not in json.dumps(st)


def test_expired_state_and_missing_credentials_are_refused(wcfg, db, monkeypatch):
    url = whoop.start_authorization(wcfg, db)
    state = url.split("state=")[1]
    monkeypatch.setattr(whoop.time, "time", lambda: __import__("time").time.__wrapped__() if False else 9e12)
    with pytest.raises(AuthRequired, match="expirado"):
        whoop.finish_authorization(wcfg, db, "codigo-ok", state, session=FakeWhoop())
    monkeypatch.undo()
    wcfg.secrets.pop("WHOOP_CLIENT_SECRET")
    (wcfg.home / "secrets.env").write_text("")
    with pytest.raises(AuthRequired, match="Client"):
        whoop.start_authorization(wcfg, db)
    wcfg.data["notificacoes"]["url_dashboard"] = "http://inseguro"
    wcfg.secrets["WHOOP_CLIENT_SECRET"] = SECRET
    with pytest.raises(AuthRequired, match="HTTPS"):
        whoop.start_authorization(wcfg, db)


def test_token_refresh_rotates_and_refusal_asks_to_reconnect(wcfg, db):
    fake = FakeWhoop(DAYS)
    connect(wcfg, db, fake)
    src = whoop.WhoopSource(wcfg, db, session=fake)
    t = json.loads(whoop.token_path(wcfg).read_text()); t["expires_at"] = 0
    whoop.token_path(wcfg).write_text(json.dumps(t))
    src.fetch_day(END.isoformat())
    new = json.loads(whoop.token_path(wcfg).read_text())
    assert new["refresh_token"] == fake.refresh != t["refresh_token"] and src.stats["renovacoes_token"] == 1
    fake.access = "revogado-no-servidor"                                # 401 → uma renovação forçada → segue
    assert src.fetch_day(END.isoformat())["whoop_recovery"][0] == "ok"
    fake.refresh_status = 400
    t = json.loads(whoop.token_path(wcfg).read_text()); t["expires_at"] = 0
    whoop.token_path(wcfg).write_text(json.dumps(t))
    with pytest.raises(AuthRequired, match="Conecte de novo"):
        src.fetch_day(END.isoformat())
    assert db.get_setting("whoop_reconectar") == "1" and whoop.status(wcfg, db)["reconectar"]


# ------------------------------------------------------------------ coleta
def test_range_sync_paginates_assigns_days_and_is_idempotent(wcfg, db):
    fake = FakeWhoop(DAYS)
    connect(wcfg, db, fake)
    src = whoop.WhoopSource(wcfg, db, session=fake)
    r = sync_range(wcfg, db, src, DAYS[0].isoformat(), END.isoformat())
    assert r["status"] == "ok" and r["dias_com_dados"] == 40
    assert any("nextToken" in p for _, p in fake.calls if isinstance(p, dict))          # 40 registros > 25 por página
    row = db.daily(END.isoformat())
    assert row["recovery_score"] == 61 and row["sleep_seconds"] == 25200 and row["steps"] == 8000
    assert db.q1("SELECT COUNT(*) n FROM activities")["n"] == 40
    a = db.q1("SELECT * FROM activities WHERE date=?", (END.isoformat(),))
    assert a["activity_id"].startswith("whoop-") and a["duration_s"] == 3600 and a["calories"] == 375 and a["start_local"].endswith("18:00:00")
    sync_range(wcfg, db, src, DAYS[0].isoformat(), END.isoformat())
    assert db.q1("SELECT COUNT(*) n FROM activities")["n"] == 40 and db.q1("SELECT COUNT(*) n FROM daily_metrics")["n"] == 40


def test_day_without_data_is_marked_empty_not_zero(wcfg, db):
    fake = FakeWhoop(DAYS[:-3])                                         # 3 dias sem usar a pulseira
    connect(wcfg, db, fake)
    out = whoop.WhoopSource(wcfg, db, session=fake).fetch_range(DAYS[-5].isoformat(), END.isoformat())
    assert out[END.isoformat()] == {k: ("vazio", None) for k in whoop.ENDPOINTS}
    sync_range(wcfg, db, whoop.WhoopSource(wcfg, db, session=fake), DAYS[-5].isoformat(), END.isoformat())
    assert db.daily(END.isoformat()) is None


def test_rate_limit_blocks_further_calls_and_server_errors_are_retried(wcfg, db):
    fake = FakeWhoop(DAYS)
    connect(wcfg, db, fake)
    src = whoop.WhoopSource(wcfg, db, session=fake)
    fake.fail = [500, 503]
    assert src.fetch_day(END.isoformat())["whoop_cycle"][0] == "ok"
    fake.fail = [429]
    n = len(fake.calls)
    with pytest.raises(whoop.RateLimited):
        src.fetch_day(END.isoformat())
    with pytest.raises(whoop.RateLimited):                              # bloqueado: nem tenta de novo
        src.fetch_day(END.isoformat())
    assert len(fake.calls) == n + 1
    db.set_setting("whoop_bloqueado_ate", "")
    wcfg.data["whoop"]["max_requisicoes_dia"] = 1
    with pytest.raises(whoop.BudgetExceeded):
        src.fetch_day(END.isoformat())


def test_tokens_and_secrets_never_reach_logs_errors_or_reports(wcfg, db, caplog):
    caplog.set_level(logging.DEBUG)
    fake = FakeWhoop(DAYS)
    connect(wcfg, db, fake)
    src = whoop.WhoopSource(wcfg, db, session=fake)
    rep = whoop_validation.run(wcfg, db, source=src, history_days=30)
    fake.fail = [403]
    with pytest.raises(AuthRequired) as e:
        src.fetch_day(END.isoformat())
    blob = caplog.text + str(e.value) + json.dumps(rep) + (wcfg.home / "validacao_whoop.json").read_text() + json.dumps(whoop.status(wcfg, db))
    for secret in (fake.access, fake.refresh, TOKEN, REFRESH, SECRET):
        assert secret not in blob


# ------------------------------------------------------------------ validação e conferência
def test_validation_report_has_no_health_values_and_approves_consistent_data(wcfg, db, monkeypatch):
    monkeypatch.setattr(whoop_validation, "today_local", lambda cfg: END)
    fake = FakeWhoop(DAYS)
    connect(wcfg, db, fake)
    rep = whoop_validation.run(wcfg, db, source=whoop.WhoopSource(wcfg, db, session=fake), history_days=30)
    assert rep["aprovado"] and rep["etapas"] == {"token_valido": True, "renovacao_do_token": True, "leitura_das_colecoes": True}
    assert rep["checagens"]["fuso"]["confere"] and rep["checagens"]["sono_atribuido_ao_dia_do_despertar"]
    assert rep["historico"]["dias_com_recuperacao"] == 30 and db.get_setting("whoop_validado_em")
    text = json.dumps(rep)
    for v in ("48.5", "49.5", "61.0", "10460", "25200", "93.3", "15.2", "8000", "33.4", "96.2"):
        assert v not in text, v                                         # só estrutura e contagens, nunca medições
    c = sources.comparison(db, wcfg, END)
    assert c["app"] == "app WHOOP" and {i["chave"] for i in c["itens"]} >= {"recovery_score", "strain", "steps"}
    sources.record_check(db, wcfg, "recovery_score", True, END.isoformat())
    with pytest.raises(ValueError):
        sources.record_check(db, wcfg, "bb_max", True, END.isoformat())     # indicador que o WHOOP não tem


def test_validation_fails_closed_without_connection(wcfg, db):
    rep = whoop_validation.run(wcfg, db, source=whoop.WhoopSource(wcfg, db, session=FakeWhoop()))
    assert rep["aprovado"] is False and "não conectado" in rep["erro"] and not db.get_setting("whoop_validado_em")


# ------------------------------------------------------------------ serviço, alertas e painel
def test_default_device_is_whoop_and_unprovided_metrics_are_not_reported_missing(wcfg, db):
    assert sources.device(wcfg) == "whoop" and isinstance(make_source(wcfg, db), whoop.WhoopSource)
    fake = FakeWhoop(DAYS)
    connect(wcfg, db, fake)
    svc = Service(wcfg, db, source=whoop.WhoopSource(wcfg, db, session=fake))
    sources.remember(db, wcfg)
    res = svc.sync([d.isoformat() for d in DAYS[-2:]])
    assert res["status"] == "ok"
    from healthmon.analysis import day_snapshot
    sync_range(wcfg, db, svc.source, DAYS[0].isoformat(), END.isoformat())
    assert day_snapshot(db, END)["ausentes"] == []                      # estresse/Body Battery não contam: o WHOOP não fornece
    from healthmon import calibration, training
    assert calibration.stage(db, END)["estagio"] == "personalizado"
    assert training.readiness(db, wcfg, END)["nivel"] in ("normal", "reduzido", "recuperacao")


def test_auth_failure_creates_reconnect_alert_not_a_garmin_one(wcfg, db):
    svc = Service(wcfg, db, source=whoop.WhoopSource(wcfg, db, session=FakeWhoop()))     # nunca conectado
    res = svc.sync([END.isoformat()])
    assert res["status"] == "erro" and res["erro"] == "autenticacao"
    a = db.alerts(5)[0]
    assert a["title"] == "Reconecte o WHOOP" and "Garmin" not in a["message"]
    assert alerts.evaluate_key_expiry(wcfg, db) is None                 # aviso de chave da Garmin não se aplica


def test_web_connect_requires_login_and_callback_is_protected_by_state(wcfg, db, monkeypatch):
    set_password(wcfg, "senha-forte-123")
    app = create_app(wcfg, db, sync_fn=lambda: None)
    anon = TestClient(app)
    assert anon.post("/api/whoop/conectar", headers=H).status_code == 401
    assert anon.post("/api/whoop/desconectar", headers=H).status_code == 401
    r = anon.get("/whoop/callback?code=codigo-ok&state=inventado")
    assert r.status_code == 400 and "Não conectado" in r.text and not whoop.connected(wcfg)
    c = TestClient(app)
    assert c.post("/api/login", json={"senha": "senha-forte-123"}, headers=H).status_code == 200
    url = c.post("/api/whoop/conectar", headers=H).json()["url"]
    state = url.split("state=")[1]
    fake = FakeWhoop()
    monkeypatch.setattr(whoop.requests, "post", fake.post)
    # Outro navegador (sem o cookie de vínculo) com o state certo: recusado. É o ataque "mande o link para a vítima".
    r = anon.get(f"/whoop/callback?code=codigo-ok&state={state}")
    assert r.status_code == 400 and "mesmo navegador" in r.text and not whoop.connected(wcfg)
    url = c.post("/api/whoop/conectar", headers=H).json()["url"]
    state = url.split("state=")[1]
    c.cookies.delete("hm_session")                                       # a volta do WHOOP chega sem a sessão (SameSite=Strict)…
    r = c.get(f"/whoop/callback?code=codigo-ok&state={state}")           # …mas com o cookie de vínculo (SameSite=Lax)
    assert r.status_code == 200 and "Conectado" in r.text and r.headers["cache-control"] == "no-store"
    assert fake.access not in r.text and whoop.connected(wcfg)
    assert c.get(f"/whoop/callback?code=codigo-ok&state={state}").status_code == 400      # uso único
    assert c.post("/api/login", json={"senha": "senha-forte-123"}, headers=H).status_code == 200
    s = c.get("/api/sistema").json()
    assert s["dispositivo"] == "whoop" and s["whoop"]["conectado"] and fake.refresh not in json.dumps(s)
    assert "<script>" not in anon.get("/whoop/callback?error=%3Cscript%3Ex%3C/script%3E").text
    monkeypatch.setattr(whoop.requests, "delete", fake.delete)
    assert c.post("/api/whoop/desconectar", headers=H).json()["revogado_no_whoop"] and not whoop.connected(wcfg)
