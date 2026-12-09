"""Qual dispositivo alimenta o sistema e o que ele fornece.

[fonte] dispositivo = "whoop" (padrão) ou "garmin". Tudo o que depende do dispositivo (nome exibido,
indicadores que a API não entrega, itens da conferência com o app oficial) é decidido aqui.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from .config import Config
from .db import Database, utcnow
from .metrics import METRICS, fmt

DEVICES = {
    "whoop": {
        "nome": "WHOOP", "app": "app WHOOP",
        # indicadores do catálogo que a API do WHOOP não entrega: nunca contam como "ausentes hoje"
        "nao_fornece": {"stress_avg", "stress_max", "stress_high_seconds", "bb_max", "bb_min", "bb_charged", "bb_drained",
                        "sleep_stress_avg", "training_readiness", "recovery_time_h", "vo2max", "hrv_weekly_avg", "min_hr",
                        "calories_active", "calories_resting", "intensity_minutes", "floors", "distance_m", "spo2_avg",
                        "resp_avg", "resp_waking_avg", "sleep_spo2_low", "skin_temp_dev", "awake_count", "training_load"},
        "conferir": ["recovery_score", "hrv_last_night", "resting_hr", "sleep_seconds", "sleep_score", "sleep_efficiency",
                     "sleep_resp_avg", "strain", "steps", "calories_total"],
        "onde_ver": "App WHOOP → Visão geral, na mesma data: Recuperação (HRV, FC de repouso), Sono (horas, desempenho, "
                    "eficiência) e Esforço (Strain, passos, calorias).",
        "endpoints_por_dia": 4,
        "principais": ["recovery_score", "hrv_last_night", "resting_hr", "sleep_seconds", "sleep_score", "strain", "steps"],
    },
    "garmin": {
        "nome": "Garmin", "app": "app Garmin Connect", "nao_fornece": {"recovery_score", "strain", "avg_hr", "skin_temp_c",
                                                                       "sleep_efficiency", "sleep_consistency",
                                                                       "sleep_need_seconds", "sleep_disturbances"},
        "conferir": ["steps", "resting_hr", "sleep_seconds", "sleep_score", "hrv_last_night", "stress_avg", "bb_max", "bb_min",
                     "calories_total", "calories_active", "calories_resting"],
        "onde_ver": "Garmin Connect → Mais → Estatísticas de saúde, na mesma data. Calorias: Resumo do dia.",
        "endpoints_por_dia": 5,
        "principais": ["hrv_last_night", "resting_hr", "sleep_score", "sleep_seconds", "bb_max", "stress_avg",
                       "training_readiness", "steps"],
    },
}


def device(cfg: Config | None) -> str:
    d = (cfg.get("fonte", "dispositivo", "whoop") if cfg else "whoop") or "whoop"
    return d if d in DEVICES else "whoop"


def info(cfg: Config | None) -> dict[str, Any]:
    return {"dispositivo": device(cfg), **DEVICES[device(cfg)]}


def remember(db: Database, cfg: Config) -> None:
    """Grava o dispositivo em uso no banco, para as análises que não recebem a configuração."""
    if db.get_setting("fonte_dispositivo") != device(cfg):
        db.set_setting("fonte_dispositivo", device(cfg))


def not_provided(db: Database) -> set[str]:
    d = db.get_setting("fonte_dispositivo")
    return set(DEVICES[d]["nao_fornece"]) if d in DEVICES else set()


def core(db: Database) -> list[str]:
    d = db.get_setting("fonte_dispositivo")
    return list(DEVICES[d]["principais"]) if d in DEVICES else []


def comparison(db: Database, cfg: Config, day: date) -> dict[str, Any]:
    """Valores lidos pelo sistema, para VOCÊ comparar com o que o app oficial mostra no mesmo dia."""
    i = info(cfg)
    row = db.daily(day.isoformat()) or {}
    checked = db.get_json("conferencia_app", {})
    return {"dia": day.isoformat(), "dispositivo": i["nome"], "app": i["app"],
            "itens": [{"chave": k, "rotulo": METRICS[k].label, "valor": fmt(k, row.get(k)) if row.get(k) is not None else None,
                       "situacao": checked.get(k, {}).get("situacao")} for k in i["conferir"]],
            "onde_ver_no_app": i["onde_ver"],
            "nota": "Ausente aqui e presente no app indica falha de leitura; ausente nos dois indica que a pulseira não fornece. "
                    "No WHOOP, passos, calorias e Strain valem para o ciclo (de um sono ao seguinte), não para o dia de "
                    "meia-noite a meia-noite: pequenas diferenças são esperadas."}


def record_check(db: Database, cfg: Config, key: str, ok: bool, day: str) -> None:
    if key not in info(cfg)["conferir"]:
        raise ValueError("indicador inválido")
    c = db.get_json("conferencia_app", {})
    c[key] = {"situacao": "confere" if ok else "diverge", "dia": day, "em": utcnow()}
    db.set_json("conferencia_app", c)
