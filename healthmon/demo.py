"""Gerador de dados SIMULADOS para demonstração e testes (marcados como demo no banco).

Usa o mesmo formato JSON que o Garmin Connect devolve, para exercitar o pipeline
completo (raw → parse → análise). Nunca misture com o banco real.
"""
from __future__ import annotations

import math
import random
import zlib
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .db import Database
from .sync import process_day


def _ms_local(d: date, hour: float) -> int:
    dt = datetime(d.year, d.month, d.day, tzinfo=timezone.utc) + timedelta(hours=hour)
    return int(dt.timestamp() * 1000)


class DemoSource:
    """Fonte sintética com o mesmo contrato de GarminConnectSource.fetch_day."""

    def __init__(self, seed: int = 7, stress_period: tuple[date, date] | None = None):
        self.rng = random.Random(seed)
        self.stress_period = stress_period

    def fetch_day(self, day: str) -> dict[str, tuple[str, Any]]:
        d = date.fromisoformat(day)
        rng = random.Random(zlib.crc32(day.encode()))
        bad = bool(self.stress_period and self.stress_period[0] <= d <= self.stress_period[1])
        wk = d.weekday()
        trains = wk in (0, 2, 4, 5)
        load = rng.uniform(60, 140) if trains else 0
        sleep_h = rng.gauss(7.2 if not bad else 6.1, 0.45) - (0.3 if wk == 4 else 0)
        hrv = rng.gauss(52 if not bad else 41, 4) + 2 * math.sin(d.toordinal() / 9)
        rhr = rng.gauss(54 if not bad else 59, 1.4)
        stress = rng.gauss(28 if not bad else 41, 5)
        score = max(30, min(98, 60 + (sleep_h - 6) * 12 + rng.gauss(0, 5) - (8 if bad else 0)))
        sleep_s = sleep_h * 3600
        deep, rem = sleep_s * rng.uniform(.16, .22), sleep_s * rng.uniform(.18, .25)
        bed = rng.gauss(23.3, 0.5)
        steps = int(rng.gauss(9000 if trains else 6500, 1800))
        acts = []
        if trains:
            acts.append({"activityId": int(d.strftime("%Y%m%d")) * 10 + 1,
                         "activityName": "Corrida" if wk in (0, 4) else "Musculação",
                         "activityType": {"typeKey": "running" if wk in (0, 4) else "strength_training"},
                         "startTimeLocal": f"{day} 07:10:00", "duration": rng.uniform(2400, 3900),
                         "distance": rng.uniform(5000, 9000) if wk in (0, 4) else 0,
                         "calories": rng.uniform(350, 650), "averageHR": rng.uniform(130, 150),
                         "maxHR": rng.uniform(160, 178), "aerobicTrainingEffect": rng.uniform(2.2, 3.8),
                         "anaerobicTrainingEffect": rng.uniform(0.5, 2.0), "activityTrainingLoad": load})
        return {
            "user_summary": ("ok", {
                "totalSteps": steps, "dailyStepGoal": 8000, "totalDistanceMeters": steps * 0.78,
                "totalKilocalories": 2350 + steps * 0.04 + (450 if trains else 0),
                "activeKilocalories": 300 + steps * 0.04 + (450 if trains else 0),
                "restingHeartRate": round(rhr), "minHeartRate": round(rhr) - 4, "maxHeartRate": 165 if trains else 128,
                "averageStressLevel": round(stress), "maxStressLevel": min(99, round(stress + 45)),
                "highStressDuration": max(0, (stress - 20) * 120), "restStressDuration": 30000,
                "bodyBatteryHighestValue": round(max(20, min(100, 55 + score * 0.4 - (10 if bad else 0)))),
                "bodyBatteryLowestValue": round(rng.uniform(8, 25)), "bodyBatteryChargedValue": round(rng.uniform(45, 75)),
                "bodyBatteryDrainedValue": round(rng.uniform(50, 80)), "averageSpo2": round(rng.gauss(96, 0.8)),
                "avgWakingRespirationValue": round(rng.gauss(14.5, 0.5), 1),
                "moderateIntensityMinutes": round(rng.uniform(10, 40)), "vigorousIntensityMinutes": round(load / 6),
                "floorsAscended": round(rng.uniform(2, 12)),
            }),
            "sleep": ("ok", {"dailySleepDTO": {
                "sleepTimeSeconds": round(sleep_s), "deepSleepSeconds": round(deep), "remSleepSeconds": round(rem),
                "lightSleepSeconds": round(sleep_s - deep - rem), "awakeSleepSeconds": round(rng.uniform(600, 2400)),
                "awakeCount": rng.randint(0, 4), "sleepScores": {"overall": {"value": round(score)}},
                "averageRespirationValue": round(rng.gauss(13.8, 0.4), 1), "averageSpO2Value": round(rng.gauss(95, 1)),
                "lowestSpO2Value": round(rng.gauss(89, 2)), "avgSleepStress": round(rng.gauss(16 if not bad else 24, 3)),
                "sleepStartTimestampLocal": _ms_local(d - timedelta(days=1), bed),
                "sleepEndTimestampLocal": _ms_local(d - timedelta(days=1), bed + sleep_h + 0.4)},
                "avgSkinTempDeviationC": round(rng.gauss(0, 0.25), 2)}),
            "hrv": ("ok", {"hrvSummary": {"lastNightAvg": round(hrv), "weeklyAvg": round(hrv + rng.gauss(0, 1.5)),
                                          "status": "UNBALANCED" if bad else "BALANCED",
                                          "baseline": {"balancedLow": 45, "balancedUpper": 60}}}),
            "training_readiness": ("ok", [{"score": round(max(5, min(100, 40 + (hrv - 40) * 2 + (score - 70) * 0.5))),
                                           "level": "MODERATE", "recoveryTime": round(load * 10),
                                           "timestamp": f"{day}T07:00:00"}]),
            "respiration": ("ok", {}), "spo2": ("ok", {}),
            "max_metrics": ("ok", [{"generic": {"vo2MaxPreciseValue": 47.5 + d.toordinal() % 30 / 100}}]),
            "activities": ("ok" if acts else "vazio", acts),
        }


def populate(db: Database, days: int = 120, end: date | None = None, stress_last: int = 6) -> None:
    end = end or date.today()
    src = DemoSource(stress_period=(end - timedelta(days=stress_last - 1), end) if stress_last else None)
    db.set_setting("data_source", "demo")
    for i in range(days - 1, -1, -1):
        d = (end - timedelta(days=i)).isoformat()
        for ep, (status, payload) in src.fetch_day(d).items():
            db.save_raw(d, ep, status, payload)
        process_day(db, d)


def populate_phase2(db: Database, cfg, days: int = 60, end: date | None = None) -> None:
    """Dados SIMULADOS para os módulos da fase 2 (perfil, peso, refeições, check-ins, treinos, exame)."""
    from . import labs, nutrition, profile, training
    end = end or date.today()
    profile.update(db, {"sexo": "masculino", "nascimento": "1988-05-10", "altura_cm": 180, "objetivo": "emagrecimento",
                        "experiencia": "intermediario", "dias_treino": 4, "minutos_sessao": 60, "equipamento": "academia",
                        "limitacoes": [], "condicoes_saude": [], "medicamentos": [], "liberacao_medica": True,
                        "restricoes_alimentares": [], "refeicoes_dia": 4, "cafeina_habitual_mg": 200,
                        **{k: False for k in __import__("healthmon.safety", fromlist=["TRIAGE"]).TRIAGE}})
    for name, k, pr, c, f, fi, portion in [("Arroz, tipo 1, cozido", 128, 2.5, 28.1, 0.2, 1.6, 150), ("Frango, peito, sem pele, grelhado", 159, 32, 0, 2.5, 0, 120),
                                           ("Feijão, carioca, cozido", 76, 4.8, 13.6, 0.5, 8.5, 100), ("Banana, prata, crua", 98, 1.3, 26, 0.1, 2, 100),
                                           ("Ovo, de galinha, inteiro, cozido", 146, 13.3, 0.6, 9.5, 0, 50), ("Azeite, de oliva, extra virgem", 884, 0, 0, 100, 0, 10),
                                           ("Aveia, flocos, crua", 394, 13.9, 66.6, 8.5, 9.1, 30), ("Iogurte, natural", 51, 4.1, 1.9, 3, 0, 170)]:
        nutrition.add_food(db, name, "DEMO", k, pr, c, f, fi, portion)
    rng = random.Random(11)
    for i in range(days - 1, -1, -1):
        d = end - timedelta(days=i)
        ds = d.isoformat()
        if i % 2 == 0 or i < 5:
            profile.record_weight(db, ds, round(89.5 - 0.055 * (days - i) + rng.gauss(0, 0.45), 1),
                                  round(24 - 0.02 * (days - i) + rng.gauss(0, 0.4), 1) if i % 14 == 0 else None)
        if rng.random() < 0.9:
            for desc, kcal, p_, c_, f_, fb in [("Café da manhã", 480, 28, 55, 15, 6), ("Almoço", 720, 50, 80, 20, 10),
                                              ("Lanche", 300, 22, 30, 9, 4), ("Jantar", 650, 48, 65, 20, 8)]:
                j = rng.gauss(1, 0.08)
                nutrition.log_meal(db, ds, desc, round(kcal * j), round(p_ * j), round(c_ * j), round(f_ * j), round(fb * j))
        late = rng.random() < 0.35
        db.insert("checkins", {"date": ds, "perceived_recovery": max(1, min(10, round(rng.gauss(7 if i > 5 else 5, 1.2)))),
                               "energy": 3, "soreness": rng.choice([1, 2, 2, 3]), "caffeine_mg": 200,
                               "caffeine_last_time": "16:30" if late else "10:00", "alcohol_units": 2 if d.weekday() == 5 else 0,
                               "water_ml": 2500, "updated_at": ds}, upsert_on="date")
        if d.weekday() in (0, 1, 3, 4):
            wk = (days - i) // 7
            training.log_session(db, ds, "Treino", "forca", 55, rng.choice([6, 7, 7, 8]), "manhã" if d.weekday() < 2 else "noite")
            for ex, base in (("supino_halteres", 26), ("agachamento", 80), ("puxada", 55)):
                for _ in range(3):
                    training.log_set(db, ds, ex, rng.choice([8, 9, 10, 10, 12]), base + 2.5 * (wk // 2), 2)
    labs.add_result(db, (end - timedelta(days=20)).isoformat(), "Vitamina D (25-OH)", 24, "ng/mL", 30, 100, "Laboratório Demo")
    labs.add_result(db, (end - timedelta(days=20)).isoformat(), "Glicemia de jejum", 88, "mg/dL", 70, 99, "Laboratório Demo")
    labs.add_result(db, (end - timedelta(days=200)).isoformat(), "Glicemia de jejum", 92, "mg/dL", 70, 99, "Laboratório Demo")
    pid = training.propose_plan(db, cfg, "plano de demonstração", end - timedelta(days=21))
    training.confirm_plan(db, pid)
    nutrition.confirm_targets(db, cfg, end)


def populate_whoop(db: Database, days: int = 120, end: date | None = None, stress_last: int = 6) -> None:
    """Dados SIMULADOS no formato da API oficial do WHOOP (ciclo, recuperação, sono, treino), para demonstração e testes."""
    from .parse import KJ_PER_KCAL
    end = end or date.today()
    db.set_setting("data_source", "demo")
    db.set_setting("fonte_dispositivo", "whoop")

    def iso(d: date, hour: float) -> str:                    # hora local (UTC-3) → instante UTC
        return (datetime(d.year, d.month, d.day, tzinfo=timezone.utc) + timedelta(hours=hour + 3)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    for i in range(days - 1, -1, -1):
        d = end - timedelta(days=i)
        day, prev = d.isoformat(), d - timedelta(days=1)
        rng = random.Random(zlib.crc32(("w" + day).encode()))
        bad = bool(stress_last and i < stress_last)
        trains = d.weekday() in (0, 2, 4, 5)
        bed = rng.gauss(23.2, 0.5)
        asleep = max(4.0, rng.gauss(7.3 if not bad else 6.2, 0.45)) * 3600e3
        deep, rem = asleep * rng.uniform(.17, .23), asleep * rng.uniform(.19, .25)
        awake = rng.uniform(15, 45) * 60e3
        need = 7.6 * 3600e3
        hrv = rng.gauss(52 if not bad else 41, 4) + 2 * math.sin(d.toordinal() / 9)
        rhr = rng.gauss(54 if not bad else 59, 1.4)
        recov = max(5, min(99, 62 + (hrv - 52) * 2.2 - (rhr - 54) * 2.5 + (asleep / 3600e3 - 7.3) * 6 + rng.gauss(0, 5)))
        cid = int(d.strftime("%Y%m%d"))
        sid = f"00000000-0000-4000-8000-{cid:012d}"
        steps = int(rng.gauss(9200 if trains else 6600, 1700))
        kcal = 2300 + steps * 0.04 + (430 if trains else 0)
        cycle = {"id": cid, "user_id": 1, "created_at": iso(d, 7), "updated_at": iso(d, 8), "start": iso(prev, bed),
                 "timezone_offset": "-03:00", "score_state": "SCORED", "step_count": steps,
                 "score": {"strain": round(rng.uniform(11.5, 16.5) if trains else rng.uniform(5.5, 9.5), 2),
                           "kilojoule": round(kcal * KJ_PER_KCAL, 1), "average_heart_rate": round(rng.gauss(67, 3)),
                           "max_heart_rate": round(rng.uniform(158, 176) if trains else rng.uniform(118, 135))}}
        if i > 0:
            cycle["end"] = iso(d, 23)
        sleep = {"id": sid, "cycle_id": cid, "user_id": 1, "created_at": iso(d, 7), "updated_at": iso(d, 7), "start": iso(prev, bed),
                 "end": iso(prev, bed + (asleep + awake) / 3600e3), "timezone_offset": "-03:00", "nap": False, "score_state": "SCORED",
                 "score": {"stage_summary": {"total_in_bed_time_milli": round(asleep + awake), "total_awake_time_milli": round(awake),
                                             "total_no_data_time_milli": 0, "total_light_sleep_time_milli": round(asleep - deep - rem),
                                             "total_slow_wave_sleep_time_milli": round(deep), "total_rem_sleep_time_milli": round(rem),
                                             "sleep_cycle_count": 4, "disturbance_count": rng.randint(4, 14)},
                           "sleep_needed": {"baseline_milli": round(need), "need_from_sleep_debt_milli": round(rng.uniform(0, 30) * 60e3),
                                            "need_from_recent_strain_milli": round(rng.uniform(0, 20) * 60e3), "need_from_recent_nap_milli": 0},
                           "respiratory_rate": round(rng.gauss(14.6, 0.4), 1),
                           "sleep_performance_percentage": round(min(100, 100 * asleep / need)),
                           "sleep_consistency_percentage": round(rng.uniform(62, 90)),
                           "sleep_efficiency_percentage": round(100 * asleep / (asleep + awake), 1)}}
        rec = {"cycle_id": cid, "sleep_id": sid, "user_id": 1, "created_at": iso(d, 7), "updated_at": iso(d, 7), "score_state": "SCORED",
               "score": {"user_calibrating": False, "recovery_score": round(recov), "resting_heart_rate": round(rhr),
                         "hrv_rmssd_milli": round(hrv, 1), "spo2_percentage": round(rng.gauss(96, 0.7), 1),
                         "skin_temp_celsius": round(rng.gauss(33.6, 0.3), 1)}}
        works = []
        if trains:
            run = d.weekday() in (0, 4)
            works.append({"id": f"11111111-0000-4000-8000-{cid:012d}", "user_id": 1, "created_at": iso(d, 8.2), "updated_at": iso(d, 8.2),
                          "start": iso(d, 7.1), "end": iso(d, 7.1 + rng.uniform(0.7, 1.05)), "timezone_offset": "-03:00",
                          "sport_name": "running" if run else "weightlifting", "score_state": "SCORED",
                          "score": {"strain": round(rng.uniform(8, 13), 2), "average_heart_rate": round(rng.uniform(125, 148)),
                                    "max_heart_rate": round(rng.uniform(160, 176)), "kilojoule": round(rng.uniform(1400, 2600), 1),
                                    "percent_recorded": 100.0, **({"distance_meter": round(rng.uniform(5000, 9000), 1)} if run else {}),
                                    "zone_durations": {f"zone_{z}_milli": round(rng.uniform(2, 14) * 60e3)
                                                       for z in ("zero", "one", "two", "three", "four", "five")}}})
        for ep, payload in (("whoop_cycle", cycle), ("whoop_recovery", rec), ("whoop_sleep", [sleep]), ("whoop_workout", works)):
            db.save_raw(day, ep, "ok" if payload else "vazio", payload or None)
        process_day(db, day)
