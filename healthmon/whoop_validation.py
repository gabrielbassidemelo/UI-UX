"""Validação da integração real com o WHOOP. O relatório NÃO contém valores de saúde nem tokens:
só nomes de campos, tipos, contagens e resultados de checagens. Fica em $HEALTHMON_HOME/validacao_whoop.json.

Verifica: token válido, renovação do token, resposta de cada coleção, campos esperados, unidades e faixas,
fuso horário dos registros, ligação entre ciclo, sono e recuperação, e quantos dias de histórico têm dados.
A aprovação aqui não substitui a sua conferência dos valores com o app WHOOP.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from .config import Config, write_private_file
from .db import Database, utcnow
from .garmin import AuthRequired
from .garmin_official import shape
from .parse import _scored, parse_whoop
from .sync import today_local
from .whoop import ENDPOINTS, NOT_IN_API, WhoopSource, _local

EXPECT = {
    "whoop_cycle": ["id", "start", "timezone_offset", "score_state"],
    "whoop_recovery": ["cycle_id", "sleep_id", "score_state"],
    "whoop_sleep": ["id", "cycle_id", "start", "end", "nap", "score_state"],
    "whoop_workout": ["id", "start", "end", "sport_name", "score_state"],
}
EXPECT_SCORE = {
    "whoop_cycle": ["strain", "kilojoule", "average_heart_rate", "max_heart_rate"],
    "whoop_recovery": ["recovery_score", "resting_heart_rate", "hrv_rmssd_milli", "user_calibrating"],
    "whoop_sleep": ["stage_summary", "sleep_needed"],
    "whoop_workout": ["strain", "average_heart_rate", "kilojoule", "zone_durations"],
}
MAIN = ["recovery_score", "hrv_last_night", "resting_hr", "sleep_seconds", "sleep_score", "strain", "steps", "calories_total"]


def run(cfg: Config, db: Database, source: WhoopSource | None = None, history_days: int = 90) -> dict[str, Any]:
    src = source or WhoopSource(cfg, db)
    rep: dict[str, Any] = {"gerado_em": utcnow(), "fonte": "WHOOP API v2", "aprovado": False, "etapas": {}, "endpoints": {},
                           "nao_disponiveis_na_api": NOT_IN_API}
    et = rep["etapas"]
    try:
        src._token()
        et["token_valido"] = True
        src._token(force=True)
        et["renovacao_do_token"] = True
    except AuthRequired as e:
        et["token_valido"] = et.get("token_valido", False)
        et["renovacao_do_token"] = False
        rep["erro"] = str(e)
        return _save(cfg, rep)
    today = today_local(cfg)
    start = today - timedelta(days=history_days - 1)
    try:
        days = src.fetch_range(start.isoformat(), today.isoformat())
    except AuthRequired as e:
        rep["erro"] = str(e)
        return _save(cfg, rep)
    except Exception as e:  # noqa: BLE001
        rep["erro"] = f"{type(e).__name__}: falha ao ler as coleções"
        return _save(cfg, rep)
    et["leitura_das_colecoes"] = True
    # dia de referência: o mais recente com ciclo encerrado e recuperação
    ref = next((d for d in sorted(days, reverse=True) if days[d]["whoop_recovery"][0] == "ok"
                and (days[d]["whoop_cycle"][1] or {}).get("end")), None)
    rep["dia_de_referencia_encontrado"] = ref is not None
    raw = {k: v for k, (s, v) in (days.get(ref) or {}).items() if s == "ok"} if ref else {}
    for ep in ENDPOINTS:
        with_data = sum(1 for d in days.values() if d[ep][0] == "ok")
        sample = raw.get(ep)
        if isinstance(sample, list):
            sample = sample[0] if sample else None
        info: dict[str, Any] = {"dias_com_dados": with_data, "status": "ok" if with_data else "vazio"}
        if isinstance(sample, dict):
            sc = _scored(sample)
            info["campos_ausentes"] = [f for f in EXPECT[ep] if f not in sample] + \
                                      ([f"score.{f}" for f in EXPECT_SCORE[ep] if f not in sc] if sc else [])
            info["pontuado"] = bool(sc)
            info["estrutura"] = shape(sample)
        rep["endpoints"][ep] = info
    values = parse_whoop(raw, ref) if raw else {}
    rep["indicadores_lidos"] = sorted(values)
    rep["principais_ausentes"] = [k for k in MAIN if k not in values]
    cyc, rec = raw.get("whoop_cycle") or {}, raw.get("whoop_recovery") or {}
    sleeps = [s for s in (raw.get("whoop_sleep") or []) if not s.get("nap")]
    chk: dict[str, Any] = {}
    chk["recuperacao_ligada_ao_ciclo"] = bool(rec) and rec.get("cycle_id") == cyc.get("id")
    chk["sono_ligado_a_recuperacao"] = bool(rec) and any(s.get("id") == rec.get("sleep_id") for s in sleeps)
    st = (_scored(sleeps[0]).get("stage_summary") or {}) if sleeps else {}
    if st:
        parts = sum(st.get(k) or 0 for k in ("total_awake_time_milli", "total_no_data_time_milli", "total_light_sleep_time_milli",
                                             "total_slow_wave_sleep_time_milli", "total_rem_sleep_time_milli"))
        chk["fases_do_sono_somam_o_tempo_na_cama"] = abs(parts - (st.get("total_in_bed_time_milli") or 0)) <= 120_000
    chk["unidades_plausiveis"] = all(k in values for k in ("hrv_last_night", "resting_hr", "sleep_seconds") if k in MAIN) and \
        3600 <= values.get("sleep_seconds", 0) <= 64800 and 0 <= values.get("strain", 0) <= 21
    off = cyc.get("timezone_offset")
    exp = datetime.now(cfg.tz).strftime("%z")
    chk["fuso"] = {"dos_registros": off, "da_configuracao": f"{exp[:3]}:{exp[3:]}" if exp else None,
                   "confere": bool(off) and off.replace("Z", "+00:00") == f"{exp[:3]}:{exp[3:]}"}
    s0 = _local(sleeps[0].get("end"), sleeps[0].get("timezone_offset")) if sleeps else None
    chk["sono_atribuido_ao_dia_do_despertar"] = bool(s0 and ref and s0.date().isoformat() == ref)
    rep["checagens"] = chk
    rep["historico"] = {"dias_pedidos": history_days,
                        "dias_com_recuperacao": sum(1 for d in days.values() if d["whoop_recovery"][0] == "ok"),
                        "dias_com_sono": sum(1 for d in days.values() if d["whoop_sleep"][0] == "ok"),
                        "dias_com_passos": sum(1 for d in days.values() if (d["whoop_cycle"][1] or {}).get("step_count") is not None)}
    rep["requisicoes"] = src.stats["requisicoes"]
    rep["aprovado"] = bool(ref and not rep["principais_ausentes"] and chk["recuperacao_ligada_ao_ciclo"]
                           and chk["unidades_plausiveis"] and chk.get("fases_do_sono_somam_o_tempo_na_cama", False))
    rep["pendente"] = "Conferir os valores com o app WHOOP (painel → Mais → Conferência com o app)."
    if not chk["fuso"]["confere"]:
        rep["aviso_fuso"] = "O fuso dos registros difere do configurado; confira [perfil] fuso_horario."
    if rep["aprovado"]:
        db.set_setting("whoop_validado_em", utcnow())
    return _save(cfg, rep)


def _save(cfg: Config, rep: dict[str, Any]) -> dict[str, Any]:
    write_private_file(cfg.home / "validacao_whoop.json", json.dumps(rep, ensure_ascii=False, indent=1))
    return rep
