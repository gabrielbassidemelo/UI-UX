# Operação: instalação, comandos, agenda e recuperação de falhas

Este documento descreve os comandos de `healthmon --help` na versão de 09/12/2026, a agenda de tarefas definida em
`healthmon/service.py` e os valores padrão de `healthmon/config.example.toml`. A pulseira padrão é o **WHOOP**
(API oficial v2). A Garmin continua disponível como opção. Para implantar na VM gratuita, siga `IMPLANTACAO.md`.
**Nada disso foi executado em VM, bucket, conta WHOOP ou iPhone reais**: os passos abaixo são referência e estão
**pendentes de execução pelo usuário** no seu ambiente.

## Onde rodar
O sistema precisa de uma máquina **ligada continuamente** para coletar os dados e gerar os relatórios nos
horários definidos. O iPhone **não** roda o sistema: ele acessa o painel e recebe notificações.

## Modo de uma conta e modo família
- **Uma conta só:** sem pasta `pessoas/`, todos os comandos valem para o banco da instalação.
- **Modo família:** assim que existe a primeira conta (`pessoa-adicionar`, que a instalação cria), o sistema passa a
  ter uma pasta própria por pessoa, em `data/pessoas/<usuário>/`, com banco, senha, tokens do WHOOP, relatórios e
  backups separados. **Nesse modo, todo comando que age sobre uma pessoa exige `--pessoa <usuário>`**, colocado
  **antes** do subcomando. Sem ele, o comando recusa e lista as contas existentes. Com `--pessoa todas`, o comando
  roda para cada conta, em sequência. **Exceção:** `restaurar`, `exportar`, `apagar-dados`, `senha-dashboard`,
  `ia-nuvem` e `desconectar-whoop` recusam `todas` e exigem uma pessoa.

  ```bash
  healthmon --pessoa ana historico --dias 365     # correto
  healthmon historico --pessoa ana --dias 365     # recusado: --pessoa é uma opção geral, vem antes do comando
  ```

  Os comandos que valem para a casa toda, sem `--pessoa`, são: `dashboard`, `executar`, `definir-segredo`,
  `definir-config`, `kb`, e `chaves-recuperacao` (sem `--pessoa`, usa a chave da casa). As contas são geridas por
  `pessoa-adicionar`, `pessoas`, `pessoa-senha` e `pessoa-remover`.

## Pulseira padrão: WHOOP
### Preparação (uma vez por servidor)
1. Em **developer-dashboard.whoop.com**, crie um app com os escopos `read:recovery`, `read:cycles`, `read:sleep`,
   `read:workout` e `offline`. A **Redirect URI** é o endereço do painel mais `/whoop/callback` (o comando
   `healthmon whoop` mostra o valor exato).
2. No terminal do servidor, grave o Client ID e o Client Secret com digitação oculta. Eles são compartilhados pela casa:
   ```bash
   healthmon definir-segredo WHOOP_CLIENT_ID
   healthmon definir-segredo WHOOP_CLIENT_SECRET
   ```
   Nunca os envie por chat, e-mail ou repositório.
3. Defina o endereço HTTPS do painel: `healthmon definir-config notificacoes url_dashboard "https://…ts.net"`.

### Conexão de cada pessoa
No painel: **Mais → Configurações → Fonte de dados e sistema → Conectar WHOOP**. O site do WHOOP pede a autorização
e devolve a pessoa ao painel, que confirma a conexão. A conexão é de **uma conta WHOOP por pessoa**. O `state` do
pedido vale 10 minutos e é de uso único. O pedido fica preso ao navegador que o iniciou (cookie `hm_whoop`, de uso
único, 10 minutos): a volta do WHOOP só conclui a conexão nesse mesmo navegador. O endereço de consentimento não deve
ser enviado a outra pessoa.

### O que o sistema faz com a conexão
- **Tokens:** ficam em `whoop_tokens.json` (permissão 600) na pasta da pessoa (`data/pessoas/<usuário>/`, ou
  `$HEALTHMON_HOME` no modo de uma conta). Não ficam no banco, portanto não entram nos backups. Cada renovação
  substitui o par anterior, e a gravação é atômica e protegida por trava.
- **Dados que a API entrega:** ciclo fisiológico (Strain, energia, FC média e máxima, passos), recuperação (pontuação,
  HRV, FC de repouso, SpO2, temperatura da pele), sono (fases, desempenho, eficiência, consistência, frequência
  respiratória) e treinos.
- **Dados que a API não entrega:** estresse, frequência cardíaca contínua, idade fisiológica (Healthspan), VO2 máx.,
  pressão arterial, ECG e Body Battery (indicador da Garmin). Esses indicadores nunca contam como "ausentes hoje".
- **Limites:** o WHOOP publica 100 requisições por minuto e 10.000 por dia. O sistema tem teto próprio em
  `[whoop] max_requisicoes_dia` (padrão 2000). Ao receber 429, a coleta para pelo tempo informado pelo WHOOP
  (no mínimo 60 segundos).
- **Regras de leitura:** campo ausente, nulo ou não pontuado vira ausência, nunca zero. Durações vêm em milissegundos
  e viram segundos; energia vem em kJ e vira kcal. Cochilos não entram na duração da noite. A recuperação de quem
  ainda está em calibração não é usada. Valores fora de faixa plausível viram ausência.
- **Dia de cada registro:** o ciclo fisiológico começa quando a pessoa adormece. O dia do ciclo é o dia do despertar
  (início local mais 8 horas). Sono sem ciclo conhecido cai no dia do despertar. Treino cai no dia civil local em que
  começou.

### Comandos do WHOOP
| Comando | Para quê |
|---|---|
| `healthmon whoop` | Estado da conexão, endereço de retorno, data da conexão e data da última validação. Não mostra segredos |
| `healthmon validar-whoop` | Valida token, renovação, estrutura, unidades, fuso e histórico. Grava `validacao_whoop.json` na pasta da conta, **sem valores de saúde e sem tokens** |
| `healthmon conferir-app` | Mostra os valores de ontem para você comparar com o app WHOOP |
| `healthmon desconectar-whoop` | Revoga o acesso no WHOOP e apaga os tokens do servidor. Se não confirmar a revogação, remova o app em WHOOP → Mais → Integrações |

Em modo família, todos esses comandos levam `--pessoa <usuário>`. `desconectar-whoop` não aceita `--pessoa todas`.

**Aprovação da validação.** `validar-whoop` só aprova quando encontra um dia de referência com ciclo encerrado e
recuperação, a recuperação está ligada ao ciclo, as unidades são plausíveis e as fases do sono somam o tempo na
cama (diferença de até 2 minutos). A aprovação grava a data da validação, mas **não substitui** a conferência com o
app WHOOP.

## Chave da Garmin (somente se `[fonte] dispositivo = "garmin"`)
A integração Garmin usa a **Garmin Connect Personal API**, com uma chave pessoal de leitura. Não há login com
e-mail e senha nesse caminho.

```bash
healthmon --pessoa <usuário> trocar-chave-garmin     # pede a chave (digitação oculta) e a data de expiração
healthmon --pessoa <usuário> validar-garmin          # autenticação, renovação, estrutura, unidades, fuso e histórico (sem valores)
healthmon --pessoa <usuário> conferir-garmin         # valores de ontem, para comparar com o app Garmin Connect
```

O comando `healthmon login` só funciona com `[garmin] fonte = "nao_oficial"`, que está desativada por padrão.
Com a fonte oficial, ele recusa a execução e indica a chave. Um alerta avisa 14 e 3 dias antes do vencimento da
chave, e de novo quando ela expira.

## Instalação nativa (macOS / Linux / Raspberry Pi)
`healthmon init` cria `$HEALTHMON_HOME` (padrão `~/.healthmon`) com `config.toml`, copiado de
`healthmon/config.example.toml`, e `secrets.env` com permissão 600. Segredos ficam só no `secrets.env`.
```bash
git clone <este repositório> healthmon && cd healthmon
./deploy/instalar.sh                              # cria .venv, instala e roda "healthmon init"
.venv/bin/healthmon definir-segredo WHOOP_CLIENT_ID
.venv/bin/healthmon definir-segredo WHOOP_CLIENT_SECRET
.venv/bin/healthmon definir-config notificacoes url_dashboard "https://…ts.net"
.venv/bin/healthmon senha-dashboard               # mínimo de 10 caracteres
.venv/bin/healthmon whoop                         # mostra o endereço de retorno a cadastrar no app do WHOOP
.venv/bin/healthmon validar-whoop                 # depois de conectar a pulseira pelo painel
.venv/bin/healthmon historico --dias 90           # importa o histórico (leva alguns minutos)
.venv/bin/healthmon chaves-recuperacao            # gera a chave de recuperação do backup (ver abaixo)
```
O `deploy/instalar.sh` ainda imprime, ao final, um lembrete da Garmin (`trocar-chave-garmin`); com o WHOOP como
padrão, ignore esse item.

Depois instale o serviço permanente:
- **Linux / Raspberry Pi:** edite `deploy/healthmon.service` (usuário e caminhos), copie para
  `/etc/systemd/system/` e rode `sudo systemctl enable --now healthmon`.
- **macOS:** edite `deploy/com.healthmon.plist`, copie para `~/Library/LaunchAgents/` e rode `launchctl load`.
- **Windows:** use `deploy\instalar-windows.ps1`.

O serviço permanente é `healthmon executar` (agendador e painel). `healthmon dashboard` sobe só o painel.
Estes passos nativos não foram testados neste ambiente.

## Instalação com Docker
Na VM, o roteiro guiado é `./deploy/oracle/configurar.sh` (ver `IMPLANTACAO.md`). Os comandos abaixo são a referência
do que ele faz, sem a parte guiada. Comandos que pedem segredo ou mostram a chave de recuperação usam um contêiner
avulso, interativo e sem registro de saída (`--log-driver none`), como o script faz:
```bash
mkdir data && sudo chown 10001 data     # no Linux; no Docker Desktop (Mac/Win) não é necessário
SEC="docker run --rm -it --log-driver none -v $PWD/data:/data healthmon:local healthmon"
docker compose build
docker compose run --rm healthmon healthmon init
$SEC definir-segredo WHOOP_CLIENT_ID
$SEC definir-segredo WHOOP_CLIENT_SECRET
$SEC pessoa-adicionar ana "Ana"          # primeira conta (administração); a senha é digitada por ela
$SEC chaves-recuperacao                 # chave da casa, sem --pessoa; aparece uma vez
docker compose up -d
docker compose run --rm healthmon healthmon --pessoa ana historico --dias 90
```
Depois que a primeira conta existe, os comandos que agem sobre uma pessoa exigem `--pessoa`. O `chaves-recuperacao`
sem `--pessoa` gera a chave da casa; com `--pessoa`, gera a chave própria da conta (ver `RECUPERACAO_DESASTRES.md`).

## Acesso pelo iPhone (seguro, gratuito): Tailscale
1. Instale o Tailscale no computador e no iPhone e entre na mesma conta.
2. No computador: `tailscale serve --bg 8765`. Isso publica o painel em
   `https://<nome-do-computador>.<sua-tailnet>.ts.net`, com HTTPS válido e acessível só pelos seus dispositivos.
3. No `config.toml`: `[dashboard] https = true` e `[notificacoes] url_dashboard = "https://…ts.net"`.
   Também é possível usar `healthmon definir-config dashboard https true` e
   `healthmon definir-config notificacoes url_dashboard "https://…ts.net"`.
4. No Safari do iPhone, abra o endereço e toque em **Compartilhar → Adicionar à Tela de Início**.

Não use `tailscale funnel` nem redirecionamento de portas no roteador: isso exporia o painel à internet.

## Notificações (Telegram ou e-mail)
Telegram:
1. Fale com o **@BotFather** no Telegram, use `/newbot` e copie o token.
2. Envie qualquer mensagem ao seu bot e descubra o chat id pelo campo `chat.id` em
   `https://api.telegram.org/bot<TOKEN>/getUpdates`.
3. Grave os dois valores com digitação oculta:
   `healthmon definir-segredo TELEGRAM_BOT_TOKEN` e `healthmon definir-segredo TELEGRAM_CHAT_ID`.
4. Em `config.toml`: `[notificacoes] canais = ["telegram"]`.
5. Teste: `healthmon testar-notificacao`. **Este teste não foi executado neste documento.**

E-mail: `canais = ["email"]`, com os dados SMTP em `config.toml` e `healthmon definir-segredo SMTP_PASSWORD`.

O nível padrão é `nivel_conteudo = "minimo"`: a mensagem só avisa que há relatório ou alerta, sem dados de saúde.

**Modo família:** cada conta envia os próprios avisos **só por push no iPhone da pessoa**, com conteúdo mínimo. O
código força `canais = ["push"]` e `nivel_conteudo = "minimo"` em cada conta, e remove da conta os dados de
Telegram e e-mail; os segredos de quem administra (Telegram, SMTP) não são herdados.
`"completo"` inclui o resumo, e nesse caso os dados passam pelos servidores do canal escolhido.

## Agenda automática (fuso `America/Sao_Paulo`, valores padrão)
Em modo família, **cada conta** tem as próprias tarefas, identificadas pelo usuário (por exemplo `sync:ana`,
`backup:ana`, `daily:ana`). A tabela abaixo vale para cada conta.

| Tarefa | Quando | Observação |
|---|---|---|
| Sincronização | A cada 2 h, às 05:40, 07:40 … 23:40 | `[coleta] intervalo_min` (padrão 120). Com o WHOOP, a sincronização lê cada coleção (ciclo, recuperação, sono e treino) pelo intervalo de datas, com paginação quando há muitos registros |
| Relatório diário | 08:00 | Se o sono da noite ainda não chegou, tenta de novo a cada 30 min, até 4 vezes; depois gera o relatório mesmo assim |
| Relatório noturno | 22:00 | |
| Relatório semanal | Domingo, 19:00 | |
| Relatório mensal | Dia 1, 09:00 | Referente ao mês anterior |
| Backup diário | 03:30 | Cria, verifica e envia (se houver cópia externa). Mantém 14 diários e 8 semanais |
| Reenvio do backup externo | 09:20, 15:20 e 21:20 | Só quando o último envio está pendente, com erro ou atrasado |
| Retenção | Segunda, 04:10 | Apaga respostas brutas com mais de 400 dias e histórico de execuções com mais de 90 dias |
| Envio de alertas pendentes | A cada 30 min | Fora do horário silencioso (22:30–07:00). Limite de 2 alertas comuns por dia. Um mesmo tipo de alerta não se repete antes de 72 h |

Ao reiniciar, o serviço gera os relatórios diário e noturno cujo horário já passou e não foram gerados. Tarefas
que ficaram "executando" por queda do processo são marcadas como "interrompida".

Os alertas operacionais (falha de sincronização, pulseira que precisa ser reconectada e falhas de backup) não entram
no limite diário de notificações.

## Alertas
| Alerta (título) | Quando é gerado | O que fazer |
|---|---|---|
| "Reconecte o WHOOP" | O WHOOP recusou o acesso ou a renovação | A pessoa toca em **Reconectar WHOOP** no painel e autoriza de novo |
| "Backup diário falhou" | O backup local de hoje não foi criado ou não passou na verificação | `--pessoa <usuário> backup`, depois `--pessoa <usuário> verificar-backup`. Veja o histórico de execuções |
| "Backup externo não configurado" | Não existe o segredo `OCI_PAR_URL` | Configure a cópia externa (`RECUPERACAO_DESASTRES.md`) ou aceite o risco de manter só a cópia local |
| "Backup externo com falha ou atrasado" | Duas falhas seguidas, ou o último envio bem-sucedido tem mais de 36 h | `healthmon backup-externo --status`; depois `healthmon backup-externo` para reenviar. Em modo família, use `--pessoa <usuário>` |
| "Acesso à Garmin recusado" / chave da Garmin perto do vencimento | Só na fonte Garmin | Ver a seção "Chave da Garmin" |

## Comandos
Lista conferida com `healthmon --help`. Todos os subcomandos abaixo existem nessa versão. Em modo família, os
comandos que agem sobre uma pessoa levam `--pessoa <usuário>` antes do subcomando.

**Contas da família**
| Comando | Para quê |
|---|---|
| `healthmon pessoa-adicionar ID NOME` | Cria a conta (2 a 24 caracteres; a própria pessoa digita a senha, de 10 caracteres ou mais) |
| `healthmon pessoas` | Lista as contas e se a pulseira de cada uma está conectada |
| `healthmon pessoa-senha ID` | Redefine a senha de uma conta (quem administra só define a inicial ou redefine; a própria pessoa troca em **Mais → Configurações → Senha**). As sessões abertas dessa pessoa são encerradas |
| `healthmon pessoa-remover ID` | Pede que você digite `APAGAR <ID>`. Desconecta o WHOOP e apaga a pasta da conta. Não alcança o bucket nem o iPhone da pessoa |

**Dados e coleta**
| Comando | Para quê |
|---|---|
| `healthmon status` | Período no banco, última sincronização, modo de IA e canais de notificação |
| `healthmon sync [--dias N]` | Sincroniza agora |
| `healthmon historico [--dias N]` | Importa histórico (padrão 90 dias). Pode ser repetido |
| `healthmon reprocessar` | Recalcula as métricas a partir das respostas brutas guardadas |
| `healthmon disponibilidade` | Indicadores que a pulseira está fornecendo |
| `healthmon whoop` | Estado da conexão com o WHOOP (sem segredos) |
| `healthmon validar-whoop` | Valida a API do WHOOP, sem imprimir valores de saúde |
| `healthmon conferir-app` | Mostra os valores de ontem para comparar com o app WHOOP |
| `healthmon desconectar-whoop` | Revoga o acesso no WHOOP e apaga os tokens do servidor |
| `healthmon validar-garmin`, `conferir-garmin`, `trocar-chave-garmin` | Só para a fonte Garmin |
| `healthmon login` | Só para `fonte = "nao_oficial"` |

**Relatórios, painel e notificações**
| Comando | Para quê |
|---|---|
| `healthmon relatorio {diario,noturno,semanal,mensal} [--data AAAA-MM-DD] [--notificar]` | Gera um relatório agora |
| `healthmon dashboard [--host H] [--porta P]` | Sobe só o painel (vale para a casa toda) |
| `healthmon executar` | Serviço completo: agendador e painel (uso em produção; vale para a casa toda) |
| `healthmon senha-dashboard` | Define a senha do painel na instalação de uma conta. Não aceita `--pessoa todas`. Em modo família, use `pessoa-senha` |
| `healthmon testar-notificacao` | Envia mensagem de teste pelos canais configurados |
| `healthmon plano` | Mostra o plano do dia |

**Backup e recuperação**
| Comando | Para quê |
|---|---|
| `healthmon backup [--destino DIR]` | Cria um backup criptografado (`.hmbk`) |
| `healthmon verificar-backup [ARQUIVO] [--com-chave]` | Confere a integridade do backup (o mais recente, se omitido). Com `--com-chave`, pede a chave de recuperação e decifra para conferir o banco |
| `healthmon chaves-recuperacao [--forcar]` | Gera o par de chaves do backup da casa. A chave (`HMRK-…`) aparece uma única vez. Com `--pessoa`, gera a chave própria da conta, gravada na pasta da conta (`--forcar` só para substituir uma chave própria já existente) |
| `healthmon backup-externo [--status] [--contar]` | Envia o último backup para a cópia externa, ou mostra o estado (`--status`), ou conta os backups externos (`--contar`) |
| `healthmon restaurar [ARQUIVO]` | Restaura um `.hmbk` **na conta de origem** (recusa backup de outra conta). Sem arquivo, lista os backups da cópia externa dessa conta e baixa o escolhido. O serviço precisa estar parado. Não aceita `--pessoa todas` |
| `healthmon exportar DESTINO` | Exporta os dados da conta em JSON (portabilidade). **O arquivo não é cifrado** e **não inclui os arquivos originais de exames** (pasta `exames/`). Não aceita `--pessoa todas` |
| `healthmon apagar-dados --confirmar` | Apaga banco, tokens, relatórios, exames e backups locais da conta (digite `APAGAR`). Não revoga o WHOOP: rode `desconectar-whoop` antes. Não aceita `--pessoa todas` |

**Configuração e segredos**
| Comando | Para quê |
|---|---|
| `healthmon init` | Cria `$HEALTHMON_HOME` com `config.toml` e `secrets.env` |
| `healthmon definir-segredo NOME` | Grava um segredo com digitação oculta. Nomes aceitos: `OCI_PAR_URL`, `WHOOP_CLIENT_ID`, `WHOOP_CLIENT_SECRET`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `SMTP_PASSWORD` |
| `healthmon definir-config SECAO CHAVE VALOR` | Ajusta só `dashboard https`, `notificacoes url_dashboard` e `garmin chave_expira_em`. Outros valores: edite `config.toml` |
| `healthmon ia-nuvem {previa,consentir,revogar,status}` | Consentimento para IA em nuvem. `previa` mostra o que sairia. No modo família, `consentir` é recusado pelo terminal (a IA externa segue desligada). Não aceita `--pessoa todas` |

**Base de conhecimento, alimentos, exames e demonstração**
| Comando | Para quê |
|---|---|
| `healthmon kb {verificar,buscar TERMO,listar}` | `verificar` consulta o Crossref pelo DOI (só o DOI é enviado) e grava `kb_verificacao.json`. `buscar` faz busca local. `listar` mostra as referências |
| `healthmon alimentos {baixar-taco,importar ARQUIVO [--fonte NOME] [--url URL],contar}` | Base de alimentos |
| `healthmon exames ARQUIVO` | Importa exames de um CSV (`data,analito,valor,unidade,ref_min,ref_max,laboratorio`) |
| `healthmon demo [--dias N]` | Popula um banco com dados **simulados**. Use um `HEALTHMON_HOME` separado |

## Recuperação de falhas
| Sintoma | Causa provável | O que fazer |
|---|---|---|
| Alerta "Reconecte o WHOOP" ou botão **Reconectar WHOOP** | O WHOOP recusou a renovação ou o acesso | A pessoa reconecta no painel |
| "Dados do WHOOP não estão chegando" | Sem internet, WHOOP fora do ar ou mudança na API | `healthmon status` e o histórico de execuções; `validar-whoop` mostra os campos ausentes |
| Erro 429 | Limite do WHOOP | Aguarde. Se repetir, confira `[whoop] max_requisicoes_dia` e `[coleta] intervalo_min` |
| Relatório diário com "sono não sincronizado" | O sono da noite ainda não chegou pela API | Abra o app WHOOP com a pulseira por perto e aguarde a próxima sincronização |
| Indicador sempre "indisponível" | Não fornecido pela pulseira ou recurso desligado | Veja `disponibilidade` e a lista de indicadores que o WHOOP não entrega |
| `validar-whoop` reprovado | Checagem falhou (token, estrutura, unidades, fuso, ligação entre ciclo e recuperação) | Ler o relatório `validacao_whoop.json`; não há correção automática |
| Esqueci a senha do painel | — | Em modo família: `healthmon pessoa-senha <usuário>`. Em modo de uma conta: `healthmon senha-dashboard` |
| Alerta de backup (ver tabela acima) | Falha local ou externa | Siga a tabela de alertas |
| Banco corrompido ou troca de computador | — | Pare o serviço (`docker compose stop healthmon`, ou o equivalente nativo). Instale o sistema, copie o `.hmbk` da conta e rode `healthmon --pessoa <usuário> restaurar ARQUIVO.hmbk`. O comando pede a chave de recuperação (`HMRK-…`) |
| Perdi a chave de recuperação | — | Os backups já criados **não podem ser abertos por ninguém**, nem pelo servidor. Gere um novo par com `healthmon chaves-recuperacao --forcar`. Os backups antigos continuam exigindo a chave antiga |

A chave de recuperação deve ficar no gerenciador de senhas ou em papel. Ela não é gravada no servidor e não
deve ser enviada por conversa, e-mail ou repositório. Para cópia fora de casa, o próprio arquivo `.hmbk` já
vem cifrado: copie-o para um pendrive ou para a nuvem que preferir, além do bucket externo.

O ensaio de restauração em VM nova não foi executado. O procedimento está em `RECUPERACAO_DESASTRES.md`. O ensaio
rápido (`deploy/oracle/ensaio-recuperacao.sh`) não encontra os backups das contas da família pelo código lido, e
também não foi executado.

## Atualização
```bash
git pull && .venv/bin/pip install -e .
sudo systemctl restart healthmon      # ou: docker compose build && docker compose up -d
```
