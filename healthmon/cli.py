"""Linha de comando do healthmon (`healthmon --help`)."""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path

from .config import init_home, load_config


def _setup_logging(cfg, verbose: bool) -> None:
    cfg.home.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        import os
        logf = cfg.home / "healthmon.log"
        os.close(os.open(logf, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600))
        logf.chmod(0o600)
        handlers.append(logging.FileHandler(logf, encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # A biblioteca garminconnect pode logar URLs com identificadores em DEBUG: manter em WARNING.
    logging.getLogger("garminconnect").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="healthmon", description="Monitoramento pessoal de saúde (WHOOP ou Garmin) — privado.")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--pessoa", help="modo família: identificador da pessoa (ou 'todas') a que o comando se aplica")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="cria $HEALTHMON_HOME com config.toml e secrets.env")
    lg = sub.add_parser("login", help="login único no Garmin Connect (senha não é armazenada)")
    lg.add_argument("--email")
    sy = sub.add_parser("sync", help="sincroniza os últimos dias")
    sy.add_argument("--dias", type=int, default=None)
    bf = sub.add_parser("historico", help="importa histórico (ex.: --dias 365)")
    bf.add_argument("--dias", type=int, default=90)
    sub.add_parser("reprocessar", help="recalcula métricas a partir dos JSON brutos salvos")
    rp = sub.add_parser("relatorio", help="gera um relatório agora")
    rp.add_argument("tipo", choices=["diario", "noturno", "semanal", "mensal"])
    rp.add_argument("--data", help="AAAA-MM-DD (mensal: qualquer dia do mês)")
    rp.add_argument("--notificar", action="store_true")
    sub.add_parser("disponibilidade", help="lista quais indicadores seu dispositivo está fornecendo")
    sub.add_parser("status", help="estado geral do sistema")
    sub.add_parser("senha-dashboard", help="define a senha de acesso ao dashboard")
    sv = sub.add_parser("dashboard", help="inicia só o dashboard")
    sv.add_argument("--host")
    sv.add_argument("--porta", type=int)
    sub.add_parser("executar", help="serviço completo: agendador + dashboard (uso em produção)")
    bk = sub.add_parser("backup", help="cria backup criptografado")
    bk.add_argument("--destino")
    rs = sub.add_parser("restaurar", help="restaura um backup .hmbk (sem arquivo: baixa o mais recente da cópia externa)")
    rs.add_argument("arquivo", nargs="?")
    ck = sub.add_parser("chaves-recuperacao", help="gera o par de chaves do backup; a chave de recuperação aparece UMA vez")
    ck.add_argument("--forcar", action="store_true", help="substitui a chave pública existente (backups antigos seguem exigindo a chave antiga)")
    be = sub.add_parser("backup-externo", help="envia o último backup para a cópia externa, ou mostra o estado")
    be.add_argument("--status", action="store_true")
    be.add_argument("--contar", action="store_true", help="imprime quantos backups existem na cópia externa")
    sub.add_parser("trocar-chave-garmin", help="troca a chave pessoal da Garmin (digitação oculta) e a data de expiração")
    ds = sub.add_parser("definir-segredo", help="grava um segredo em secrets.env com digitação oculta (ex.: OCI_PAR_URL)")
    ds.add_argument("nome")
    dc = sub.add_parser("definir-config", help="ajusta um valor não secreto do config.toml (uso do script de instalação)")
    dc.add_argument("secao"); dc.add_argument("chave"); dc.add_argument("valor")
    vb = sub.add_parser("verificar-backup", help="confere a integridade de um backup (o mais recente, se omitido)")
    vb.add_argument("arquivo", nargs="?")
    vb.add_argument("--com-chave", action="store_true", help="pede a chave de recuperação e decifra para conferir o banco")
    dm = sub.add_parser("demo", help="popula um banco com dados SIMULADOS (use HEALTHMON_HOME separado)")
    dm.add_argument("--dias", type=int, default=120)
    ia = sub.add_parser("ia-nuvem", help="consentimento para IA em nuvem")
    ia.add_argument("acao", choices=["previa", "consentir", "revogar", "status"])
    sub.add_parser("testar-notificacao", help="envia mensagem de teste pelos canais configurados")
    pa = sub.add_parser("pessoa-adicionar", help="modo família: cria a conta de uma pessoa (pede a senha dela)")
    pa.add_argument("id"); pa.add_argument("nome")
    sub.add_parser("pessoas", help="modo família: lista as contas")
    ps = sub.add_parser("pessoa-senha", help="modo família: redefine a senha de uma pessoa")
    ps.add_argument("id")
    pr = sub.add_parser("pessoa-remover", help="modo família: apaga a conta e TODOS os dados de uma pessoa neste servidor")
    pr.add_argument("id")
    sub.add_parser("configurar-telegram", help="liga o envio dos relatórios e avisos para o SEU Telegram (token digitado oculto)")
    sub.add_parser("whoop", help="estado da conexão com o WHOOP e o endereço de retorno a cadastrar no app do WHOOP")
    sub.add_parser("validar-whoop", help="valida a API do WHOOP: token, renovação, estrutura, unidades, fuso, histórico (sem valores)")
    sub.add_parser("desconectar-whoop", help="revoga o acesso no WHOOP e apaga os tokens do servidor")
    sub.add_parser("conferir-app", help="mostra os valores de ontem para você comparar com o app da pulseira")
    sub.add_parser("validar-garmin", help="valida a API oficial: autenticação, renovação, estrutura, unidades, fuso, histórico (sem valores)")
    sub.add_parser("conferir-garmin", help="mostra os valores de ontem para você comparar com o app Garmin Connect")
    kbp = sub.add_parser("kb", help="base científica: verificar referências no Crossref ou buscar")
    kbp.add_argument("acao", choices=["verificar", "buscar", "listar"])
    kbp.add_argument("termo", nargs="?")
    al = sub.add_parser("alimentos", help="base de alimentos: baixar-taco | importar ARQUIVO --fonte NOME")
    al.add_argument("acao", choices=["baixar-taco", "importar", "contar"])
    al.add_argument("arquivo", nargs="?")
    al.add_argument("--fonte", default="CSV")
    al.add_argument("--url")
    ex = sub.add_parser("exames", help="importa exames de um CSV (data,analito,valor,unidade,ref_min,ref_max,laboratorio)")
    ex.add_argument("arquivo")
    sub.add_parser("plano", help="mostra o plano do dia")
    xp = sub.add_parser("exportar", help="exporta TODOS os seus dados para um arquivo JSON (portabilidade)")
    xp.add_argument("destino")
    dl = sub.add_parser("apagar-dados", help="apaga definitivamente banco, tokens, relatórios, exames e backups")
    dl.add_argument("--confirmar", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "init":
        home = init_home()
        print(f"Diretório criado: {home}\n- Edite {home/'config.toml'}\n- Preencha segredos em {home/'secrets.env'} (permissão 600)\n"
              "- Depois: healthmon senha-dashboard, healthmon trocar-chave-garmin, healthmon validar-garmin e healthmon historico --dias 90\n"
              "- Em servidor, use o roteiro guiado: deploy/oracle/configurar.sh (docs/IMPLANTACAO.md)")
        return 0

    cfg = load_config()
    _setup_logging(cfg, args.verbose)
    from .db import Database
    from . import people as ppl
    root = cfg
    fam = ppl.People(root)

    def ask_password(prompt: str) -> str | None:
        p1 = getpass.getpass(prompt)
        if p1 != getpass.getpass("Repita: "):
            print("As senhas não conferem.")
            return None
        return p1

    if args.cmd == "pessoa-adicionar":
        from .auth import set_password
        try:
            p = fam.add(args.id, args.nome)
        except ValueError as e:
            print(e)
            return 1
        pw = ask_password(f"Senha de {p.nome} para o painel (mín. 10 caracteres; a própria pessoa deve digitar): ")
        try:
            if pw is None:
                raise ValueError("senha não confirmada")
            set_password(p.cfg, pw)
        except ValueError as e:
            fam.remove(p.pid)
            print(f"Conta não criada: {e}")
            return 1
        print(f"Conta criada: usuário '{p.pid}' ({p.nome}). Reinicie o serviço para ativar as tarefas automáticas dela\n"
              "(docker compose restart healthmon). Depois ela entra no painel, responde o perfil e conecta a própria pulseira.")
        return 0
    if args.cmd == "pessoas":
        from . import whoop as _w
        for p in fam.all():
            print(f"  {p.pid:24s} {p.nome:30s} pulseira: {'conectada' if _w.connected(p.cfg) else 'não conectada'}")
        if not fam.ids():
            print("Nenhuma conta de pessoa (modo de um usuário só).")
        return 0
    if args.cmd == "pessoa-senha":
        from .auth import set_password
        p = fam.get(args.id)
        if p is None:
            print("Pessoa não encontrada.")
            return 1
        pw = ask_password(f"Nova senha de {p.nome}: ")
        try:
            if pw is None:
                raise ValueError("senha não confirmada")
            set_password(p.cfg, pw)
        except ValueError as e:
            print(e)
            return 1
        print("Senha trocada; as sessões abertas dessa pessoa foram encerradas.")
        return 0
    if args.cmd == "pessoa-remover":
        p = fam.get(args.id)
        if p is None:
            print("Pessoa não encontrada.")
            return 1
        if input(f"Isto apaga TODOS os dados de {p.nome} neste servidor, sem volta. Digite APAGAR {p.pid}: ").strip() != f"APAGAR {p.pid}":
            print("Nada foi apagado.")
            return 1
        from . import whoop as _w
        _w.disconnect(p.cfg)
        fam.remove(p.pid)
        print("Conta e dados apagados. As cópias no bucket e no iPhone da pessoa não são alcançadas por este comando.")
        return 0

    SHARED = {"dashboard", "executar", "definir-segredo", "definir-config", "kb", "chaves-recuperacao"}
    if ppl.enabled(root) and args.cmd not in SHARED:
        import os
        who = args.pessoa or os.environ.get("HEALTHMON_PESSOA")
        if who == "todas":
            if args.cmd in ("restaurar", "exportar", "apagar-dados", "senha-dashboard", "ia-nuvem", "desconectar-whoop"):
                print("Este comando precisa de UMA pessoa: use --pessoa ID.")
                return 1
            rc, base, skip = 0, [], False
            for a in (argv if argv is not None else sys.argv[1:]):      # remove só a opção --pessoa e o valor dela
                if skip:
                    skip = False
                elif a == "--pessoa":
                    skip = True
                elif not a.startswith("--pessoa="):
                    base.append(a)
            for pid in fam.ids():
                print(f"== {pid} ==")
                rc = main(["--pessoa", pid] + base) or rc
            return rc
        p = fam.get(who)
        if p is None:
            print("Modo família: informe a pessoa com --pessoa ID (ou --pessoa todas). Contas: " + (", ".join(fam.ids()) or "nenhuma"))
            return 1
        cfg = p.cfg
    elif args.pessoa and args.cmd == "chaves-recuperacao":
        if fam.get(args.pessoa) is None:
            print("Pessoa não encontrada. Contas: " + (", ".join(fam.ids()) or "nenhuma"))
            return 1
        cfg = fam.get(args.pessoa).cfg                        # chave de recuperação própria (opcional)
    elif args.pessoa and not ppl.enabled(root):
        print("--pessoa só vale no modo família (crie as contas com pessoa-adicionar).")
        return 1
    db = Database(cfg.db_path) if not (ppl.enabled(root) and args.cmd in SHARED) else None

    if args.cmd == "login":
        if cfg.get("garmin", "fonte", "oficial") != "nao_oficial":
            print("A fonte padrão é a API oficial da Garmin, que não usa login com senha.\n"
                  "Gere a chave em https://connect.garmin.com/app/settings/personalApiToken e grave em\n"
                  f"{cfg.home / 'secrets.env'} como GARMIN_PERSONAL_API_KEY=...  Depois: healthmon validar-garmin")
            return 1
        from .garmin import GarminConnectSource
        GarminConnectSource(cfg).interactive_login(args.email)
        print(f"Login concluído. Tokens salvos em {cfg.token_dir} (permissão 600). A senha não foi armazenada.")
        return 0

    if args.cmd in ("sync", "historico"):
        from .service import Service
        from .sync import recent_days
        n = args.dias
        svc = Service(cfg, db)
        days = recent_days(cfg, n) if n else None
        if args.cmd == "historico" and hasattr(svc.source, "fetch_range"):
            from .sync import sync_range, today_local
            end = today_local(cfg)
            res = sync_range(cfg, db, svc.source, (end - timedelta(days=n - 1)).isoformat(), end.isoformat())
            print(json.dumps(res, ensure_ascii=False), "— histórico importado por intervalo (pode ser repetido sem duplicar).")
            return 0 if res["status"] != "erro" else 1
        if args.cmd == "historico":
            days = svc.pending_days(n)
            print(f"Importando {len(days)} de {n} dias (os demais já estão gravados).")
        res = svc.sync(days)
        print(json.dumps({k: v for k, v in res.items() if k != "dias"}, ensure_ascii=False),
              f"— {len(res.get('dias', {}))} dia(s) processado(s)")
        return 0 if res["status"] != "erro" else 1

    if args.cmd == "reprocessar":
        from .sync import process_day
        days = db.raw_days()
        for d in days:
            process_day(db, d)
        print(f"{len(days)} dia(s) reprocessado(s).")
        return 0

    if args.cmd == "relatorio":
        from . import notify, reports
        from .sync import today_local
        d = date.fromisoformat(args.data) if args.data else today_local(cfg)
        if args.tipo == "diario":
            rep = reports.daily(cfg, db, d)
        elif args.tipo == "noturno":
            rep = reports.nightly(cfg, db, d)
        elif args.tipo == "semanal":
            rep = reports.weekly(cfg, db, d)
        else:
            if not args.data:
                d = d.replace(day=1) - timedelta(days=1)
            rep = reports.monthly(cfg, db, d.year, d.month)
        print(rep.doc.markdown())
        if args.notificar:
            print("Enviado por:", notify.notify_report(cfg, args.tipo, rep.doc.title, rep.summary))
        return 0

    if args.cmd == "disponibilidade":
        from .sync import availability, today_local
        av = availability(db, 30, today_local(cfg))
        for st in ("disponível", "parcial", "indisponível", "sem dados"):
            items = [v for v in av.values() if v["status"] == st]
            if items:
                print(f"\n{st.upper()}:")
                for v in items:
                    print(f"  - {v['rotulo']}: {v['dias_com_dado']}/{v['dias']} dias")
        return 0

    if args.cmd == "status":
        from .llm import consent_status
        first, last = db.first_last_day()
        print(f"Banco: {cfg.db_path}\nPeríodo: {first} a {last}\nÚltima sincronização OK: {db.last_successful_sync()}")
        print(f"Fonte: {(db.get_setting('data_source') or __import__('healthmon.sources', fromlist=['info']).info(cfg)['nome'])}\nIA: {cfg.get('ia', 'modo')} "
              f"(consentimento nuvem: {'sim' if consent_status(cfg) else 'não'})")
        print(f"Notificações: {cfg.get('notificacoes', 'canais')} nível {cfg.get('notificacoes', 'nivel_conteudo')}")
        for h in db.sync_history(5):
            print(f"  {h['started_at']} {h['status']} {h['detail'][:120] if h['detail'] else ''}")
        return 0

    if args.cmd == "senha-dashboard":
        from .auth import set_password
        p1 = getpass.getpass("Nova senha do dashboard (mín. 10 caracteres): ")
        if p1 != getpass.getpass("Repita: "):
            print("As senhas não conferem.")
            return 1
        set_password(cfg, p1)
        print("Senha definida (armazenada apenas como hash scrypt).")
        return 0

    if args.cmd in ("dashboard", "executar"):
        import uvicorn
        from .web.app import create_app
        import os
        host = getattr(args, "host", None) or os.environ.get("HEALTHMON_HOST") or cfg.get("dashboard", "host", "127.0.0.1")
        port = getattr(args, "porta", None) or int(cfg.get("dashboard", "porta", 8765))
        sync_fn = None
        sched = None
        family = ppl.enabled(root)
        if args.cmd == "executar":
            from apscheduler.schedulers.background import BackgroundScheduler
            from .service import Service
            import threading
            sched = BackgroundScheduler(timezone=cfg.tz)
            if family:
                services = {p.pid: Service(p.cfg, p.db, scheduler=sched, tag=p.pid) for p in fam.all()}
                sync_fn = lambda: services[ppl.current().pid].sync()      # noqa: E731 — a pessoa da sessão
            else:
                services = {"": Service(cfg, db, scheduler=sched)}
                sync_fn = services[""].sync
            for svc in services.values():
                svc.schedule(sched)
                threading.Thread(target=svc.catch_up, daemon=True).start()
            sched.start()
            logging.info("Agendador iniciado: %s tarefas para %s conta(s)", len(sched.get_jobs()), len(services))
        app = create_app(root, people=fam, sync_fn=sync_fn) if family else create_app(cfg, db, sync_fn)
        beat = cfg.home / "servico.ativo"
        if sched:
            beat.touch()
            sched.add_job(beat.touch, "interval", seconds=60, id="heartbeat")     # 'restaurar' recusa com o serviço ativo
        try:
            uvicorn.run(app, host=host, port=port, server_header=False, date_header=False,
                        proxy_headers=True, forwarded_allow_ips="127.0.0.1", log_level="warning")
        finally:
            if sched:
                sched.shutdown(wait=False)
                beat.unlink(missing_ok=True)
        return 0

    if args.cmd == "backup":
        from .backup import create_backup
        p = create_backup(cfg, Path(args.destino) if args.destino else None)
        print(f"Backup criptografado: {p}")
        return 0

    if args.cmd == "restaurar":
        import tempfile
        from . import backup as bkp, offsite
        if bkp.service_active(cfg):
            print("O serviço está em execução. Pare-o antes (docker compose stop healthmon) e repita.")
            return 1
        if args.arquivo:
            path = Path(args.arquivo)
        else:
            itens = offsite.list_backups(cfg)
            if not itens:
                print("Nenhum backup encontrado na cópia externa.")
                return 1
            print("Backups na cópia externa (mais recente primeiro):")
            for i, it in enumerate(itens[:15], 1):
                print(f"  {i:2d}. {it['data_no_nome']}  {it['tamanho'] or '?'} bytes")
            esc = input("Número do backup a restaurar [1]: ").strip() or "1"
            if not esc.isdigit() or not 1 <= int(esc) <= min(15, len(itens)):
                print("Escolha inválida.")
                return 1
            path = offsite.download_backup(cfg, itens[int(esc) - 1]["objeto"], Path(tempfile.mkdtemp(prefix="hm-restaurar-")))
        head = bkp.read_header(path)
        # A chave de recuperação só é lida do teclado: nunca por argumento, variável de ambiente ou arquivo.
        key = getpass.getpass("Chave de recuperação (HMRK-...): ").strip() if head else None
        if head:
            info = bkp.verify_backup(cfg, path, key)
            print(f"Este backup foi criado em {head.get('criado_utc')} (UTC) e contém {info['dias']} dia(s) de indicadores.")
            stamp = bkp.header_matches_name(path, head)
            if stamp is not True:
                print(f"ATENÇÃO: {stamp} Isso pode indicar um arquivo antigo copiado com outro nome.")
            if info["dias"] == 0:
                print("ATENÇÃO: este backup está VAZIO (nenhum dia de indicadores).")
            if input("Restaurar este backup sobre o banco atual? Digite RESTAURAR: ").strip() != "RESTAURAR":
                print("Nada foi alterado.")
                return 1
        print(f"Banco restaurado em {bkp.restore_backup(cfg, path, key)} (cópia anterior preservada).")
        if key and not bkp.public_key_path(cfg).exists():
            # Servidor reconstruído: a chave pública volta a partir da chave de recuperação. No modo família a primeira
            # restauração devolve a chave DA CASA (pasta compartilhada); uma chave diferente depois disso é a própria da pessoa.
            pub = bkp.public_from_private(key)
            house = ppl.enabled(root) and not (root.home / bkp.PUBKEY_FILE).exists()
            bkp.save_public_key(root if house else cfg, pub)
            print("Chave pública de backup regravada a partir da chave de recuperação: os próximos backups usam a mesma chave.")
        elif key and ppl.enabled(root) and not (cfg.home / bkp.PUBKEY_FILE).exists() \
                and bkp.public_from_private(key) != (root.home / bkp.PUBKEY_FILE).read_text(encoding="utf-8").strip():
            bkp.save_public_key(cfg, bkp.public_from_private(key))      # esta conta tinha chave própria
            print("Esta conta usava uma chave de recuperação própria; ela foi regravada só para esta conta.")
        return 0

    if args.cmd == "chaves-recuperacao":
        from . import backup as bkp
        if (cfg.home / bkp.PUBKEY_FILE).exists() and not args.forcar:
            print("Já existe uma chave pública de backup. Use --forcar só se perdeu a chave de recuperação;\n"
                  "backups antigos continuarão exigindo a chave antiga.")
            return 1
        priv, pub = bkp.generate_recovery_keypair()
        print("CHAVE DE RECUPERAÇÃO (aparece só agora; não fica gravada no servidor):\n")
        print(f"    {priv}\n")
        print("Guarde no gerenciador de senhas do iPhone (Senhas/iCloud) ou em papel. Sem ela NENHUM backup novo pode ser\n"
              "aberto, nem por você, nem pelo servidor. Não a envie por conversa, e-mail ou GitHub.")
        input("Depois de guardar, pressione Enter para limpar a tela. ")
        print("\033[2J\033[3J\033[H", end="")
        # Prova de que a chave foi guardada: só depois disso a chave pública passa a valer.
        for tentativa in range(3):
            typed = getpass.getpass("Cole a chave que você guardou, para conferir (não aparece na tela): ").strip()
            try:
                if bkp.public_from_private(typed) == pub:
                    break
            except bkp.BackupError:
                pass
            print("Não confere com a chave gerada.")
        else:
            print("A chave não foi confirmada. Nada foi gravado; rode o comando de novo para gerar outra chave.")
            return 1
        del priv, typed
        bkp.save_public_key(cfg, pub)
        print(f"Chave confirmada e chave pública gravada (impressão digital {bkp.expected_fingerprint(cfg)}).")
        print("Os próximos backups usam o formato HMBK2 e só abrem com a sua chave de recuperação.")
        return 0

    if args.cmd == "trocar-chave-garmin":
        from .config import set_config_value, set_secret
        k = getpass.getpass("Nova chave pessoal da Garmin (não aparece na tela): ").strip()
        if len(k) < 16:
            print("Chave vazia ou curta demais. Nada foi alterado.")
            return 1
        exp = input("Data de expiração da nova chave (AAAA-MM-DD): ").strip()
        try:
            date.fromisoformat(exp)
        except ValueError:
            print("Data inválida. Nada foi alterado.")
            return 1
        set_secret(cfg.home, "GARMIN_PERSONAL_API_KEY", k)
        set_config_value(cfg.home, "garmin", "chave_expira_em", exp)
        del k
        print("Chave trocada. Reinicie o serviço (docker compose restart healthmon) e rode 'healthmon validar-garmin'.")
        return 0

    if args.cmd == "definir-config":
        from .config import set_config_value
        if (args.secao, args.chave) not in (("dashboard", "https"), ("notificacoes", "url_dashboard"), ("garmin", "chave_expira_em"),
                                            ("backup", "offsite_bucket")):
            print("Ajuste não permitido por este comando; edite config.toml.")
            return 1
        set_config_value(cfg.home, args.secao, args.chave, args.valor)
        return 0

    if args.cmd == "definir-segredo":
        from .config import set_secret
        if args.nome not in ("OCI_PAR_URL", "WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "SMTP_PASSWORD"):
            print("Segredo não reconhecido.")
            return 1
        v = getpass.getpass(f"Valor de {args.nome} (não aparece na tela): ").strip()
        if not v:
            print("Valor vazio. Nada foi alterado.")
            return 1
        set_secret(cfg.home, args.nome, v)
        print(f"{args.nome} gravado em secrets.env.")
        return 0

    if args.cmd == "backup-externo":
        from . import offsite
        if args.contar:
            try:
                print(len(offsite.list_backups(cfg)))
            except offsite.OffsiteError as e:
                print(f"Não foi possível listar a cópia externa: {e}", file=sys.stderr)
                return 1
            return 0
        r = offsite.status(cfg) if args.status else offsite.sync_latest(cfg)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if args.status or r.get("status") in ("ok", "em_dia") else 1

    if args.cmd == "verificar-backup":
        from . import backup as bkp
        path = Path(args.arquivo) if args.arquivo else bkp.latest_backup(cfg)
        if path is None:
            print("Nenhum backup encontrado.")
            return 1
        key = getpass.getpass("Chave de recuperação (HMRK-...): ").strip() if args.com_chave else None
        print(json.dumps(bkp.verify_backup(cfg, path, key), ensure_ascii=False, indent=1, default=str))
        return 0

    if args.cmd == "demo":
        from .demo import populate, populate_phase2
        populate(db, args.dias)
        populate_phase2(db, cfg, min(args.dias, 60))
        print(f"{args.dias} dias SIMULADOS gravados em {cfg.db_path}.")
        return 0

    if args.cmd == "ia-nuvem" and ppl.enabled(root) and args.acao == "consentir":
        print("No modo família o consentimento para IA em nuvem não pode ser dado pelo terminal de quem administra:\n"
              "ele é da pessoa titular dos dados. A IA externa permanece desligada.")
        return 1
    if args.cmd == "ia-nuvem":
        from . import llm, reports
        from .sync import today_local
        if args.acao == "previa":
            day = today_local(cfg)
            from .analysis import day_snapshot
            snap = day_snapshot(db, day)
            from . import reports
            print("EXATAMENTE este conteúdo seria enviado à Anthropic (um bloco por tipo de relatório):")
            reports.PREVIEW_ONLY = True
            for kind, build in (("diário", lambda: reports.daily(cfg, db, day)),
                                ("noturno", lambda: reports.nightly(cfg, db, day)),
                                ("semanal", lambda: reports.weekly(cfg, db, day))):
                try:
                    facts = llm.strip_identifiers(build().facts)
                except Exception as e:  # noqa: BLE001
                    facts = {"indisponivel": type(e).__name__}
                print(f"\n--- relatório {kind} ---")
                print(json.dumps(facts, ensure_ascii=False, indent=2, default=str))
            print("\nEscopo:", llm.CONSENT_SCOPE)
            return 0
        if args.acao == "consentir":
            print(llm.CONSENT_SCOPE)
            print("A Anthropic processa os dados conforme a política dela; isso é uma transferência a terceiro.")
            if input('Digite AUTORIZO para conceder o consentimento: ').strip() != "AUTORIZO":
                print("Nada foi alterado.")
                return 1
            llm.grant_consent(cfg)
            print("Consentimento registrado. Defina [ia] modo = \"nuvem\" no config.toml para ativar.")
            return 0
        if args.acao == "revogar":
            llm.revoke_consent(cfg)
            print("Consentimento revogado; nenhum dado será enviado.")
            return 0
        print(json.dumps(llm.consent_status(cfg), ensure_ascii=False) or "sem consentimento")
        return 0

    if args.cmd == "configurar-telegram":
        import re as _re
        import requests
        from .config import set_notifications, set_secret
        from .notify import send
        print("1) No Telegram, fale com @BotFather, envie /newbot e copie o token que ele devolver.\n"
              "2) Abra a conversa com o SEU bot novo e envie qualquer mensagem (ex.: oi).")
        tok = getpass.getpass("Token do bot (não aparece na tela): ").strip()
        if not _re.fullmatch(r"\d{6,12}:[A-Za-z0-9_-]{30,60}", tok):
            print("Token com formato inesperado. Nada foi alterado.")
            return 1
        try:
            ups = requests.get(f"https://api.telegram.org/bot{tok}/getUpdates", timeout=20).json().get("result", [])
            chats = {str(u["message"]["chat"]["id"]) for u in ups if isinstance(u.get("message"), dict)
                     and u["message"].get("chat", {}).get("type") == "private"}
        except Exception:  # noqa: BLE001 — nada do token ou da resposta vai para a tela
            print("Não consegui falar com o Telegram. Confira o token e a rede. Nada foi alterado.")
            return 1
        if len(chats) != 1:
            print("Não encontrei exatamente uma conversa privada com o bot. Envie uma mensagem a ele pelo seu Telegram "
                  "e rode de novo. Nada foi alterado.")
            return 1
        print("\nOs relatórios podem ir de dois jeitos:\n"
              "  resumo  — a mensagem traz os números do dia (recuperação, sono, HRV, treino). Esses dados passam pelos\n"
              "            servidores do Telegram e ficam no histórico da conversa.\n"
              "  aviso   — a mensagem só diz que há relatório novo, com o link do painel. Nenhum número sai do servidor.")
        nivel = "completo" if input("Digite RESUMO para receber os números na mensagem (Enter = só aviso): ").strip() == "RESUMO" else "minimo"
        set_secret(cfg.home, "TELEGRAM_BOT_TOKEN", tok)
        set_secret(cfg.home, "TELEGRAM_CHAT_ID", chats.pop())
        set_notifications(cfg.home, ["push", "telegram"], nivel)
        del tok
        cfg = ppl.person_config(load_config(root.home), cfg.person_id) if getattr(cfg, "person_id", None) else load_config(cfg.home)
        sent = send(cfg, "healthmon: teste", "Telegram ligado. Esta mensagem de teste não contém dados de saúde.", db)
        print(f"Configurado ({'resumo com números' if nivel == 'completo' else 'só aviso'}). Teste enviado por: {', '.join(sent) or 'nenhum canal'}.")
        print("Reinicie o serviço para valer nos envios automáticos: docker compose restart healthmon")
        return 0 if "telegram" in sent else 1

    if args.cmd == "testar-notificacao":
        from .notify import send
        print("Enviado por:", send(cfg, "healthmon: teste", "Notificação de teste (sem dados de saúde).", db) or "nenhum canal")
        return 0

    if args.cmd == "whoop":
        from . import whoop
        st = whoop.status(cfg, db)
        print(f"App do WHOOP configurado no servidor: {'sim' if st['credenciais_do_app'] else 'NÃO (definir-segredo WHOOP_CLIENT_ID e WHOOP_CLIENT_SECRET)'}")
        print(f"Endereço de retorno (Redirect URI) a cadastrar no app do WHOOP: {st['url_de_retorno'] or st.get('pendencia')}")
        print(f"Conectado: {'sim, desde ' + str(st['conectado_em']) if st['conectado'] else 'NÃO — abra o painel → Mais → Configurações → Conectar WHOOP'}")
        print(f"Validado com dados reais: {st.get('validado_em') or 'ainda não (healthmon validar-whoop)'}")
        return 0 if st["conectado"] else 1

    if args.cmd == "validar-whoop":
        from . import whoop_validation
        print("Validando a API do WHOOP. O relatório abaixo NÃO contém valores de saúde nem tokens:\n")
        rep = whoop_validation.run(cfg, db)
        print(json.dumps({k: v for k, v in rep.items() if k != "endpoints"}, ensure_ascii=False, indent=1))
        for ep, i in rep.get("endpoints", {}).items():
            print(f"  {ep}: {i['status']}, {i['dias_com_dados']} dia(s) com dados, campos ausentes: {i.get('campos_ausentes') or 'nenhum'}")
        print(f"\n{'APROVADO' if rep['aprovado'] else 'NÃO APROVADO'}. Relatório salvo em {cfg.home / 'validacao_whoop.json'}.")
        print("Próximo passo: compare os valores com o app WHOOP (painel → Mais → Conferência com o app).")
        return 0 if rep["aprovado"] else 1

    if args.cmd == "desconectar-whoop":
        from . import whoop
        r = whoop.disconnect(cfg)
        print("Tokens apagados do servidor." + (" Acesso revogado no WHOOP." if r["revogado_no_whoop"]
              else " Não foi possível confirmar a revogação: remova o app em WHOOP → Mais → Integrações."))
        return 0

    if args.cmd == "conferir-app":
        from . import sources
        c = sources.comparison(db, cfg, today_local(cfg) - timedelta(days=1))
        print(f"Valores lidos para {c['dia']} — compare com o {c['app']} na mesma data.\n{c['onde_ver_no_app']}\n")
        for i in c["itens"]:
            print(f"  {i['rotulo']:32s} {i['valor'] or 'ausente'}")
        print("\n" + c["nota"])
        return 0

    if args.cmd == "validar-garmin":
        from . import garmin_validation
        print("Validando a Garmin Connect Personal API. O relatório abaixo NÃO contém valores de saúde:\n"
              "só estados, nomes de campos, contagens e 'igual/diferente'.\n")
        rep = garmin_validation.run(cfg, db)
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        print("\nRESULTADO:", "APROVADA" if rep["aprovado"] else "NÃO APROVADA", "-", rep.get("motivo", "ver etapas acima"))
        print(f"Relatório salvo em {cfg.home / 'validacao_garmin.json'}. Próximo passo: compare os valores com o app "
              "(painel → Configurações → Conferência com o app, ou `healthmon conferir-garmin`).")
        return 0 if rep["aprovado"] else 1

    if args.cmd == "conferir-garmin":
        from . import garmin_validation
        from .sync import today_local
        c = garmin_validation.comparison(db, today_local(cfg) - timedelta(days=1))
        print(f"Valores lidos para {c['dia']} — compare com o app Garmin Connect na mesma data.\n"
              "ATENÇÃO: estes são dados de saúde. Não cole esta saída em conversas com assistentes de IA.\n")
        for i in c["itens"]:
            print(f"  {i['rotulo']:32s} {i['valor'] or 'sem dado'}")
        print("\n" + c["onde_ver_no_app"])
        return 0

    if args.cmd == "kb":
        from . import kb
        if args.acao == "verificar":
            print(json.dumps(kb.verify(cfg), ensure_ascii=False, indent=1))
        elif args.acao == "buscar":
            for r in kb.search(args.termo or "", 6, cfg):
                print(f"- [{r['grau']}] {r['referencia']} {r['url'] or ''}")
        else:
            for r in kb.cite(list(kb.entries(cfg)), cfg):
                print(f"- {'✓' if r['verificado'] else '?'} {r['referencia']}")
        return 0

    if args.cmd == "alimentos":
        from . import nutrition
        if args.acao == "baixar-taco":
            print(nutrition.download_taco(db, args.url or nutrition.TACO_URL), "(fonte: TACO, NEPA/UNICAMP)")
        elif args.acao == "importar":
            print(nutrition.import_foods_csv(db, Path(args.arquivo), args.fonte))
        else:
            print(db.q("SELECT source, COUNT(*) n FROM foods GROUP BY source"))
        return 0

    if args.cmd == "exames":
        from . import labs
        print(f"{labs.import_csv(db, Path(args.arquivo))} resultado(s) importado(s).")
        return 0

    if args.cmd == "plano":
        from . import planner
        from .sync import today_local
        for i in planner.daily_plan(db, cfg, today_local(cfg))["itens"]:
            print(f"\n{i['pergunta']}\n  → {i['o_que_fazer']}\n  Por quê: {i['por_que']}\n  Confiança: {i['confianca']}")
        return 0

    if args.cmd == "exportar":
        from .config import write_private_file
        tables = ["daily_metrics", "activities", "reports", "alerts", "body_measurements", "meals", "checkins",
                  "training_plans", "workout_sets", "workout_sessions", "labs", "experiments", "experiment_days",
                  "decisions", "user_supplements", "raw_payloads"]
        dump = {t: db.q(f"SELECT * FROM {t}") for t in tables}
        dump["perfil"], dump["objetivos"] = db.get_json("perfil", {}), db.get_json("objetivos", [])
        write_private_file(Path(args.destino), json.dumps(dump, ensure_ascii=False))
        print(f"Exportado para {args.destino} (permissão 600). O arquivo NÃO é criptografado: guarde com cuidado.")
        return 0

    if args.cmd == "apagar-dados":
        import shutil
        if not args.confirmar or input('Isto apaga TUDO de forma irreversível. Digite APAGAR: ').strip() != "APAGAR":
            print("Nada foi apagado. Use --confirmar e digite APAGAR.")
            return 1
        for name in ("healthmon.db", "dashboard_auth.json", "vapid.json", "kb_verificacao.json", "kb_extra.json",
                     "consentimento_ia_nuvem.json", "healthmon.log", "secrets.env", "config.toml",
                     "recovery_public.key", "recovery_fingerprint", "offsite_state.json", "validacao_garmin.json", "servico.ativo",
                     "whoop_tokens.json", "validacao_whoop.json"):
            (cfg.home / name).unlink(missing_ok=True)
        for f in list(cfg.home.glob("healthmon*.db*")) + [cfg.db_path, Path(str(cfg.db_path) + "-wal"), Path(str(cfg.db_path) + "-shm")]:
            f.unlink(missing_ok=True)
        for d in (cfg.home / "tokens", cfg.home / "relatorios", cfg.home / "exames", cfg.home / "anexos", cfg.home / "backups", cfg.backup_dir):
            shutil.rmtree(d, ignore_errors=True)
        left = [f.name for f in cfg.home.iterdir()] if cfg.home.exists() else []
        print("Restou na pasta de dados:", ", ".join(left) or "nada")
        print("Apague também, se existirem: arquivos de exportação, cópias de backup fora do servidor e /tmp/validacao-garmin.txt.")
        print("Dados apagados. Para encerrar o acesso à pulseira: no WHOOP, remova o app em Mais → Integrações (ou rode\n"
              "'healthmon desconectar-whoop' ANTES de apagar); na Garmin, revogue a chave pessoal no site.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
