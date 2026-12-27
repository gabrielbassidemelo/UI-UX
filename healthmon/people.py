"""Contas da família: cada pessoa tem a própria pasta, com banco, senha, tokens da pulseira e backups separados.

    $HEALTHMON_HOME/                 configuração e segredos COMPARTILHADOS (app do WHOOP, URL do bucket, endereço do painel)
    $HEALTHMON_HOME/pessoas/<id>/    tudo o que é de UMA pessoa: healthmon.db, dashboard_auth.json, whoop_tokens.json,
                                     relatorios/, exames/, backups/, pessoa.json

A separação é por arquivo: não existe coluna de usuário nem consulta que alcance o banco de outra pessoa.
No servidor web, cada requisição é ligada à pessoa da sessão por uma variável de contexto; sem pessoa ligada,
qualquer acesso ao banco falha (em vez de cair no banco de alguém).

Quem administra o servidor tem acesso técnico às pastas de todos. Isso é informado no roteiro de implantação.
"""
from __future__ import annotations

import contextvars
import json
import re
import shutil
import threading
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Config, _deep_merge, ensure_private_dir, load_secrets_file, write_private_file
from .db import Database

ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,23}$")
RESERVED = {"admin", "root", "static", "api", "login", "whoop", "pessoas", "todas", "todos"}
SHARED_SECRETS = {"WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET", "OCI_PAR_URL", "GARMIN_PERSONAL_API_KEY"}
PERSONAL_SECRETS = {"TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"}
MAX_PEOPLE = 10                      # limite do nível gratuito de apps do WHOOP (10 membros conectados)


@dataclass(frozen=True)
class Person:
    pid: str
    nome: str
    cfg: Config
    db: Database


_current: contextvars.ContextVar[Person | None] = contextvars.ContextVar("healthmon_pessoa", default=None)


def current() -> Person | None:
    return _current.get()


def bind(person: Person | None):
    return _current.set(person)


def unbind(token) -> None:
    _current.reset(token)


class NoPerson(RuntimeError):
    pass


class _Proxy:
    """Encaminha cada acesso para o objeto da pessoa ligada à requisição. Sem pessoa: erro (ou o valor
    compartilhado, quando há um `fallback`, usado só para a configuração)."""

    def __init__(self, attr: str, fallback: Any = None):
        object.__setattr__(self, "_attr", attr)
        object.__setattr__(self, "_fallback", fallback)

    def _target(self) -> Any:
        p = _current.get()
        if p is not None:
            return getattr(p, object.__getattribute__(self, "_attr"))
        fb = object.__getattribute__(self, "_fallback")
        if fb is None:
            raise NoPerson("nenhuma pessoa ligada a esta requisição")
        return fb

    def __getattr__(self, name: str) -> Any:
        return getattr(self._target(), name)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("objeto somente leitura")

    def __repr__(self) -> str:
        return "<proxy da pessoa atual>"


def people_dir(root: Config) -> Path:
    return root.home / "pessoas"


def enabled(root: Config) -> bool:
    return people_dir(root).is_dir()


def person_config(root: Config, pid: str) -> Config:
    """Configuração da pessoa: a compartilhada, mais o config.toml próprio (opcional), com a pasta dela como HOME."""
    home = people_dir(root) / pid
    data = root.data
    own = home / "config.toml"
    if own.exists():
        data = _deep_merge(data, tomllib.loads(own.read_text(encoding="utf-8")))
    # Avisos de uma pessoa só vão para o iPhone DELA (push do painel). Telegram e e-mail configurados na raiz
    # pertencem a quem administra: herdá-los mandaria os avisos de todos para uma pessoa só.
    notif = dict(root.data.get("notificacoes", {}))
    notif["canais"] = ["push"]
    notif["nivel_conteudo"] = "minimo"
    for k in ("email_para", "email_de", "smtp_host", "smtp_usuario"):
        notif.pop(k, None)
    # A pessoa pode ter os PRÓPRIOS canais (ex.: o Telegram dela), gravados na pasta dela por `configurar-telegram`.
    own_cfg = tomllib.loads(own.read_text(encoding="utf-8")).get("notificacoes", {}) if own.exists() else {}
    own_secrets = {k: v for k, v in (load_secrets_file(home / "secrets.env") if (home / "secrets.env").exists() else {}).items()
                   if k in PERSONAL_SECRETS}
    if isinstance(own_cfg.get("canais"), list):
        notif["canais"] = [c for c in own_cfg["canais"] if c == "push" or (c == "telegram" and own_secrets.get("TELEGRAM_BOT_TOKEN"))] or ["push"]
    if own_cfg.get("nivel_conteudo") in ("minimo", "completo"):
        notif["nivel_conteudo"] = own_cfg["nivel_conteudo"]
    data = {**data, "notificacoes": notif}
    data = _deep_merge(data, {"backup": {"offsite_prefixo": f"{pid}/", "diretorio": ""}})
    shared = {k: v for k, v in root.secrets.items() if k in SHARED_SECRETS}
    return Config(home=home, data=data, secrets={**shared, **own_secrets}, shared_home=root.home, person_id=pid)


class People:
    def __init__(self, root: Config):
        self.root = root
        self._cache: dict[str, Person] = {}
        self._lock = threading.Lock()

    def ids(self) -> list[str]:
        d = people_dir(self.root)
        return sorted(p.name for p in d.iterdir() if p.is_dir() and ID_RE.match(p.name)) if d.is_dir() else []

    def get(self, pid: Any) -> Person | None:
        if not isinstance(pid, str) or not ID_RE.match(pid) or not (people_dir(self.root) / pid).is_dir():
            return None
        with self._lock:
            if pid not in self._cache:
                cfg = person_config(self.root, pid)
                meta = cfg.home / "pessoa.json"
                nome = json.loads(meta.read_text(encoding="utf-8")).get("nome", pid) if meta.exists() else pid
                self._cache[pid] = Person(pid, str(nome)[:60], cfg, Database(cfg.db_path))
            return self._cache[pid]

    def all(self) -> list[Person]:
        return [p for p in (self.get(i) for i in self.ids()) if p]

    def add(self, pid: str, nome: str) -> Person:
        pid = (pid or "").strip().lower()
        if not ID_RE.match(pid) or pid in RESERVED:
            raise ValueError("Identificador inválido: use de 2 a 24 letras minúsculas, números, '-' ou '_', começando por letra.")
        if len(self.ids()) >= MAX_PEOPLE:
            raise ValueError(f"Limite de {MAX_PEOPLE} pessoas atingido.")
        home = people_dir(self.root) / pid
        if home.exists():
            raise ValueError("Já existe uma pessoa com esse identificador.")
        ensure_private_dir(people_dir(self.root))
        ensure_private_dir(home)
        for sub in ("relatorios", "exames", "backups", "tokens"):
            ensure_private_dir(home / sub)
        write_private_file(home / "pessoa.json", json.dumps({"nome": (nome or pid).strip()[:60]}, ensure_ascii=False))
        p = self.get(pid)
        p.db.set_setting("pessoa", pid)                       # cria o banco
        return p

    def remove(self, pid: str) -> None:
        p = self.get(pid)
        if p is None:
            raise ValueError("Pessoa não encontrada.")
        with self._lock:
            self._cache.pop(pid, None)
        shutil.rmtree(p.cfg.home)


def proxies(root: Config) -> tuple[Any, Any]:
    """(cfg, db) para o servidor web em modo família."""
    return _Proxy("cfg", fallback=root), _Proxy("db")
