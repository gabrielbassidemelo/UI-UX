"""Os dados SIMULADOS no formato do WHOOP alimentam o painel inteiro sem indicadores da Garmin."""
from fastapi.testclient import TestClient

from healthmon.auth import set_password
from healthmon.demo import populate_phase2, populate_whoop
from healthmon.web.app import create_app

from .conftest import END


def test_whoop_demo_feeds_every_screen(cfg, db):
    populate_whoop(db, 60, END)
    populate_phase2(db, cfg, 45, END)
    row = db.daily(END.isoformat())
    assert row["recovery_score"] and row["strain"] and row["sleep_efficiency"] and row["bb_max"] is None and row["stress_avg"] is None
    set_password(cfg, "senha-forte-123")
    app = create_app(cfg, db, sync_fn=lambda: None)
    c = TestClient(app)
    assert c.post("/api/login", json={"senha": "senha-forte-123"}, headers={"X-HM": "1"}).status_code == 200
    meta = c.get("/api/meta").json()
    assert meta["dispositivo"] == "WHOOP" and "bb_max" in meta["nao_fornece"] and meta["demo"] is True
    for p in sorted({r.path for r in app.routes if "GET" in getattr(r, "methods", ()) and r.path.startswith("/api/") and "{" not in r.path}):
        if p in ("/api/series", "/api/estatistica", "/api/backup/baixar", "/api/exames/arquivo", "/api/treino/historico", "/api/suplementos/consulta"):
            continue
        assert c.get(p).status_code in (200, 422), p          # 422: rota que exige parâmetro de busca
    ov = c.get("/api/overview").json()
    assert "recovery_score" in ov["avaliacoes"] and "bb_max" not in ov["avaliacoes"]
    assert c.get("/api/series?keys=recovery_score,strain&days=30").status_code == 200
    home = c.get("/api/home").json()
    assert home["prontidao"]["nivel"] in ("normal", "reduzido", "recuperacao") and home["sessao"]["tipo"]
