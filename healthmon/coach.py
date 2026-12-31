"""Coach do plano híbrido de 12 semanas (força, corrida, natação e bike).

Motor de regras determinístico: nenhuma IA, nenhum dado sai da máquina. O plano é dado embutido; o estado
(início, versão, linha da tabela de cada semana) fica em `settings`; o que a pessoa relatou fica em
`coach_log` (sessões) e `coach_signs` (dor). Nada é presumido: sessão sem relato conta como não feita.

A triagem de saúde e os sintomas de alerta do módulo `safety` vêm sempre antes de qualquer regra daqui.
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta
from typing import Any

from . import safety
from .config import Config
from .db import Database, utcnow

DEFAULT_START = date(2027, 1, 4)
VERSIONS = {   # sessões retiradas em cada versão
    "completa": set(),
    "enxuta": {"natacao"},
    "minima": {"natacao", "sabado"},
}
VERSION_TXT = {"completa": "completa (6 dias)", "enxuta": "enxuta (5 dias)", "minima": "mínima (4 dias)"}
DAYS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
WEEKDAY_SESSIONS = {0: ["forca_inferior"], 1: ["natacao"], 2: ["corrida", "forca_superior"], 3: [],
                    4: ["forca_corpo"], 5: ["sabado"], 6: ["corrida_longa"]}
NAMES = {"forca_inferior": "Força inferior", "natacao": "Natação técnica", "corrida": "Corrida leve",
         "forca_superior": "Força superior", "forca_corpo": "Força corpo inteiro", "sabado": "Sábado",
         "corrida_longa": "Corrida leve, a mais longa"}
MINUTES = {"forca_inferior": 60, "natacao": 45, "forca_superior": 50, "forca_corpo": 60}

# (exercício, repetições mín., máx., unidade, membro inferior?)
STRENGTH = {
    "forca_inferior": [("Agachamento ou leg press", 6, 10, "rep", True), ("Terra romeno", 8, 10, "rep", True),
                       ("Afundo", 8, 10, "rep por perna", True), ("Mesa flexora", 10, 15, "rep", True),
                       ("Panturrilha", 10, 15, "rep", True), ("Prancha", 30, 45, "s", False)],
    "forca_superior": [("Supino", 6, 10, "rep", False), ("Remada", 8, 12, "rep", False),
                       ("Desenvolvimento", 8, 12, "rep", False), ("Puxada", 8, 12, "rep", False),
                       ("Bíceps e tríceps", 10, 15, "rep", False), ("Prancha lateral", 30, 30, "s", False)],
    "forca_corpo": [("Terra romeno leve", 8, 10, "rep", True), ("Supino inclinado com halteres", 8, 12, "rep", False),
                    ("Puxada ou barra fixa", 6, 10, "rep", False), ("Leg press leve", 10, 12, "rep", True),
                    ("Elevação lateral", 12, 15, "rep", False), ("Panturrilha sentado", 12, 15, "rep", True)],
}

# Tabela de 12 semanas. Corrida: (vezes, min trotando, min andando) | "teste" | ("continuo", min).
# sab: (modalidade, minutos, é teste?). series/folga: (mín., máx.).
WEEKS = [
    {"rot": "testes", "qua": "teste", "dom": (6, 1, 2), "sab": ("bike", 20, True), "series": (2, 2), "folga": (4, 4)},
    {"rot": "", "qua": (8, 1, 2), "dom": (8, 1, 2), "sab": ("bike", 45, False), "series": (2, 3), "folga": (3, 3)},
    {"rot": "", "qua": (7, 2, 2), "dom": (7, 2, 2), "sab": ("natacao", 45, False), "series": (3, 3), "folga": (3, 3)},
    {"rot": "leve", "qua": (5, 2, 2), "dom": (5, 2, 2), "sab": ("bike", 40, False), "series": (2, 2), "folga": (4, 4)},
    {"rot": "", "qua": (6, 3, 2), "dom": (6, 3, 2), "sab": ("natacao", 50, False), "series": (3, 3), "folga": (2, 3)},
    {"rot": "", "qua": (6, 4, 2), "dom": (6, 4, 2), "sab": ("bike", 60, False), "series": (3, 3), "folga": (2, 2)},
    {"rot": "", "qua": (5, 5, 1), "dom": (6, 5, 1), "sab": ("natacao", 55, False), "series": (3, 3), "folga": (2, 2)},
    {"rot": "leve", "qua": (4, 5, 1), "dom": (4, 5, 1), "sab": ("bike", 45, False), "series": (2, 2), "folga": (4, 4)},
    {"rot": "", "qua": (4, 7, 1), "dom": (4, 8, 1), "sab": ("natacao", 60, False), "series": (3, 3), "folga": (2, 2)},
    {"rot": "", "qua": (3, 10, 1), "dom": (4, 9, 1), "sab": ("bike", 75, False), "series": (3, 4), "folga": (1, 2)},
    {"rot": "", "qua": (2, 15, 1), "dom": (3, 12, 1), "sab": ("natacao", 60, False), "series": (3, 4), "folga": (1, 2)},
    {"rot": "reteste", "qua": (3, 8, 1), "dom": ("continuo", 30), "sab": ("bike", 20, True), "series": (2, 2), "folga": (3, 3)},
]
LAST = len(WEEKS) - 1
LOW_ENERGY = 2        # o check-in mede a disposição de 1 a 5
RUN_CAP = 10          # quem entrou adiantado na corrida para de avançar na linha 11 (o tendão adapta mais devagar)
TESTS = {
    "forca_inferior": "Teste: ache a carga para 8 a 10 repetições com 4 de sobra. Anote carga e repetições.",
    "forca_corpo": "Teste: ache a carga para 8 a 10 repetições com 4 de sobra. Anote carga e repetições.",
    "forca_superior": "Teste: ache a carga para 8 a 10 repetições com 4 de sobra. Anote carga e repetições.",
    "natacao": "Teste: nade contínuo e confortável, até 1 km. Anote distância e tempo.",
    "corrida": "Teste: 5 min andando e depois trote conversando, até 15 min. Anote quantos minutos até perder a conversa "
               "(escreva aqui: corri 8 min).",
    "sabado": "Teste: 20 min de bike, esforço 5 de 10. Anote potência ou nível e batimentos.",
    "corrida_longa": "Anote se houve dor nas 24 h seguintes.",
}
URGENT = ("Dor ou pressão no peito, desmaio, falta de ar intensa ou palpitações fortes são sinais de alerta: "
          "pare e procure atendimento de urgência agora (SAMU 192). Não treine.")
HELP = ("Sou o coach do seu plano. Entendo frases curtas:\n"
        "• treino (o de hoje) · amanhã · semana\n"
        "• feito · feito corrida · feito tudo · não deu\n"
        "• dor 4 joelho · sem dor\n"
        "• corri 8 min (teste da semana 1)\n"
        "• versão completa / enxuta / mínima\n"
        "• peso 87,5\n"
        "Não converso sobre outros assuntos: o que eu não entender fica guardado como anotação.")


# ------------------------------------------------------------------ estado
def _state(db: Database) -> dict[str, Any]:
    return db.get_json("coach", None) or {}


def _save(db: Database, st: dict[str, Any]) -> None:
    db.set_json("coach", st)


def active(db: Database) -> bool:
    return bool(_state(db).get("ativo"))


def activate(db: Database, today: date, start: date | None = None) -> dict[str, Any]:
    """Liga o plano. Início sempre numa segunda: a informada, 04/01/2027 se ainda não passou, ou a próxima."""
    if start is None:
        start = DEFAULT_START if today <= DEFAULT_START else today + timedelta(days=(7 - today.weekday()) % 7)
    if start.weekday() != 0:
        raise ValueError("O plano começa sempre numa segunda-feira.")
    old = _state(db)
    if old.get("inicio") == start.isoformat():          # reativar o mesmo ciclo não apaga a progressão
        old["ativo"] = True
        _save(db, old)
        return old
    st = {"ativo": True, "inicio": start.isoformat(), "versao": "completa", "semanas": {}}
    _save(db, st)
    return st


def pause(db: Database) -> None:
    st = _state(db)
    st["ativo"] = False
    _save(db, st)


def set_version(db: Database, version: str) -> None:
    if version not in VERSIONS:
        raise ValueError("Versão desconhecida: use completa, enxuta ou minima.")
    st = _state(db)
    st["versao"] = version
    _save(db, st)


def start_date(db: Database) -> date | None:
    s = _state(db).get("inicio")
    return date.fromisoformat(s) if s else None


def week_index(db: Database, day: date) -> int | None:
    """Semana corrida desde o início (0 = primeira). None antes do início ou sem plano."""
    s = start_date(db)
    if s is None or day < s:
        return None
    return (day - s).days // 7


# ------------------------------------------------------------------ registros
def planned(version: str, weekday: int) -> list[str]:
    return [k for k in WEEKDAY_SESSIONS[weekday] if k not in VERSIONS[version]]


def week_keys(version: str) -> list[tuple[int, str]]:
    return [(wd, k) for wd in range(7) for k in planned(version, wd)]


def log(db: Database, day: date, key: str, status: str, effort: float | None = None, detail: str | None = None) -> None:
    if key not in NAMES or status not in ("feito", "perdido"):
        raise ValueError("Registro de sessão inválido")
    if effort is not None and not 0 <= effort <= 10:
        raise ValueError("Esforço deve estar entre 0 e 10")
    db.x("INSERT INTO coach_log(date, session, status, effort, detail, created_at) VALUES(?,?,?,?,?,?) "
         "ON CONFLICT(date, session) DO UPDATE SET status=excluded.status, effort=COALESCE(excluded.effort, effort), "
         "detail=COALESCE(excluded.detail, detail), created_at=excluded.created_at",
         (day.isoformat(), key, status, effort, detail, utcnow()))


def logs(db: Database, start: date, end: date) -> dict[tuple[str, str], dict[str, Any]]:
    rows = db.q("SELECT * FROM coach_log WHERE date BETWEEN ? AND ?", (start.isoformat(), end.isoformat()))
    return {(r["date"], r["session"]): r for r in rows}


def report_pain(db: Database, day: date, value: float, where: str = "") -> None:
    if not 0 <= value <= 10:
        raise ValueError("Dor deve estar entre 0 e 10")
    db.x("INSERT INTO coach_signs(date, kind, value, text, created_at) VALUES(?,?,?,?,?) "
         "ON CONFLICT(date, kind) DO UPDATE SET value=excluded.value, text=excluded.text, created_at=excluded.created_at",
         (day.isoformat(), "dor", value, where[:80], utcnow()))


def _pains(db: Database, start: date, end: date) -> dict[str, dict[str, Any]]:
    return {r["date"]: r for r in db.q("SELECT * FROM coach_signs WHERE kind='dor' AND date BETWEEN ? AND ?",
                                        (start.isoformat(), end.isoformat()))}


# ------------------------------------------------------------------ progressão semanal
def _done_count(db: Database, monday: date, version: str) -> int:
    lg = logs(db, monday, monday + timedelta(days=6))
    return sum(1 for wd, k in week_keys(version)
               if (lg.get(((monday + timedelta(days=wd)).isoformat(), k)) or {}).get("status") == "feito")


def _review(done: int, total: int) -> str:
    """6–7 de 7 avança; 4–5 repete; até 3 volta. Nas versões menores vale a mesma folga (faltar até 1 avança)."""
    if done >= total - 1:
        return "avanca"
    if done >= total - 3:
        return "repete"
    return "volta"


def _run_entry(minutes: float | None) -> int:
    """Linha da corrida na semana 2, pelo teste: <3 min segue a tabela; 3–10 começa na linha 3; >10 na linha 5."""
    if minutes is None or minutes < 3:
        return 1
    return 2 if minutes <= 10 else 4


def week_plan(db: Database, w: int, store: bool = True) -> dict[str, Any]:
    """Linha da tabela, linha da corrida e versão da semana `w` (0 = primeira).

    Decidido uma vez, quando a semana anterior terminou, pelo que foi relatado nela; fica guardado para não mudar
    depois. A semana 0 é sempre a de testes."""
    st = _state(db)
    weeks = st.setdefault("semanas", {})
    if str(w) in weeks:
        return weeks[str(w)]
    base_version = st.get("versao", "completa")
    if w <= 0:
        cur = {"linha": 0, "corrida": 0, "versao": base_version, "decisao": "inicio", "feitas": None, "total": None}
    else:
        prev = week_plan(db, w - 1)
        st = _state(db)                                  # a recursão pode ter gravado semanas anteriores
        weeks = st.setdefault("semanas", {})
        monday = date.fromisoformat(st["inicio"]) + timedelta(days=7 * (w - 1))
        total = len(week_keys(prev["versao"]))
        done = _done_count(db, monday, prev["versao"])
        dec = _review(done, total)
        red = bool(prev.get("vermelho"))
        if dec == "avanca" and red:
            dec = "repete"                              # sinal vermelho na semana: não avança
        row = prev["linha"] + {"avanca": 1, "repete": 0, "volta": -1}[dec]
        finished = row > LAST
        row = max(0, min(LAST, row))
        version = st.get("versao", "completa")
        if dec == "volta":
            version = "minima"
        low_before = prev.get("feitas") is not None and prev["feitas"] < 5
        if done < 5 and low_before and st.get("versao") != "minima":   # duas semanas seguidas abaixo de 5
            st["versao"] = version = "minima"
        pains = _pains(db, monday, monday + timedelta(days=7))
        hurt = any(p["value"] > 0 for p in pains.values())
        run = prev["corrida"]
        if prev["linha"] == 0 and dec == "avanca":
            run = _run_entry(st.get("teste_corrida_min"))
        elif dec == "avanca" and not hurt:              # corrida só avança sem dor relatada
            run += 1
        elif dec == "volta":
            run -= 1
        if st.get("teste_corrida_min", 0) > 10:
            run = min(run, RUN_CAP)
        run = max(0, min(LAST, run))
        if row == LAST:
            run = LAST                                  # reteste: todos fazem a linha 12
        cur = {"linha": row, "corrida": run, "versao": version, "decisao": dec, "feitas": done, "total": total,
               "dor_na_corrida": hurt, "concluido": finished}
    if store:                                           # só grava semana que já começou
        weeks[str(w)] = cur
        _save(db, st)
    return cur


# ------------------------------------------------------------------ sinais de excesso
def signs(db: Database, day: date) -> dict[str, Any]:
    """Tabela de sinais do plano: verde, amarelo ou vermelho, com os dados que existirem."""
    out: list[dict[str, str]] = []
    rows = {r["date"]: r for r in db.daily_range((day - timedelta(days=35)).isoformat(), day.isoformat())}

    def val(d: date, k: str) -> float | None:
        return (rows.get(d.isoformat()) or {}).get(k)

    base = [v for i in range(2, 30) if (v := val(day - timedelta(days=i), "resting_hr")) is not None]
    two = [val(day, "resting_hr"), val(day - timedelta(days=1), "resting_hr")]
    if len(base) >= 7 and None not in two:
        mean = sum(base) / len(base)
        low = min(v - mean for v in two)
        if low >= 10:
            out.append({"sinal": "Batimentos ao acordar", "cor": "vermelho", "texto": "10 ou mais acima da sua média por 2 dias"})
        elif low >= 5:
            out.append({"sinal": "Batimentos ao acordar", "cor": "amarelo", "texto": "5 a 9 acima da sua média por 2 dias"})
    nights = [val(day, "sleep_seconds"), val(day - timedelta(days=1), "sleep_seconds")]
    if None not in nights:
        worst = max(nights) / 3600
        if worst < 5:
            out.append({"sinal": "Sono", "cor": "vermelho", "texto": "menos de 5 h por 2 noites"})
        elif worst < 6:
            out.append({"sinal": "Sono", "cor": "amarelo", "texto": "menos de 6 h por 2 noites"})
    pains = _pains(db, day - timedelta(days=3), day)
    recent = [pains[d] for d in sorted(pains) if date.fromisoformat(d) >= day - timedelta(days=2)]
    if recent:
        last = recent[-1]
        streak = all((pains.get((day - timedelta(days=i)).isoformat()) or {}).get("value", 0) > 0 for i in range(4))
        where = f" ({last['text']})" if last.get("text") else ""
        if last["value"] > 3 or streak:
            out.append({"sinal": "Dor", "cor": "vermelho",
                        "texto": f"dor {last['value']:.0f} de 10{where}" + (" há mais de 3 dias" if streak else "")})
        elif last["value"] > 0:
            out.append({"sinal": "Dor", "cor": "amarelo", "texto": f"dor {last['value']:.0f} de 10{where}"})
    en = [r["energy"] for i in range(7) if (r := db.q1("SELECT energy FROM checkins WHERE date=?",
                                                      ((day - timedelta(days=i)).isoformat(),))) and r["energy"] is not None]
    if len(en) >= 7 and all(e <= LOW_ENERGY for e in en):
        out.append({"sinal": "Disposição", "cor": "vermelho", "texto": "baixa há 1 semana"})
    elif len(en) >= 3 and all(e <= LOW_ENERGY for e in en[:3]):
        out.append({"sinal": "Disposição", "cor": "amarelo", "texto": "baixa por 3 dias"})
    reds = sum(1 for s in out if s["cor"] == "vermelho")
    yellows = sum(1 for s in out if s["cor"] == "amarelo")
    return {"sinais": out, "vermelhos": reds, "amarelos": yellows}


def _apply_signs(db: Database, day: date, w: int) -> dict[str, Any]:
    """Transforma os sinais em ação e guarda até quando ela vale (corte de 3 dias, descanso de 2)."""
    sg = signs(db, day)
    st = _state(db)
    changed = False
    if sg["vermelhos"] and (st.get("descanso_ate") or "") < day.isoformat():
        st["descanso_ate"] = (day + timedelta(days=1)).isoformat()
        wk = st.setdefault("semanas", {}).get(str(w))
        if wk is not None:
            wk["vermelho"] = True
        changed = True
    if sg["amarelos"] >= 2 and (st.get("corte_ate") or "") < day.isoformat():
        st["corte_ate"] = (day + timedelta(days=2)).isoformat()
        changed = True
    if changed:
        _save(db, st)
    rest = (st.get("descanso_ate") or "") >= day.isoformat()
    cut = (st.get("corte_ate") or "") >= day.isoformat()
    return {**sg, "descanso": rest, "corte": cut and not rest, "sem_aumento": bool(sg["amarelos"] or sg["vermelhos"] or cut)}


# ------------------------------------------------------------------ sessão do dia
def _cut(n: float, floor: int = 1) -> int:
    return max(floor, math.floor(n * 0.7))


def _run_text(spec: Any, cut: bool, deload: bool) -> tuple[str, int]:
    if spec == "teste":
        return "Teste de corrida", 20
    if spec[0] == "continuo":
        return f"{spec[1]} min contínuos, leve", spec[1] + 10
    n, run, walk = spec
    if deload:
        n = _cut(n, 2)
    if cut:
        n = _cut(n, 2)
    return f"{n}x ({run} min trotando + {walk} min andando)", n * (run + walk) + 10


def load_hint(db: Database, name: str, hi: int, target_rir: int, lower: bool, allow: bool) -> str:
    """Topo da faixa em todas as séries com a folga prevista: sobe 2,5 kg (superiores) ou 5 kg (inferiores)."""
    last = db.q1("SELECT date FROM workout_sets WHERE exercise=? ORDER BY date DESC LIMIT 1", (name,))
    if not last:
        return "sem registro: anote a carga usada"
    sets = db.q("SELECT reps, load_kg, rir FROM workout_sets WHERE exercise=? AND date=?", (name, last["date"]))
    load = max(s["load_kg"] or 0 for s in sets)
    rirs = [s["rir"] for s in sets if s["rir"] is not None]
    top = all((s["reps"] or 0) >= hi for s in sets) and (not rirs or min(rirs) >= target_rir)
    kg = f"{load:g}".replace(".", ",")
    if top and allow and load > 0:
        new = f"{load + (5 if lower else 2.5):g}".replace(".", ",")
        return f"suba para {new} kg (última: {kg} kg no topo da faixa)"
    return f"mantenha {kg} kg"


def session(db: Database, cfg: Config, day: date, key: str, wk: dict[str, Any], sg: dict[str, Any]) -> dict[str, Any]:
    row = WEEKS[wk["linha"]]
    deload = row["rot"] == "leve"
    test = wk["linha"] == 0
    cut = sg["corte"]
    out: dict[str, Any] = {"chave": key, "nome": NAMES[key], "linhas": [], "nota": TESTS[key] if test else ""}
    if key in STRENGTH:
        lo, hi = row["series"]
        if cut:
            lo, hi = _cut(lo), _cut(hi)
        series = f"{lo}" if lo == hi else f"{lo} a {hi}"
        flo, fhi = row["folga"]
        folga = f"{flo}" if flo == fhi else f"{flo} a {fhi}"
        from . import calibration
        allow = (not sg["sem_aumento"] and not deload and not test
                 and calibration.stage(db, day)["permite"]["progressao_de_carga"])
        out["titulo"] = NAMES[key] + (", perna moderada" if key == "forca_corpo" else "")
        out["min"] = _cut(MINUTES[key]) if cut else MINUTES[key]
        out["resumo"] = f"{series} séries por exercício, parando com {folga} repetições de sobra"
        for name, rlo, rhi, unit, lower in STRENGTH[key]:
            faixa = f"{rlo}" if rlo == rhi else f"{rlo} a {rhi}"
            hint = "" if unit == "s" else " · " + load_hint(db, name, rhi, flo, lower, allow)
            out["linhas"].append(f"{name}: {series} x {faixa} {unit}{hint}")
    elif key == "natacao":
        m = _cut(45) if cut else 45
        out.update(titulo="Natação técnica", min=m, resumo=f"{m} min, leve, foco em técnica. Melhor sem fone.")
    elif key == "sabado":
        kind, m, _ = row["sab"]
        if cut:
            m = _cut(m)
        nome = "Bike leve" if kind == "bike" else "Natação longa"
        out.update(nome=nome, titulo=nome, min=m, resumo=f"{m} min, leve: dá para falar frases completas.")
    else:
        run_row = WEEKS[wk["corrida"]]
        spec = run_row["qua" if key == "corrida" else "dom"]
        if test:
            spec = WEEKS[0]["qua" if key == "corrida" else "dom"]
        txt, m = _run_text(spec, cut, deload and run_row["rot"] != "leve")
        out.update(titulo=NAMES[key], min=m,
                   resumo=txt + ". 5 min de caminhada antes e depois. Leve = conseguir falar frases completas.")
        pains = _pains(db, day - timedelta(days=2), day)
        if any(p["value"] > 0 for p in pains.values()):
            out["nota"] = "Você relatou dor: troque a corrida por bike leve pelo mesmo tempo."
    if cut:
        out["nota"] = (out["nota"] + " " if out["nota"] else "") + "Volume cortado em 30% por 3 dias (2 sinais amarelos)."
    return out


QUIET = {"sinais": [], "vermelhos": 0, "amarelos": 0, "descanso": False, "corte": False, "sem_aumento": True}


def today(db: Database, cfg: Config, day: date, peek: bool = False) -> dict[str, Any]:
    """Tudo o que o coach sabe sobre o dia: estado, sessões, registros e bloqueios.

    `peek` serve para espiar um dia futuro: nada é decidido nem gravado."""
    st = _state(db)
    out: dict[str, Any] = {"dia": day.isoformat(), "ativo": bool(st.get("ativo")), "sessoes": [], "estado": "inativo"}
    if not st.get("ativo"):
        return out
    start = date.fromisoformat(st["inicio"])
    out.update(inicio=st["inicio"], versao=st.get("versao", "completa"))
    if day < start:
        out.update(estado="antes", texto=f"O plano começa na segunda, {start.strftime('%d/%m')}. Até lá, descanse e durma bem.")
        return out
    w = (day - start).days // 7
    wk = week_plan(db, w, store=not peek)
    out.update(semana=w + 1, linha=wk["linha"] + 1, rotulo=WEEKS[wk["linha"]]["rot"], versao_semana=wk["versao"],
               revisao=wk if w > 0 else None)
    if wk.get("concluido"):
        out.update(estado="concluido", texto="Ciclo de 12 semanas concluído. Compare o reteste com a semana 1 e monte o próximo bloco.")
        return out
    from . import training
    ready = training.readiness(db, cfg, day)
    if ready["nivel"] == "parar":
        out.update(estado="parar", texto=URGENT if ready["urgente"] else
                   "Você relatou sintomas hoje: não treine. Volte de forma gradual quando passarem.")
        return out
    stop = safety.blocked(safety.screen(db, cfg, day), "treino_plano")
    if stop:
        out.update(estado="bloqueado", texto=stop)
        return out
    sg = QUIET if peek else _apply_signs(db, day, w)
    out["sinais"] = sg
    keys = planned(wk["versao"], day.weekday())
    lg = logs(db, day, day)
    if sg["descanso"]:
        out.update(estado="descanso_forcado", pendentes=[],
                   texto="Sinal vermelho: descanse hoje e amanhã. Se a dor ou o cansaço persistirem, procure um profissional.")
        return out
    for k in keys:
        s = session(db, cfg, day, k, wk, sg)
        s["status"] = (lg.get((day.isoformat(), k)) or {}).get("status")
        out["sessoes"].append(s)
    out["pendentes"] = [s["chave"] for s in out["sessoes"] if not s["status"]]
    out["estado"] = "treino" if keys else "descanso"
    if not keys:
        out["texto"] = "Hoje é descanso. Treino perdido não se repõe: aproveite para recuperar."
    return out


def week_overview(db: Database, cfg: Config, day: date) -> list[dict[str, Any]]:
    start = start_date(db)
    if start is None or day < start:
        return []
    w = (day - start).days // 7
    monday = start + timedelta(days=7 * w)
    wk = week_plan(db, w)
    lg = logs(db, monday, monday + timedelta(days=6))
    out = []
    for wd, k in week_keys(wk["versao"]):
        d = monday + timedelta(days=wd)
        s = session(db, cfg, d, k, wk, QUIET)
        out.append({"dia": d.isoformat(), "dia_nome": DAYS[wd], "chave": k, "titulo": s["titulo"], "min": s["min"],
                    "status": (lg.get((d.isoformat(), k)) or {}).get("status")})
    return out


# ------------------------------------------------------------------ textos
def _session_text(s: dict[str, Any]) -> str:
    lines = [f"{s['titulo']} · cerca de {s['min']} min", s["resumo"]] + ["• " + ln for ln in s["linhas"]]
    if s.get("nota"):
        lines.append(s["nota"])
    return "\n".join(lines)


def day_text(db: Database, cfg: Config, day: date, greet: bool = False, peek: bool = False) -> str:
    t = today(db, cfg, day, peek)
    if not t["ativo"]:
        return "O plano não está ativo. Escreva 'ativar plano' para começar."
    if t["estado"] != "treino":
        return t.get("texto", "")
    head = f"{DAYS[day.weekday()]}, semana {t['semana']}" + (f" ({t['rotulo']})" if t["rotulo"] else "")
    parts = [head]
    rv = t.get("revisao")
    if greet and day.weekday() == 0 and rv and rv.get("feitas") is not None:
        dec = {"avanca": "avançamos", "repete": "repetimos a semana", "volta": "voltamos uma semana, na versão mínima"}[rv["decisao"]]
        parts.append(f"Semana passada: {rv['feitas']} de {rv['total']} sessões. Decisão: {dec}.")
    parts += [_session_text(s) + (" ✓ feito" if s["status"] == "feito" else "") for s in t["sessoes"]]
    if len(t["sessoes"]) == 2:
        parts.append("Pode dividir: corrida cedo, força à noite. Se for tudo junto, a força vem primeiro.")
    sg = t.get("sinais") or {}
    if sg.get("sinais") and not sg.get("corte"):
        parts.append("Atenção: " + "; ".join(f"{x['sinal']}: {x['texto']}" for x in sg["sinais"]) + ". Hoje sem aumento de carga.")
    return "\n\n".join(parts)


def headline(db: Database, cfg: Config, day: date) -> str | None:
    """Uma linha sem dados de saúde, para a notificação: só o nome e a duração dos treinos do dia."""
    if not active(db):
        return None
    t = today(db, cfg, day)
    if t["estado"] != "treino":
        return {"descanso": "Hoje é descanso.", "antes": t.get("texto")}.get(t["estado"], "Veja o Coach antes de treinar hoje.")
    return f"{DAYS[day.weekday()]}, semana {t['semana']}: " + " + ".join(f"{s['titulo']} ({s['min']} min)" for s in t["sessoes"])


def morning(db: Database, cfg: Config, day: date) -> str | None:
    """Mensagem da manhã; None se o plano não estiver ativo. Também fica guardada na conversa."""
    if not active(db):
        return None
    text = day_text(db, cfg, day, greet=True)
    if not db.q1("SELECT 1 FROM coach_messages WHERE date=? AND kind='manha'", (day.isoformat(),)):
        say(db, day, "coach", text, kind="manha")
    return text


def evening(db: Database, cfg: Config, day: date) -> str | None:
    """Lembrete da noite: só quando há sessão do dia sem relato. Uma vez por dia."""
    if not active(db):
        return None
    t = today(db, cfg, day)
    if t["estado"] != "treino" or not t["pendentes"]:
        return None
    if db.q1("SELECT 1 FROM coach_messages WHERE date=? AND kind='noite'", (day.isoformat(),)):
        return None
    names = " e ".join(s["nome"].lower() for s in t["sessoes"] if not s["status"])
    text = f"Treinou hoje? Falta registrar: {names}. Responda 'feito' ou 'não deu'."
    say(db, day, "coach", text, kind="noite")
    return text


# ------------------------------------------------------------------ conversa
def say(db: Database, day: date, role: str, text: str, kind: str = "", channel: str = "painel") -> None:
    db.insert("coach_messages", {"created_at": utcnow(), "date": day.isoformat(), "role": role, "text": text[:2000],
                                 "kind": kind, "channel": channel})


def messages(db: Database, limit: int = 60) -> list[dict[str, Any]]:
    rows = db.q("SELECT id, created_at, date, role, text, channel FROM coach_messages ORDER BY id DESC LIMIT ?", (limit,))
    return list(reversed(rows))


_HINTS = (("corrida_longa", ("corrida", "corri", "trote")), ("corrida", ("corrida", "corri", "trote")),
          ("forca_inferior", ("forca", "musculacao", "academia", "inferior", "perna")),
          ("forca_superior", ("forca", "musculacao", "academia", "superior")),
          ("forca_corpo", ("forca", "musculacao", "academia", "corpo")),
          ("natacao", ("natacao", "nadei", "piscina")), ("sabado", ("bike", "pedal", "natacao", "nadei", "piscina")))
_DONE = re.compile(r"\b(feito|feita|fiz|treinei|concluido|concluida|completei|terminei)\b")
_MISS = re.compile(r"\b(nao deu|nao treinei|nao fiz|nao consegui|perdi|pulei|faltei)\b")


def _pick(text: str, pending: list[str]) -> list[str]:
    if re.search(r"\b(tudo|todos|todas|os dois|ambos)\b", text) or len(pending) == 1:
        return pending
    return [k for k in pending if any(h in text for hk, hs in _HINTS if hk == k for h in hs)]


def understand(db: Database, cfg: Config, raw: str, day: date) -> str | None:
    """Responde a uma frase curta. None quando não entende (quem chama decide o que fazer com o texto)."""
    text = safety.norm(raw)
    if not text:
        return None
    flags = safety.symptom_flags({"notes": raw})
    if any(flags[k] for k, (_, urgent) in safety.SYMPTOMS.items() if urgent):
        return URGENT
    if re.search(r"\b(ativar|comecar|iniciar)\b.*\bplano\b", text):
        st = activate(db, day)
        return (f"Plano ativado. Início na segunda, {date.fromisoformat(st['inicio']).strftime('%d/%m/%Y')}, "
                "com a semana de testes. Todo dia de manhã eu mando o treino.")
    if re.search(r"\b(pausar|parar|desativar)\b.*\bplano\b", text):
        pause(db)
        return "Plano pausado. Escreva 'ativar plano' para retomar de onde parou."
    if not active(db):
        return None
    if text in ("ajuda", "help", "start", "comandos", "oi", "ola", "bom dia", "boa tarde", "boa noite"):
        return HELP
    m = re.search(r"\bversao (completa|enxuta|minima)\b", text)
    if m:
        set_version(db, m.group(1))
        return f"Versão {VERSION_TXT[m.group(1)]} a partir da próxima semana."
    m = re.search(r"\bpeso (\d{2,3}(?: \d{1,2})?)\b", text)
    if m:
        from . import profile
        kg = float(m.group(1).replace(" ", "."))
        profile.record_weight(db, day.isoformat(), kg, source="coach")
        return f"Peso registrado: {str(kg).replace('.', ',')} kg."
    if re.search(r"\bsem dor\b|\bdor 0\b|\bzero dor\b", text):
        report_pain(db, day, 0)
        return "Anotado: sem dor. A corrida segue a progressão."
    m = re.search(r"\bdor (?:de |nota |nivel )?(\d{1,2})\b(?: de 10)?(.*)", text)
    if m and int(m.group(1)) <= 10:
        v = int(m.group(1))
        where = re.sub(r"^\s*(no|na|nos|nas|em)\s+", "", m.group(2)).strip()
        report_pain(db, day, v, where)
        if v > 3:
            return ("Anotado. Dor acima de 3: pare o que causa a dor e descanse hoje e amanhã. "
                    "Se mudar o movimento ou passar de 3 dias, procure um profissional.")
        return ("Anotado. Dor leve: mantenha o plano sem subir carga e troque a corrida por bike leve pelo mesmo tempo "
                "enquanto durar. A corrida só avança com zero dor.")
    if re.fullmatch(r"(qual )?(e )?(o )?(meu )?(treino|hoje)( de hoje| hoje)?", text):
        return day_text(db, cfg, day)
    if re.search(r"\bamanha\b", text):
        return "Amanhã:\n\n" + day_text(db, cfg, day + timedelta(days=1), peek=True)
    if re.search(r"\bsemana\b", text):
        ov = week_overview(db, cfg, day)
        if not ov:
            return today(db, cfg, day).get("texto") or "Ainda não há semana em andamento."
        mark = {"feito": "✓", "perdido": "✗", None: "·"}
        return "\n".join(f"{mark[o['status']]} {o['dia_nome']}: {o['titulo']} ({o['min']} min)" for o in ov) + \
            f"\n\nFeitas: {sum(1 for o in ov if o['status'] == 'feito')} de {len(ov)}."
    done, miss = _DONE.search(text), _MISS.search(text)
    m = re.search(r"\bcorri (\d{1,2}) ?min", text)
    if m or done or miss:
        t = today(db, cfg, day)
        if t["estado"] != "treino":
            return t.get("texto") or "Hoje não há treino do plano para registrar."
        pending = t["pendentes"]
        if not pending:
            return "Os treinos de hoje já estão registrados."
        if m:
            keys = [k for k in pending if k in ("corrida", "corrida_longa")]
            if not keys:
                return "Hoje não há corrida do plano para registrar."
            if t["linha"] == 1 and keys[0] == "corrida":
                st = _state(db)
                st["teste_corrida_min"] = int(m.group(1))
                _save(db, st)
            log(db, day, keys[0], "feito", detail=raw[:200])
            return f"Corrida registrada: {m.group(1)} min. Amanhã cedo, me diga se houve dor (ex.: sem dor, ou dor 2 canela)."
        keys = _pick(text, pending)
        if not keys:
            names = ", ".join(NAMES[k].lower() for k in pending)
            return f"Hoje tem {names}. Qual? Ex.: 'feito corrida', 'feito força' ou 'feito tudo'."
        if miss:
            for k in keys:
                log(db, day, k, "perdido", detail=raw[:200])
            return "Registrado como não feito. Treino perdido não se repõe: seguimos com o próximo do plano."
        e = re.search(r"\besforco (\d{1,2})\b", text)
        for k in keys:
            log(db, day, k, "feito", effort=float(e.group(1)) if e and int(e.group(1)) <= 10 else None, detail=raw[:200])
        left = [k for k in pending if k not in keys]
        tail = f" Falta: {', '.join(NAMES[k].lower() for k in left)}." if left else ""
        run = any(k.startswith("corrida") for k in keys)
        return "Boa. Registrado: " + ", ".join(NAMES[k].lower() for k in keys) + "." + tail + \
            (" Amanhã cedo, me diga se houve dor." if run else "")
    return None


def chat(db: Database, cfg: Config, raw: str, day: date, channel: str = "painel") -> str:
    """Conversa do painel: guarda a pergunta e a resposta; o que não entende vira anotação."""
    raw = raw.strip()[:600]
    say(db, day, "voce", raw, channel=channel)
    reply = understand(db, cfg, raw, day)
    if reply is None:
        from . import inbox
        inbox.add_note(db, day.isoformat(), raw, source="coach")
        reply = ("Não entendi como comando do plano, então guardei como anotação. Escreva 'ajuda' para ver o que eu entendo."
                 if active(db) else "O plano ainda não está ativo. Escreva 'ativar plano' para começar.")
    say(db, day, "coach", reply, channel=channel)
    return reply
