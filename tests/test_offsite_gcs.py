"""Cópia externa no Google Cloud Storage, com o Google simulado em memória. Nenhum dado real."""
import io
import json
from urllib.parse import unquote

import pytest

from healthmon import backup, cli, offsite
from healthmon.config import load_config

TOKEN = "ya29.token-de-teste-nao-real"


class Resp:
    def __init__(self, code=200, body=b""):
        self.status_code, self._b = code, body

    def json(self):
        return json.loads(self._b)

    def iter_content(self, n):
        yield self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http")

    def close(self):
        pass


class Gcs:
    def __init__(self, bucket="meu-bucket", scope_ok=True, metadata_ok=True):
        self.bucket, self.objs, self.scope_ok, self.metadata_ok, self.calls = bucket, {}, scope_ok, metadata_ok, []

    def get(self, url, headers=None, timeout=None):                 # servidor de metadados
        assert url == offsite.GCS_METADATA and headers == {"Metadata-Flavor": "Google"}
        if not self.metadata_ok:
            raise OSError("sem rota")
        return Resp(200, json.dumps({"access_token": TOKEN, "expires_in": 3600}).encode())

    def request(self, method, url, timeout=None, allow_redirects=None, headers=None, params=None, data=None, stream=None):
        assert headers["Authorization"] == "Bearer " + TOKEN and allow_redirects is False
        self.calls.append((method, url))
        if not self.scope_ok:
            return Resp(403)
        up, api = f"{offsite.GCS_API}/upload/storage/v1/b/{self.bucket}/o", f"{offsite.GCS_API}/storage/v1/b/{self.bucket}/o"
        if method == "POST" and url == up:
            self.objs[params["name"]] = data.read()
            return Resp(200, b"{}")
        if method == "GET" and url == api:
            names = sorted(n for n in self.objs if n.startswith(params.get("prefix", "")))
            return Resp(200, json.dumps({"items": [{"name": n, "size": str(len(self.objs[n]))} for n in names]}).encode())
        if method == "GET" and url.startswith(api + "/") and params == {"alt": "media"}:
            name = unquote(url[len(api) + 1:])
            return Resp(200, self.objs[name]) if name in self.objs else Resp(404)
        return Resp(404)


@pytest.fixture
def gcs(cfg, monkeypatch):
    g = Gcs()
    monkeypatch.setattr(offsite.requests, "get", g.get)
    monkeypatch.setattr(offsite.requests, "request", g.request)
    offsite._gcs_token.clear()
    cfg.data.setdefault("backup", {})["offsite_bucket"] = g.bucket
    return g


def test_backup_goes_to_the_bucket_is_verified_and_can_be_restored_from_it(cfg, db, gcs, tmp_path, caplog):
    priv, pub = backup.generate_recovery_keypair()
    backup.save_public_key(cfg, pub)
    caplog.set_level(10)
    p = backup.create_backup(cfg)
    assert offsite.configured(cfg) and offsite.sync_latest(cfg, espera_base=0)["status"] == "ok"
    assert list(gcs.objs) == [p.name] and gcs.objs[p.name] == p.read_bytes()
    assert offsite.sync_latest(cfg)["status"] == "em_dia"
    got = offsite.download_latest(cfg, tmp_path / "dl")
    assert got.read_bytes() == p.read_bytes() and oct(got.stat().st_mode)[-3:] == "600"
    assert [b["arquivo"] for b in offsite.list_backups(cfg)] == [p.name]
    assert TOKEN not in caplog.text and TOKEN not in json.dumps(offsite.status(cfg)) and TOKEN not in (cfg.home / offsite.STATE_FILE).read_text()
    assert priv not in caplog.text


def test_missing_storage_permission_gives_a_clear_error_without_the_token(cfg, db, gcs):
    backup.save_public_key(cfg, backup.generate_recovery_keypair()[1])
    backup.create_backup(cfg)
    gcs.scope_ok = False
    r = offsite.sync_latest(cfg, espera_base=0)
    assert r["status"] == "erro" and "Read Write" in r["erro"] and TOKEN not in json.dumps(r)
    assert offsite.status(cfg)["falhas_consecutivas"] == 1


def test_outside_google_cloud_the_error_is_clear(cfg, db, gcs):
    backup.save_public_key(cfg, backup.generate_recovery_keypair()[1])
    backup.create_backup(cfg)
    gcs.metadata_ok = False
    r = offsite.sync_latest(cfg, espera_base=0)
    assert r["status"] == "erro" and "credencial da VM" in r["erro"]


def test_invalid_bucket_name_and_foreign_objects_are_refused(cfg, gcs):
    gcs.objs.update({"healthmon-20260101-000000.hmbk": b"x", "../x.hmbk": b"y", "outro.txt": b"z"})
    assert [b["arquivo"] for b in offsite.list_backups(cfg)] == ["healthmon-20260101-000000.hmbk"]
    with pytest.raises(offsite.OffsiteError):
        offsite.download(cfg, "outro.txt", cfg.home / "x")
    cfg.data["backup"]["offsite_bucket"] = "Bucket/../outro"
    with pytest.raises(offsite.OffsiteError):
        offsite.list_remote(cfg)
    assert gcs.calls[-1][1].count("meu-bucket") == 1                 # nenhuma chamada saiu com o nome inválido


def test_bucket_is_set_by_command_and_each_person_gets_a_prefix(cfg, monkeypatch):
    from healthmon import people as ppl
    assert cli.main(["definir-config", "backup", "offsite_bucket", "meu-bucket"]) == 0
    root = load_config(cfg.home)
    assert offsite.gcs_bucket(root) == "meu-bucket" and offsite.configured(root)
    ppl.People(root).add("ana", "Ana")
    ana = ppl.person_config(root, "ana")
    assert offsite.gcs_bucket(ana) == "meu-bucket" and offsite._prefix(ana) == "ana/"
