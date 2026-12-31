"""Coach do plano híbrido: só dados sintéticos."""
from datetime import date, timedelta

import pytest

from healthmon import coach, safety

START = coach.DEFAULT_START          # segunda, 04/01/2027


@pytest.fixture
def on(db, cfg, monkeypatch):
    """Plano ativo e triagem de perfil liberada (o bloqueio de segurança tem teste próprio)."""
    monkeypatch.setattr(safety, "screen", lambda *a, **k: {"bloqueios": {}})
    coach.activate(db, date(2026, 12, 31))
    return db


def do_week(db, w, version="completa", skip=0):
    monday = START + timedelta(days=7 * w)
    for i, (wd, k) in enumerate(coach.week_keys(version)):
        if i >= skip:
            coach.log(db, monday + timedelta(days=wd), k, "feito")


def test_ativa_na_segunda_e_antes_do_inicio_so_avisa(on, cfg):
    assert coach.start_date(on) == START
    t = coach.today(on, cfg, date(2027, 1, 2))
    assert t["estado"] == "antes" and "04/01" in t["texto"]
    with pytest.raises(ValueError):
        coach.activate(on, date(2027, 1, 2), date(2027, 1, 5))


def test_semana_tipo_e_versoes(on, cfg):
    assert [len(coach.planned("completa", d)) for d in range(7)] == [1, 1, 2, 0, 1, 1, 1]
    assert len(coach.week_keys("enxuta")) == 6 and len(coach.week_keys("minima")) == 5
    t = coach.today(on, cfg, START + timedelta(days=2))
    assert [s["chave"] for s in t["sessoes"]] == ["corrida", "forca_superior"]
    assert coach.today(on, cfg, START + timedelta(days=3))["estado"] == "descanso"


def test_semana_1_e_de_testes(on, cfg):
    txt = coach.day_text(on, cfg, START)
    assert "Segunda, semana 1 (testes)" in txt and "4 de sobra" in txt and "Agachamento ou leg press: 2 x 6 a 10 rep" in txt


def test_revisao_avanca_repete_e_volta(on, cfg):
    do_week(on, 0)                                   # 7 de 7
    assert coach.week_plan(on, 1)["linha"] == 1
    do_week(on, 1, skip=2)                           # 5 de 7
    w2 = coach.week_plan(on, 2)
    assert (w2["linha"], w2["decisao"], w2["feitas"]) == (1, "repete", 5)
    do_week(on, 2, skip=4)                           # 3 de 7
    w3 = coach.week_plan(on, 3)
    assert (w3["linha"], w3["decisao"], w3["versao"]) == (0, "volta", "minima")


def test_duas_semanas_abaixo_de_5_viram_versao_minima(on, cfg):
    do_week(on, 0)
    do_week(on, 1, skip=3)                           # 4
    coach.week_plan(on, 2)
    do_week(on, 2, skip=3)                           # 4
    assert coach.week_plan(on, 3)["versao"] == "minima"
    assert coach.today(on, cfg, START + timedelta(days=21))["versao"] == "minima"


def test_sem_relato_nao_conta_como_feito(on, cfg):
    w1 = coach.week_plan(on, 1)
    assert (w1["feitas"], w1["decisao"], w1["linha"]) == (0, "volta", 0)


def test_teste_de_corrida_define_a_entrada_e_o_teto(on, cfg):
    assert [coach._run_entry(m) for m in (None, 2, 3, 10, 11)] == [1, 1, 2, 2, 4]
    assert "corri 12 min" and coach.understand(on, cfg, "corri 12 min", START + timedelta(days=2)).startswith("Corrida registrada")
    do_week(on, 0)
    assert coach.week_plan(on, 1)["corrida"] == 4    # linha 5 da tabela
    for w in range(1, 9):
        do_week(on, w)
    assert coach.week_plan(on, 9)["corrida"] == coach.RUN_CAP


def test_corrida_nao_avanca_com_dor(on, cfg):
    do_week(on, 0)
    do_week(on, 1)
    coach.report_pain(on, START + timedelta(days=14), 2, "canela")     # manhã seguinte à corrida de domingo
    w2 = coach.week_plan(on, 2)
    assert (w2["linha"], w2["corrida"]) == (2, 1)


def test_carga_sobe_no_topo_da_faixa(on, cfg):
    for _ in range(3):
        on.insert("workout_sets", {"date": "2027-01-11", "exercise": "Supino", "set_no": 1, "reps": 10, "load_kg": 40,
                                   "rir": 3, "created_at": "x"})
    assert "suba para 42,5 kg" in coach.load_hint(on, "Supino", 10, 3, False, True)
    assert coach.load_hint(on, "Supino", 10, 3, False, False) == "mantenha 40 kg"
    on.insert("workout_sets", {"date": "2027-01-11", "exercise": "Terra romeno", "set_no": 1, "reps": 10, "load_kg": 60,
                               "rir": 3, "created_at": "x"})
    assert "65 kg" in coach.load_hint(on, "Terra romeno", 10, 3, True, True)
    assert "mantenha" in coach.load_hint(on, "Terra romeno", 10, 4, True, True)       # folga menor que a prevista


def _daily(db, day, hr, sleep_h):
    db.upsert_daily(day.isoformat(), {"resting_hr": hr, "sleep_seconds": sleep_h * 3600})


def test_sinais_amarelo_corta_volume_e_vermelho_descansa(on, cfg):
    do_week(on, 0)
    do_week(on, 1)
    day = START + timedelta(days=14)                 # segunda da semana 3 (linha 3: 3 séries)
    for i in range(2, 30):
        _daily(on, day - timedelta(days=i), 50, 7.5)
    _daily(on, day - timedelta(days=1), 56, 5.5)
    _daily(on, day, 57, 5.5)
    sg = coach.signs(on, day)
    assert (sg["amarelos"], sg["vermelhos"]) == (2, 0)
    t = coach.today(on, cfg, day)
    assert t["sinais"]["corte"] and "2 x 6 a 10" in t["sessoes"][0]["linhas"][0] and t["sessoes"][0]["min"] == 42
    assert coach.today(on, cfg, day + timedelta(days=2))["sinais"]["corte"]           # vale por 3 dias
    coach.report_pain(on, day, 5, "joelho")
    t = coach.today(on, cfg, day)
    assert t["estado"] == "descanso_forcado"
    assert coach.today(on, cfg, day + timedelta(days=1))["estado"] == "descanso_forcado"
    do_week(on, 2)
    assert coach.week_plan(on, 3)["decisao"] == "repete"                              # semana com vermelho não avança


def test_seguranca_vem_antes_do_plano(db, cfg, monkeypatch):
    coach.activate(db, date(2026, 12, 31))
    monkeypatch.setattr(safety, "screen", lambda *a, **k: {"bloqueios": {"treino_plano": "Complete a triagem."}})
    t = coach.today(db, cfg, START)
    assert t["estado"] == "bloqueado" and t["sessoes"] == []
    assert coach.understand(db, cfg, "estou com dor no peito", START) == coach.URGENT
    assert not coach.logs(db, START, START)


def test_conversa_registra_so_o_que_foi_dito(on, cfg):
    wed = START + timedelta(days=2)
    assert "Qual?" in coach.understand(on, cfg, "feito", wed)
    assert not coach.logs(on, wed, wed)
    assert "Falta: força superior" in coach.understand(on, cfg, "Feito corrida, esforço 6", wed)
    assert coach.logs(on, wed, wed)[(wed.isoformat(), "corrida")]["effort"] == 6
    assert "não se repõe" in coach.understand(on, cfg, "não deu", wed)
    assert coach.logs(on, wed, wed)[(wed.isoformat(), "forca_superior")]["status"] == "perdido"
    assert "já estão registrados" in coach.understand(on, cfg, "feito tudo", wed)
    assert "Dor acima de 3" in coach.understand(on, cfg, "dor 6 no joelho", wed)
    assert coach._pains(on, wed, wed)[wed.isoformat()]["text"] == "joelho"
    assert coach.understand(on, cfg, "sem dor", wed).startswith("Anotado: sem dor")
    assert "✓ Quarta: Corrida leve" in coach.understand(on, cfg, "semana", wed)
    assert "Versão mínima" in coach.understand(on, cfg, "versão mínima", wed)
    assert coach.understand(on, cfg, "qual a capital da França?", wed) is None


def test_espiar_amanha_nao_decide_a_semana_seguinte(on, cfg):
    sunday = START + timedelta(days=6)
    assert coach.understand(on, cfg, "amanhã", sunday).startswith("Amanhã:")
    assert "1" not in coach._state(on)["semanas"]


def test_chat_guarda_conversa_e_anota_o_que_nao_entende(on, cfg):
    r = coach.chat(on, cfg, "comprei um tênis novo", START)
    assert "anotação" in r
    assert on.q1("SELECT text, source FROM notes")["source"] == "coach"
    assert [m["role"] for m in coach.messages(on)] == ["voce", "coach"]


def test_manha_uma_vez_e_noite_so_com_pendencia(on, cfg):
    assert "Força inferior" in coach.morning(on, cfg, START)
    coach.morning(on, cfg, START)
    assert len(coach.messages(on)) == 1
    assert "Treinou hoje?" in coach.evening(on, cfg, START)
    assert coach.evening(on, cfg, START) is None                      # uma vez por dia
    coach.log(on, START + timedelta(days=1), "natacao", "feito")
    assert coach.evening(on, cfg, START + timedelta(days=1)) is None
    assert coach.evening(on, cfg, START + timedelta(days=3)) is None  # descanso


def test_segunda_traz_a_revisao_e_ciclo_termina(on, cfg):
    do_week(on, 0)
    assert "Semana passada: 7 de 7 sessões. Decisão: avançamos." in coach.morning(on, cfg, START + timedelta(days=7))
    for w in range(1, 12):
        do_week(on, w)
    assert coach.week_plan(on, 11)["linha"] == 11
    assert "30 min contínuos" in coach.day_text(on, cfg, START + timedelta(days=7 * 11 + 6))
    assert coach.today(on, cfg, START + timedelta(days=7 * 12))["estado"] == "concluido"


def test_inativo_nao_manda_nada(db, cfg):
    assert coach.morning(db, cfg, START) is None and coach.evening(db, cfg, START) is None
    assert coach.understand(db, cfg, "feito", START) is None
    assert coach.understand(db, cfg, "ativar plano", date(2027, 2, 3)).startswith("Plano ativado. Início na segunda, 08/02/2027")


# ------------------------------------------------------------------ integrações
H = {"X-HM": "1"}


def test_api_exige_login_e_conversa_pelo_painel(cfg, db, monkeypatch):
    from fastapi.testclient import TestClient
    from healthmon.auth import set_password
    from healthmon.web.app import create_app
    monkeypatch.setattr(safety, "screen", lambda *a, **k: {"bloqueios": {}})
    set_password(cfg, "senha-forte-123")
    c = TestClient(create_app(cfg, db, sync_fn=lambda: None))
    assert c.get("/api/coach", headers=H).status_code == 401
    assert c.post("/api/coach/mensagem", json={"texto": "feito"}, headers=H).status_code == 401
    assert c.post("/api/login", json={"senha": "senha-forte-123"}, headers=H).status_code == 200
    assert c.get("/api/coach", headers=H).json()["hoje"]["ativo"] is False
    assert c.post("/api/coach/ativar", json={"inicio": "2027-01-05"}, headers=H).status_code == 400      # terça
    assert c.post("/api/coach/ativar", json={}, headers=H).json()["ok"] is True
    j = c.get("/api/coach", headers=H).json()
    assert j["hoje"]["ativo"] and j["mensagens"][0]["role"] == "coach"
    assert c.post("/api/coach/mensagem", json={"texto": ""}, headers=H).status_code == 400
    r = c.post("/api/coach/mensagem", json={"texto": "<b>ajuda</b>"}, headers=H).json()["resposta"]
    assert "anotação" in r or "frases curtas" in r
    assert c.post("/api/coach/pausar", headers=H).json()["ok"] and not coach.active(db)


def test_telegram_fala_com_o_coach_e_o_resto_segue_como_anotacao(on, cfg):
    from healthmon import inbox
    monday = {"date": int(__import__("datetime").datetime(2027, 1, 4, 15, 0).timestamp())}
    assert inbox.handle(cfg, on, {**monday, "text": "ajuda"}).startswith("Sou o coach")
    assert inbox.handle(cfg, on, {**monday, "text": "comprei um tênis"}) == "Anotado."
    assert [m["channel"] for m in coach.messages(on)] == ["telegram", "telegram"]


def test_lembrete_da_noite_pelo_servico(on, cfg, monkeypatch):
    from healthmon import notify, service
    sent = []
    monkeypatch.setattr(notify, "send", lambda cfg_, subj, text, db_=None: sent.append((subj, text)) or [])
    monkeypatch.setattr(service, "today_local", lambda cfg_: START)
    svc = service.Service(cfg, on, source=None, scheduler=None)
    assert svc.job_coach_evening() == "enviado" and sent[0][0] == "Treinou hoje?"
    assert svc.job_coach_evening() == "nada"
    svc._coach_morning(START + timedelta(days=1))
    assert sent[-1] == ("Treino de hoje", "Terça, semana 1: Natação técnica (45 min)")      # nível mínimo: sem sinais de saúde


def test_disposicao_usa_a_escala_de_1_a_5(on, cfg):
    day = START + timedelta(days=10)
    for i in range(3):
        on.x("INSERT INTO checkins(date, energy) VALUES(?, ?)", ((day - timedelta(days=i)).isoformat(), 3))
    assert coach.signs(on, day)["sinais"] == []                       # 3 de 5 é normal, não é sinal
    on.x("UPDATE checkins SET energy=2")
    assert coach.signs(on, day)["sinais"][0]["cor"] == "amarelo"
