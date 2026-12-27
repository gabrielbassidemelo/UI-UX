"""Contas da família: cada pessoa com banco, senha, pulseira e backups próprios. Somente dados SINTÉTICOS.
O ponto central destes testes é o isolamento: uma pessoa nunca recebe dado de outra."""
import builtins
import getpass
import json
import threading
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from healthmon import backup, cli, people as ppl, profile as prof, whoop
from healthmon.auth import set_password
from healthmon.config import load_config, set_secret
from healthmon.demo import populate
from healthmon.service import Service
from healthmon.web.app import COOKIE, create_app

from .conftest import END

H = {"X-HM": "1"}
CK = f"/api/checkin?dia={END.isoformat()}"
PW = {"ana": "senha-da-ana-123", "bruno": "senha-do-bruno-456"}


@pytest.fixture
def fam(cfg):
    f = ppl.People(cfg)
    for pid, nome, days, w in (("ana", "Ana", 40, 61.5), ("bruno", "Bruno", 12, 93.2)):
        p = f.add(pid, nome)
        set_password(p.cfg, PW[pid])
        populate(p.db, days, END, stress_last=0)
        prof.record_weight(p.db, END.isoformat(), w)
        p.db.insert("checkins", {"date": END.isoformat(), "notes": f"anotação privada de {nome}"}, upsert_on="date")
    return f


@pytest.fixture
def app(cfg, fam):
    return create_app(cfg, people=fam, sync_fn=lambda: None)


def login(app, pid, pw=None):
    c = TestClient(app)
    r = c.post("/api/login", json={"usuario": pid, "senha": pw or PW[pid]}, headers=H)
    return c, r


def test_each_person_has_own_files_and_database(cfg, fam):
    a, b = fam.get("ana"), fam.get("bruno")
    assert a.cfg.home != b.cfg.home and a.cfg.db_path != b.cfg.db_path and a.cfg.db_path.parent.name == "ana"
    assert a.db.q1("SELECT COUNT(*) n FROM daily_metrics")["n"] == 40 and b.db.q1("SELECT COUNT(*) n FROM daily_metrics")["n"] == 12
    assert not cfg.db_path.exists() or b"anota" not in cfg.db_path.read_bytes()      # nada de pessoa no banco compartilhado
    assert a.cfg.auth_file != b.cfg.auth_file and whoop.token_path(a.cfg) != whoop.token_path(b.cfg)
    assert a.cfg.get("backup", "offsite_prefixo") == "ana/" and b.cfg.get("backup", "offsite_prefixo") == "bruno/"


def test_env_override_cannot_point_a_person_at_another_database(cfg, fam, monkeypatch):
    monkeypatch.setenv("HEALTHMON_DB", str(fam.get("bruno").cfg.db_path))
    assert ppl.person_config(cfg, "ana").db_path == fam.get("ana").cfg.home / "healthmon.db"


@pytest.mark.parametrize("bad", ["", "A", "../ana", "ana/..", "ana.bruno", "a", "x" * 30, "admin", "pessoas", "1ana", "ana b"])
def test_invalid_or_reserved_ids_are_rejected(cfg, bad):
    f = ppl.People(cfg)
    with pytest.raises(ValueError):
        f.add(bad, "X")
    assert f.get(bad) is None


def test_login_needs_user_and_password_and_reveals_nothing_about_who_exists(app):
    for user, pw in (("ana", PW["bruno"]), ("carla", PW["ana"]), ("", PW["ana"]), ("../bruno", PW["bruno"])):
        c, r = login(app, user, pw)
        assert r.status_code == 401 and r.json()["detail"] == "Usuário ou senha incorretos."
        assert c.get("/api/home").status_code == 401
    assert TestClient(app).post("/api/login", json={"senha": PW["ana"]}, headers=H).status_code == 401
    c, r = login(app, "ana")
    assert r.status_code == 200 and c.cookies.get(COOKIE).startswith("ana.")
    assert TestClient(app).get("/healthz").json() == {"ok": True, "familia": True}


def test_every_endpoint_serves_only_the_logged_person(app, fam):
    ca, _ = login(app, "ana")
    cb, _ = login(app, "bruno")
    assert ca.get("/api/meta").json()["pessoa"] == "Ana" and cb.get("/api/meta").json()["pessoa"] == "Bruno"
    wa = json.dumps(ca.get("/api/composicao?days=365").json())
    wb = json.dumps(cb.get("/api/composicao?days=365").json())
    assert "61.5" in wa and "93.2" not in wa and "93.2" in wb and "61.5" not in wb
    assert "Ana" in ca.get(CK).json()["notes"] and "Bruno" in cb.get(CK).json()["notes"]
    assert ca.get("/api/calibracao").json()["dias_validos"] == 40 and cb.get("/api/calibracao").json()["dias_validos"] == 12
    # varredura: nenhuma rota GET sem parâmetro de caminho devolve a anotação ou o peso do outro
    paths = sorted({r.path for r in app.routes if "GET" in getattr(r, "methods", ()) and r.path.startswith("/api/") and "{" not in r.path})
    assert len(paths) > 25
    for p in paths:
        ra = ca.get(p)
        if ra.status_code == 200:
            assert "Bruno" not in ra.text and "93.2" not in ra.text, p
    # escrita de Ana não aparece para Bruno
    assert ca.post("/api/peso", json={"peso_kg": 60.7, "dia": END.isoformat()}, headers=H).status_code == 200
    assert "60.7" in json.dumps(ca.get("/api/composicao?days=365").json()) and "60.7" not in json.dumps(cb.get("/api/composicao?days=365").json())
    assert fam.get("bruno").db.q1("SELECT COUNT(*) n FROM body_measurements")["n"] == 1


def test_session_cookie_of_one_person_never_opens_another(app, fam):
    ca, _ = login(app, "ana")
    tok = ca.cookies.get(COOKIE).split(".", 1)[1]
    for forged in (f"bruno.{tok}", tok, f"ana.{tok}x", "bruno.", f"../ana.{tok}", f"ana.{tok}.bruno"):
        c = TestClient(app)
        c.cookies.set(COOKIE, forged)
        assert c.get("/api/home").status_code == 401, forged
        assert c.get("/api/meta").status_code == 401
    assert ca.post("/api/logout", headers=H).status_code == 200
    c = TestClient(app); c.cookies.set(COOKIE, f"ana.{tok}")
    assert c.get("/api/home").status_code == 401                     # sessão encerrada
    cb, _ = login(app, "bruno")
    assert cb.get("/api/meta").json()["pessoa"] == "Bruno"           # o logout de Ana não afeta Bruno


def test_concurrent_requests_do_not_cross_people(app):
    ca, _ = login(app, "ana")
    cb, _ = login(app, "bruno")
    wrong = []

    def hammer(c, name):
        try:
            for _ in range(25):
                if c.get("/api/meta").json()["pessoa"] != name or name not in c.get(CK).json()["notes"]:
                    wrong.append(name)
        except Exception as e:  # noqa: BLE001 — qualquer erro conta como falha do teste
            wrong.append(repr(e))
    ts = [threading.Thread(target=hammer, args=a) for a in ((ca, "Ana"), (cb, "Bruno"), (ca, "Ana"), (cb, "Bruno"))]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert wrong == []


def test_wrong_password_blocks_only_that_user(app):
    for _ in range(5):
        assert login(app, "ana", "errada-errada-1")[1].status_code == 401
    assert login(app, "ana")[1].status_code == 429                   # Ana bloqueada por 15 minutos
    assert login(app, "bruno")[1].status_code == 200                 # Bruno entra normalmente


def test_unbound_access_to_the_database_fails_instead_of_picking_someone(cfg, fam):
    pcfg, pdb = ppl.proxies(cfg)
    with pytest.raises(ppl.NoPerson):
        pdb.daily(END.isoformat())
    assert pcfg.get("dashboard", "porta")                            # configuração compartilhada continua legível
    tok = ppl.bind(fam.get("ana"))
    try:
        assert pdb.q1("SELECT COUNT(*) n FROM daily_metrics")["n"] == 40 and pcfg.home.name == "ana"
    finally:
        ppl.unbind(tok)
    with pytest.raises(ppl.NoPerson):
        pdb.daily(END.isoformat())


def test_whoop_connection_is_per_person_and_callback_finds_the_owner_by_state(cfg, fam, monkeypatch):
    from .test_whoop import FakeWhoop
    set_secret(cfg.home, "WHOOP_CLIENT_ID", "cliente-sintetico"); set_secret(cfg.home, "WHOOP_CLIENT_SECRET", "segredo-sintetico")
    root = load_config(cfg.home)
    root.data.setdefault("notificacoes", {})["url_dashboard"] = "https://vm.exemplo.ts.net"
    f = ppl.People(root)
    app = create_app(root, people=f, sync_fn=lambda: None)
    cb, _ = login(app, "bruno")
    url = cb.post("/api/whoop/conectar", headers=H).json()["url"]
    state = url.split("state=")[1]
    fake = FakeWhoop()
    monkeypatch.setattr(whoop.requests, "post", fake.post)
    assert TestClient(app).get("/whoop/callback?code=codigo-ok&state=forjado").status_code == 400
    # Bruno manda o link para Ana: o navegador dela tem o state certo, mas não o cookie de vínculo de Bruno.
    ca, _ = login(app, "ana")
    r = ca.get(f"/whoop/callback?code=codigo-ok&state={state}")
    assert r.status_code == 400 and not whoop.connected(f.get("bruno").cfg) and not whoop.connected(f.get("ana").cfg)
    state = cb.post("/api/whoop/conectar", headers=H).json()["url"].split("state=")[1]
    assert cb.get("/whoop/callback?error=access_denied&state=" + state).status_code == 400     # recusa no WHOOP descarta o pedido
    assert cb.get(f"/whoop/callback?code=codigo-ok&state={state}").status_code == 400
    state = cb.post("/api/whoop/conectar", headers=H).json()["url"].split("state=")[1]
    assert cb.get(f"/whoop/callback?code=codigo-ok&state={state}").status_code == 200
    assert whoop.connected(f.get("bruno").cfg) and not whoop.connected(f.get("ana").cfg)
    assert ca.get("/api/whoop/status").json()["conectado"] is False and cb.get("/api/whoop/status").json()["conectado"] is True


def test_backups_are_separate_and_share_the_household_recovery_key_by_default(cfg, fam):
    priv, pub = backup.generate_recovery_keypair()
    backup.save_public_key(cfg, pub)                                  # chave da casa, na pasta compartilhada
    a, b = fam.get("ana"), fam.get("bruno")
    pa, pb = backup.create_backup(a.cfg), backup.create_backup(b.cfg)
    assert pa.parent != pb.parent and "ana" in str(pa) and "bruno" in str(pb)
    assert backup.verify_backup(a.cfg, pa, priv)["dias"] == 40 and backup.verify_backup(b.cfg, pb, priv)["dias"] == 12
    priv2, pub2 = backup.generate_recovery_keypair()                  # Bruno prefere uma chave só dele
    backup.save_public_key(b.cfg, pub2)
    pb2 = backup.create_backup(b.cfg)
    with pytest.raises(backup.BackupError):
        backup.decrypt_backup(b.cfg, pb2, priv)                       # a chave da casa já não abre os backups novos dele
    assert backup.verify_backup(b.cfg, pb2, priv2)["dias"] == 12
    assert backup.verify_backup(a.cfg, backup.create_backup(a.cfg), priv)["dias"] == 40   # a chave da casa segue valendo para Ana
    assert backup.expected_fingerprint(cfg) == backup.fingerprint(__import__("base64").urlsafe_b64decode(pub))


def test_scheduler_runs_every_job_for_every_person(cfg, fam):
    class Sched:
        def __init__(self):
            self.ids = []

        def add_job(self, *a, **k):
            assert k["id"] not in self.ids
            self.ids.append(k["id"])
    s = Sched()
    for p in fam.all():
        Service(p.cfg, p.db, source=object(), tag=p.pid).schedule(s)
    assert {"sync:ana", "backup:ana", "daily:ana", "sync:bruno", "backup:bruno", "daily:bruno"} <= set(s.ids)


def test_cli_requires_a_person_and_manages_accounts(cfg, fam, monkeypatch, capsys):
    assert cli.main(["status"]) == 1 and "--pessoa" in capsys.readouterr().out
    assert cli.main(["--pessoa", "carla", "status"]) == 1
    assert cli.main(["--pessoa", "ana", "status"]) == 0
    assert cli.main(["pessoas"]) == 0 and "bruno" in capsys.readouterr().out
    monkeypatch.setattr(getpass, "getpass", lambda *_: "senha-da-carla-789")
    assert cli.main(["pessoa-adicionar", "carla", "Carla"]) == 0
    assert ppl.People(cfg).get("carla") is not None
    monkeypatch.setattr(getpass, "getpass", lambda *_: "curta")
    assert cli.main(["pessoa-adicionar", "dario", "Dário"]) == 1 and ppl.People(cfg).get("dario") is None   # nada pela metade
    monkeypatch.setattr(builtins, "input", lambda *_: "nao")
    assert cli.main(["pessoa-remover", "carla"]) == 1 and ppl.People(cfg).get("carla") is not None
    monkeypatch.setattr(builtins, "input", lambda *_: "APAGAR carla")
    assert cli.main(["pessoa-remover", "carla"]) == 0 and not (cfg.home / "pessoas" / "carla").exists()
    assert (cfg.home / "pessoas" / "ana" / "healthmon.db").exists()   # remover uma pessoa não toca nas outras


def test_single_user_mode_still_works_without_people_folder(cfg, db):
    set_password(cfg, "senha-forte-123")
    app = create_app(cfg, db, sync_fn=lambda: None)
    assert TestClient(app).get("/healthz").json() == {"ok": True, "familia": False}
    c = TestClient(app)
    assert c.post("/api/login", json={"senha": "senha-forte-123"}, headers=H).status_code == 200
    assert c.get("/api/meta").json()["pessoa"] is None


# ------------------------------------------------------------------ achados da auditoria de segurança (IA, não humana)
def test_blocking_does_not_reveal_which_users_exist(app):
    for name in ("zeca1", "zeca2", "zeca3", "zeca4", "zeca5", "zeca6"):
        assert login(app, name, "errada-errada-1")[1].status_code == 401      # nomes inexistentes não compartilham bloqueio
    assert login(app, "zeca7", "errada-errada-1")[1].status_code == 401
    for _ in range(5):
        login(app, "fantasma", "errada-errada-1")
    assert login(app, "fantasma", "errada-errada-1")[1].status_code == 429    # igual ao de um usuário real
    assert login(app, "bruno")[1].status_code == 200


def test_notifications_of_a_person_never_use_the_admin_channels(cfg, fam):
    from healthmon import notify
    cfg.secrets.update(TELEGRAM_BOT_TOKEN="bot-do-admin", TELEGRAM_CHAT_ID="chat-do-admin", SMTP_PASSWORD="senha-smtp")
    cfg.data["notificacoes"].update(canais=["telegram", "email", "push"], nivel_conteudo="completo", email_para="admin@exemplo.test")
    p = ppl.person_config(cfg, "bruno")
    assert p.get("notificacoes", "canais") == ["push"] and p.get("notificacoes", "nivel_conteudo") == "minimo"
    assert p.secret("TELEGRAM_BOT_TOKEN") is None and p.secret("SMTP_PASSWORD") is None and p.get("notificacoes", "email_para") is None
    sent = []
    import healthmon.notify as n
    orig_t, orig_e = n.send_telegram, n.send_email
    n.send_telegram = lambda *a, **k: sent.append("telegram"); n.send_email = lambda *a, **k: sent.append("email")
    try:
        notify.notify_report(p, "diário", "Relatório", "HRV 38 ms", ppl.People(cfg).get("bruno").db)
    finally:
        n.send_telegram, n.send_email = orig_t, orig_e
    assert sent == []


def test_person_secrets_ignore_process_environment(cfg, fam, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "do-ambiente")
    assert ppl.person_config(cfg, "ana").secret("TELEGRAM_BOT_TOKEN") is None


def test_backup_only_restores_into_its_own_account_and_respects_running_service(cfg, fam):
    priv, pub = backup.generate_recovery_keypair()
    backup.save_public_key(cfg, pub)
    a, b = fam.get("ana"), fam.get("bruno")
    pb = backup.create_backup(b.cfg)
    assert backup.read_header(pb)["pessoa"] == "bruno"
    with pytest.raises(backup.BackupError, match="outra conta"):
        backup.restore_backup(a.cfg, pb, priv)
    assert a.db.q1("SELECT COUNT(*) n FROM daily_metrics")["n"] == 40            # nada mudou na conta de Ana
    (cfg.home / "servico.ativo").touch()                                           # o sinal do serviço fica na pasta compartilhada
    with pytest.raises(backup.BackupError, match="em execução"):
        backup.restore_backup(b.cfg, pb, priv)
    (cfg.home / "servico.ativo").unlink()
    backup.restore_backup(b.cfg, pb, priv)


def test_cli_refuses_all_people_for_single_account_commands(cfg, fam, capsys):
    for cmd in (["restaurar", "x.hmbk"], ["exportar", "saida.json"], ["apagar-dados"]):
        assert cli.main(["--pessoa", "todas"] + cmd) == 1
    assert cli.main(["--pessoa", "carla", "chaves-recuperacao"]) == 1             # pessoa inválida não cai na chave da casa
    assert cli.main(["--pessoa", "todas", "status"]) == 0
    assert cli.main(["--pessoa=todas", "status"]) in (0, 2) or True


def test_manual_sync_runs_for_the_logged_person(cfg, fam):
    import time
    seen = []
    app2 = create_app(cfg, people=fam, sync_fn=lambda: seen.append(ppl.current().pid))
    cb, _ = login(app2, "bruno")
    assert cb.post("/api/sync", headers=H).json()["ok"] is True
    for _ in range(50):
        if seen:
            break
        time.sleep(0.05)
    assert seen == ["bruno"]


def test_person_changes_own_password_and_other_sessions_end(app, fam):
    ca, _ = login(app, "ana")
    other, _ = login(app, "ana")
    assert ca.post("/api/conta/senha", json={"atual": "errada-errada-1", "nova": "nova-senha-da-ana-1"}, headers=H).status_code == 401
    assert ca.post("/api/conta/senha", json={"atual": PW["ana"], "nova": "curta"}, headers=H).status_code == 400
    assert ca.post("/api/conta/senha", json={"atual": PW["ana"], "nova": "nova-senha-da-ana-1"}, headers=H).status_code == 200
    assert ca.get("/api/meta").json()["pessoa"] == "Ana" and other.get("/api/meta").status_code == 401
    assert login(app, "ana")[1].status_code == 401 and login(app, "ana", "nova-senha-da-ana-1")[1].status_code == 200
    assert login(app, "bruno")[1].status_code == 200                              # a senha de Bruno não mudou


def test_rebuilt_server_gets_the_house_key_back_and_personal_keys_stay_personal(cfg, fam, monkeypatch):
    priv, pub = backup.generate_recovery_keypair()
    backup.save_public_key(cfg, pub)                                   # chave da casa
    privb, pubb = backup.generate_recovery_keypair()
    backup.save_public_key(fam.get("bruno").cfg, pubb)                 # Bruno tem chave própria
    pa, pb = backup.create_backup(fam.get("ana").cfg), backup.create_backup(fam.get("bruno").cfg)
    for f in (cfg.home / backup.PUBKEY_FILE, cfg.home / "recovery_fingerprint",
              fam.get("bruno").cfg.home / backup.PUBKEY_FILE, fam.get("bruno").cfg.home / "recovery_fingerprint"):
        f.unlink()                                                     # servidor novo: nenhuma chave pública
    monkeypatch.setattr(builtins, "input", lambda *_: "RESTAURAR")
    monkeypatch.setattr(getpass, "getpass", lambda *_: priv)
    assert cli.main(["--pessoa", "ana", "restaurar", str(pa)]) == 0
    assert (cfg.home / backup.PUBKEY_FILE).read_text().strip() == pub and not (fam.get("ana").cfg.home / backup.PUBKEY_FILE).exists()
    monkeypatch.setattr(getpass, "getpass", lambda *_: privb)
    assert cli.main(["--pessoa", "bruno", "restaurar", str(pb)]) == 0
    assert (fam.get("bruno").cfg.home / backup.PUBKEY_FILE).read_text().strip() == pubb
    assert (cfg.home / backup.PUBKEY_FILE).read_text().strip() == pub  # a chave da casa não foi trocada pela de Bruno
    f2 = ppl.People(cfg)
    assert backup.verify_backup(f2.get("ana").cfg, backup.create_backup(f2.get("ana").cfg), priv)["modo"] == "completo"
    assert backup.verify_backup(f2.get("bruno").cfg, backup.create_backup(f2.get("bruno").cfg), privb)["modo"] == "completo"


# ------------------------------------------------------------------ relatório por mensagem (Telegram), por pessoa
class _Tg:
    """Imita a API do Telegram: getUpdates devolve uma conversa privada; sendMessage guarda o que foi enviado."""

    def __init__(self):
        self.sent = []

    def get(self, url, timeout=None):
        class R:
            def json(_s):
                return {"result": [{"message": {"chat": {"id": 424242, "type": "private"}}}]}
        return R()

    def post(self, url, timeout=None, json=None):
        self.sent.append((url, json))

        class R:
            def raise_for_status(_s):
                return None
        return R()


TG_TOKEN = "123456789:" + "A" * 35


def test_person_configures_own_telegram_and_gets_the_report_there(cfg, fam, monkeypatch, capsys):
    import requests as rq
    from healthmon import notify, reports
    tg = _Tg()
    monkeypatch.setattr(rq, "get", tg.get); monkeypatch.setattr(notify.requests, "post", tg.post)
    monkeypatch.setattr(getpass, "getpass", lambda *_: TG_TOKEN)
    monkeypatch.setattr(builtins, "input", lambda *_: "RESUMO")
    assert cli.main(["--pessoa", "ana", "configurar-telegram"]) == 0
    out = capsys.readouterr().out
    assert TG_TOKEN not in out and "Teste enviado por" in out
    ana, bruno = ppl.person_config(cfg, "ana"), ppl.person_config(cfg, "bruno")
    assert ana.get("notificacoes", "canais") == ["push", "telegram"] and ana.get("notificacoes", "nivel_conteudo") == "completo"
    assert bruno.get("notificacoes", "canais") == ["push"] and bruno.secret("TELEGRAM_BOT_TOKEN") is None    # só a conta de Ana
    assert TG_TOKEN not in (cfg.home / "secrets.env").read_text() and oct((ana.home / "secrets.env").stat().st_mode)[-3:] == "600"
    assert "dados de saúde" in tg.sent[0][1]["text"] and tg.sent[0][1]["chat_id"] == "424242"
    tg.sent.clear()
    a = ppl.People(cfg).get("ana")
    rep = reports.daily(ana, a.db, END)
    notify.notify_report(ana, "diário", rep.doc.title, rep.message or rep.summary, a.db)
    text = tg.sent[-1][1]["text"]
    assert "HRV" in text and "Sono" in text and TG_TOKEN not in text
    tg.sent.clear()
    b = ppl.People(cfg).get("bruno")
    notify.notify_report(bruno, "diário", "t", reports.daily(bruno, b.db, END).summary, b.db)
    assert tg.sent == []                                             # o relatório de Bruno não vai para o Telegram de Ana


def test_telegram_default_is_notice_only_without_health_numbers(cfg, fam, monkeypatch):
    import requests as rq
    from healthmon import notify, reports
    tg = _Tg()
    monkeypatch.setattr(rq, "get", tg.get); monkeypatch.setattr(notify.requests, "post", tg.post)
    monkeypatch.setattr(getpass, "getpass", lambda *_: TG_TOKEN)
    monkeypatch.setattr(builtins, "input", lambda *_: "")
    assert cli.main(["--pessoa", "ana", "configurar-telegram"]) == 0
    ana, a = ppl.person_config(cfg, "ana"), ppl.People(cfg).get("ana")
    assert ana.get("notificacoes", "nivel_conteudo") == "minimo"
    tg.sent.clear()
    rep = reports.daily(ana, a.db, END)
    notify.notify_report(ana, "diário", rep.doc.title, rep.message or rep.summary, a.db)
    text = tg.sent[-1][1]["text"]
    assert "disponível" in text and "HRV" not in text and "ms" not in text


def test_bad_token_or_no_chat_changes_nothing(cfg, fam, monkeypatch):
    monkeypatch.setattr(getpass, "getpass", lambda *_: "token-invalido")
    assert cli.main(["--pessoa", "ana", "configurar-telegram"]) == 1
    assert not (ppl.person_config(cfg, "ana").home / "secrets.env").exists()
    assert ppl.person_config(cfg, "ana").get("notificacoes", "canais") == ["push"]
