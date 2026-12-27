# Implantação pelo iPhone, validação real e recuperação de falhas

**Estado em 09/12/2026:** a pulseira padrão é o **WHOOP** (API oficial v2, autorização pelo painel), e o servidor
pode abrigar **contas da família** (uma pasta e um banco por pessoa). Os scripts e os testes automatizados foram
executados no ambiente de desenvolvimento apenas com **dados sintéticos**. **Nada foi executado em uma VM da
Oracle, em um bucket real, contra a API real do WHOOP ou em um iPhone real.** Cada etapa que depende de você
está marcada com 🔶. O sistema só pode ser considerado operacional depois da lista da seção 8.

**Sem CNPJ?** O cadastro da Oracle no Brasil passou a oferecer só conta "Corporate". Use o roteiro do Google Cloud:
`IMPLANTACAO_GOOGLE.md`.

Tudo é feito pelo Safari do iPhone. Leia antes `INFRAESTRUTURA.md` (riscos da Oracle) e a seção
"Antes de usar dados reais" de `SEGURANCA_LGPD.md`.

Regra geral: **segredos nunca passam pelo chat.** O Client ID e o Client Secret do WHOOP, a URL do bucket e as
senhas são digitados somente no terminal do servidor, com a tela oculta. A chave de recuperação aparece no
terminal e vai direto para o app Senhas do iPhone.

Convenção deste roteiro: `<usuário>` é o identificador da pessoa (2 a 24 letras minúsculas, números, `-` ou `_`,
começando por letra), por exemplo `ana`. Em modo família, todo comando que age sobre uma pessoa leva
`--pessoa <usuário>` **antes** do subcomando. Com `--pessoa todas`, o comando roda para cada conta, em sequência,
**exceto** `restaurar`, `exportar`, `apagar-dados`, `senha-dashboard`, `ia-nuvem` e `desconectar-whoop`: esses recusam
`todas` e exigem uma pessoa.

## 1. 🔶 Contas (cerca de 30 minutos)
1. **Oracle Cloud** (cloud.oracle.com → *Start for free*). Região de origem: **Brazil East (São Paulo)** ou
   Brazil Southeast (Vinhedo). A região de origem não pode ser trocada depois, e os recursos gratuitos só
   existem nela. O cadastro pede cartão para verificação de identidade. **Não converta a conta para
   Pay As You Go** e não crie nada além do descrito aqui.
2. **Tailscale** (tailscale.com, plano Personal gratuito). Instale o app Tailscale no iPhone e entre.
   No painel da Tailscale (login.tailscale.com → *DNS*), ligue **MagicDNS** e **HTTPS Certificates**: sem isso a
   etapa 10 da configuração não consegue publicar o painel com HTTPS.
   O plano Personal aceita até **6 usuários**, segundo a página de preços consultada em 09/12/2026. Confira na
   página oficial antes de convidar alguém da família.
3. 🔶 **WHOOP**: entre com a sua conta de pulseira e, em **developer-dashboard.whoop.com**, com a mesma conta,
   confirme que consegue acessar o painel de desenvolvedor. O app é criado na etapa 9 da configuração (seção 6).
   Um único app serve a casa inteira; cada pessoa autoriza a própria conta WHOOP.
4. **Quem administra é o dono** do app de desenvolvedor do WHOOP (Client ID e Client Secret ficam com ele) e da rede
   Tailscale. Isso dá a quem administra acesso administrativo a essas contas, além do acesso à VM.

## 2. 🔶 Criar a máquina virtual
No console da Oracle: *Compute → Instances → Create instance*.
- *Image*: **Ubuntu 24.04**.
- *Shape*: **VM.Standard.E2.1.Micro** (AMD, rótulo *Always Free-eligible*). Alternativa: VM.Standard.A1.Flex
  (Arm) com 1 OCPU e 6 GB, também dentro do limite gratuito. Use a que o console oferecer com o rótulo.
- Se aparecer *Out of host capacity*: é falta temporária de máquinas gratuitas na região. Tente o outro
  formato (AMD ↔ Arm), outro *availability domain* ou repita mais tarde. Não aceite a sugestão de upgrade.
- *Advanced options → Management → Initialization script*: cole todo o conteúdo de
  `deploy/oracle/cloud-init.yaml` (abra o arquivo no GitHub pelo Safari, toque em *Raw*, copie tudo).
- Salve a chave SSH oferecida no app Arquivos (acesso de emergência).

Aguarde uns 8 minutos: o script instala Docker, Tailscale e atualizações automáticas de segurança.

## 3. 🔶 Rede privada
1. No console da Oracle, abra o **Cloud Shell** (ícone `>_`) e conecte na VM:
   ```bash
   ssh -i <chave-salva> ubuntu@<IP público da instância>
   ```
2. Na VM:
   ```bash
   cloud-init status --wait
   sudo tailscale up --ssh
   ```
   Abra o link exibido e autorize a máquina na sua conta Tailscale.
3. A partir daqui use o terminal do painel da Tailscale: login.tailscale.com → *Machines* → a VM → *SSH*.
   Funciona no Safari do iPhone, com o app Tailscale ligado.

## 4. 🔶 Obter o código
No terminal da VM, com o usuário padrão `ubuntu` (ele tem `sudo` e participa do grupo `docker`, o que equivale a
ser administrador da máquina):
```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519 && cat ~/.ssh/id_ed25519.pub
```
Copie a linha exibida e adicione em GitHub → repositório → *Settings → Deploy keys → Add deploy key*
(somente leitura, **sem** marcar *Allow write access*). Depois:
```bash
git clone git@github.com:gabrielbassidemelo/UI-UX.git healthmon
cd healthmon
git checkout claude/garmin-cirqa-health-monitoring-2mpc9g
```
O nome do branch vem da fase em que o projeto usava Garmin; é o branch atual do sistema.

## 5. 🔶 Bucket para a cópia externa dos backups
Siga `RECUPERACAO_DESASTRES.md`, passos 2 e 3: criar o bucket privado (com versionamento e regra de ciclo de
vida; o versionamento é obrigatório) e a URL pré-autenticada (PAR) com permissão de escrita e listagem. Deixe a URL copiada; ela será colada
no terminal na etapa 5 da configuração.

Um bucket só serve a casa inteira. Cada conta grava com um prefixo próprio (`<usuário>/`), e a PAR cobre o bucket.

## 6. 🔶 Configuração guiada
```bash
./deploy/oracle/configurar.sh
```
O script faz, nesta ordem (modo normal, primeira instalação), e pode ser repetido sem perder o que já foi feito:

| Etapa | O que o script faz | O que você faz |
|---|---|---|
| 1 | Constrói a imagem do contêiner (alguns minutos na primeira vez) | Nada |
| 2 | Cria a estrutura de dados (`init`) | Nada |
| 3 | Cria a sua conta: a primeira pessoa e administradora do servidor. Se já existir uma conta, mostra o usuário e segue | Digita o usuário e o nome a exibir; digita a senha do painel (10 caracteres ou mais), duas vezes, com a tela oculta |
| 4 | Informa que a chave de recuperação vale para todas as contas da casa. Se ainda não existe, avisa que será gerada na etapa 5. **Quem administra fica com essa chave e, por isso, abre os backups de todas as contas, inclusive os objetos no bucket** | Nada |
| 5 | Pede a URL do bucket (oculta) e confere a listagem. Se o bucket já tiver backups e a máquina for nova, para e indica `--recuperar`. Na primeira vez, gera a chave de recuperação, faz um backup do banco vazio, envia, confere e abre esse backup com a sua chave | Cola a URL; **guarda a chave `HMRK-…` no app Senhas**; cola a chave de volta para confirmar; cola a chave mais uma vez para abrir o backup de teste |
| 6 | Verificações de segurança: permissões, painel só em `127.0.0.1`, contêiner sem root e somente leitura, chave pública presente, IA externa desligada, pulseira = WHOOP, Tailscale ligado, Funnel desligado. Para na primeira falha | Nada |
| 7 | Mostra para onde os dados vão e pede autorização para receber dados reais | Digita `AUTORIZO`. Qualquer outra resposta encerra sem configurar o WHOOP |
| 8 | Grava o endereço HTTPS do painel, sobe o serviço e publica o painel só na sua rede Tailscale (`tailscale serve`) | Nada |
| 9 | Mostra o passo a passo do app WHOOP e pede o Client ID e o Client Secret (ocultos). Se já existirem, pula. Tenta baixar a tabela de alimentos | Cria o app (abaixo) e cola o Client ID e o Client Secret |
| 10 | Mostra o endereço do painel e os comandos de validação | Conecta a pulseira pelo painel (seção 7) |

Os segredos são digitados dentro de um contêiner sem registro de saída: não passam por linha de comando,
histórico do terminal nem logs.

**Criação do app WHOOP (etapa 9).** No iPhone, abra https://developer-dashboard.whoop.com, entre com a sua conta
WHOOP e crie um App:
- **Scopes**: `read:recovery`, `read:cycles`, `read:sleep`, `read:workout` e `offline`.
- **Redirect URI**: copie exatamente o endereço que o script mostra. Ele tem o formato
  `https://<nome-da-máquina>.<sua-tailnet>.ts.net/whoop/callback`.

Sem o app criado e sem as duas credenciais gravadas, o WHOOP não conecta, e o script não pede mais nada.

**Modo de recuperação (`--recuperar`), para uma VM nova.** Não rode o modo normal quando o bucket já tem backups:
ele geraria outra chave e enviaria um banco vazio. O script detecta esse caso e para. Use:
```bash
./deploy/oracle/configurar.sh --recuperar
```
Nele, as etapas são: 1 a 3 iguais (a etapa 3 cria a conta do administrador, se ela ainda não existir); 4 pede a
URL do bucket; 5 restaura **conta por conta**: primeiro a do administrador, depois pergunta se há outra pessoa da
família, cria a conta com o **mesmo usuário** que existia antes e restaura o backup dela. Se o usuário não
tiver backups no bucket, a restauração não encontra nada e o roteiro para. Ao final da etapa 5 o script
confere, com `--pessoa todas`, que o próximo backup e o envio externo funcionam. As etapas 6 a 10 são as mesmas
do modo normal. Os backups não guardam os tokens do WHOOP nem o Client ID e o Client Secret: depois da
recuperação, cada pessoa conecta a pulseira de novo (seção 7) e o app do WHOOP precisa ser informado na etapa 9.
Um backup traz, autenticado no cabeçalho, a conta de origem, e só é restaurado nessa mesma conta (o comando recusa
outra). Os backups guardam só o banco: os arquivos originais de exames (pasta `exames/`) não entram no backup.

O script grava em `data/administrador` o usuário criado na etapa 3 e usa esse registro quando é executado de novo.

## 7. 🔶 Depois da configuração (administrador)
Com a conta criada na etapa 3, a pasta `data/pessoas/` existe e o sistema passa a operar **em modo família**: todo
comando por pessoa precisa de `--pessoa <usuário>`. Sem ele, o comando recusa e lista as contas existentes.

1. **Painel no iPhone:** com o Tailscale ligado, abra o endereço mostrado, entre com o usuário e a senha, toque em
   Compartilhar → *Adicionar à Tela de Início*. Abra pelo ícone e, em Configurações, ative as notificações.
2. **Conectar a pulseira:** no painel, toque em **Mais → Configurações**, role até **Fonte de dados e sistema** e
   toque em **Conectar WHOOP**. A página de consentimento do WHOOP abre. Autorize e volte ao painel. A tela
   confirma a conexão, e a próxima sincronização traz os dados. **A conclusão tem de acontecer no mesmo navegador
   ou aparelho que iniciou o pedido:** o pedido fica preso a esse navegador por um cookie de uso único, válido por
   10 minutos. Por isso o endereço de consentimento não pode ser enviado a outra pessoa para ela autorizar.
3. **Validação da API (sem valores):**
   ```bash
   docker compose run --rm healthmon healthmon --pessoa <usuário> validar-whoop
   ```
   O relatório vai para `data/pessoas/<usuário>/validacao_whoop.json`. Ele mostra nomes de campos, tipos, contagens e
   resultados de checagens, **sem valores de saúde e sem tokens**. Ele é aprovado quando o sistema acha um dia de
   referência com ciclo encerrado e recuperação, a recuperação está ligada ao ciclo, as unidades são plausíveis e
   as fases do sono somam o tempo na cama. A aprovação **não substitui** a conferência com o app (item 6).
4. **Teste de notificação:** em Mais → Configurações → Notificações no iPhone → *Enviar teste*. Bloqueie a tela e
   confirme que chega. (No terminal: `docker compose run --rm healthmon healthmon testar-notificacao`.)
   O canal padrão é o push do próprio painel. Relatórios e alertas automáticos (inclusive falha de backup e
   pulseira desconectada) só chegam depois que você tocar em *Ativar neste aparelho*.
5. **Perfil e triagem de saúde:** responda todas as perguntas no painel, em cada conta. Sem elas o sistema só
   descreve os dados.
6. **Histórico:**
   ```bash
   docker compose run --rm healthmon healthmon --pessoa <usuário> historico --dias 365
   ```
   Pode ser repetido.
7. **Indicadores que a pulseira fornece:**
   `docker compose run --rm healthmon healthmon --pessoa <usuário> disponibilidade`.
8. **Conferência com o app WHOOP (obrigatória antes de confiar nos números):** em Mais → *Conferência com o app*,
   compare, para o dia anterior, os valores que o sistema leu com o app WHOOP na mesma data (Visão geral). Marque
   **Confere** ou **Diverge** em cada item. Os itens são: recuperação, HRV da noite, FC de repouso, duração do sono,
   desempenho do sono, eficiência do sono, frequência respiratória no sono, Strain, passos e calorias. No terminal:
   `docker compose run --rm healthmon healthmon --pessoa <usuário> conferir-app`.
   Passos, calorias e Strain valem para o **ciclo** (de um sono ao seguinte), não para o dia de meia-noite a
   meia-noite: pequenas diferenças são esperadas. Estresse, Body Battery e VO2 máx. não são fornecidos pelo WHOOP
   e não aparecem nessa lista.
   **Relatório por mensagem (opcional).** Além da notificação do painel, o relatório da manhã e os avisos podem
   chegar no seu Telegram:
   ```bash
   docker run --rm -it --log-driver none -v "$PWD/data:/data" healthmon:local healthmon --pessoa <usuário> configurar-telegram
   docker compose restart healthmon
   ```
   O comando explica como criar o seu bot no Telegram (@BotFather), pede o token com a tela oculta e envia uma
   mensagem de teste. Você escolhe entre **resumo** (a mensagem traz recuperação, sono, HRV e o treino do dia; esses
   números passam pelos servidores do Telegram e ficam no histórico da conversa) e **só aviso** (a mensagem diz
   que há relatório novo, sem números; é o padrão). Cada pessoa configura o próprio Telegram; o de uma conta nunca
   recebe avisos de outra. Não executado contra o Telegram real.
   **Mandar anotações pelo Telegram.** Com o Telegram ligado, o que você envia ao seu bot é guardado no painel
   (Mais → Anotações) em até um minuto: texto ou foto vira anotação do dia; `/comi 150 g frango, 200 g arroz`
   registra a refeição; `/peso 82,4` registra o peso. Só a sua conversa é aceita. As fotos não são analisadas e
   ficam fora do backup do banco. Tudo o que você envia passa pelos servidores do Telegram.
9. **Ensaio de recuperação** (obrigatório antes de confiar no backup): `RECUPERACAO_DESASTRES.md`, seção
   "Recuperação completa em VM nova". O ensaio rápido, que não toca no banco em uso, é feito conta por conta
   (troque `<usuário>`):
   ```bash
   docker run --rm -it --log-driver none --tmpfs /tmp -e HEALTHMON_PESSOA=<usuário> -v "$PWD/data:/data" -v "$PWD/deploy:/deploy:ro" healthmon:local bash /deploy/oracle/ensaio-recuperacao.sh
   ```
10. **Cópia independente da Oracle:** cada pessoa, em Mais → Configurações → Backup externo → *Baixar backup cifrado*,
    salva no app Arquivos (iCloud) uma vez por semana. O arquivo só abre com a chave de recuperação.
11. **Fechar o SSH público:** `./deploy/oracle/fechar-ssh-publico.sh` e, no console da Oracle, remova a regra da
    porta 22 em *Networking → Virtual cloud networks → Security Lists*. A VM fica sem porta aberta à internet.

## 8. Critérios de "pronto" (todos dependem de execução real)
- [ ] 🔶 VM criada com rótulo Always Free; conta **não** convertida para Pay As You Go.
- [ ] 🔶 `configurar.sh` terminou as 10 etapas sem falha.
- [ ] 🔶 `validar-whoop` aprovado para cada conta conectada, com o relatório lido e sem valores copiados para lugar nenhum.
- [ ] 🔶 Conferência com o app WHOOP feita por você, item por item, em cada conta conectada.
- [ ] 🔶 Backup diário criado, enviado e conferido por 3 dias seguidos, em cada conta (Mais → Configurações → Backup externo).
- [ ] 🔶 Restauração provada: recuperação completa em uma VM nova e descartável (`--recuperar`). O ensaio rápido só vale para instalações de uma conta.
- [ ] 🔶 Painel aberto no iPhone pela rede privada; notificação recebida com a tela bloqueada.
- [ ] 🔶 Relatórios das 08h e das 22h gerados sozinhos por 3 dias, sem intervenção.
- [ ] 🔶 Fatura da Oracle em R$ 0 no fim do primeiro mês (*Billing → Cost analysis*).
- [ ] 🔶 Família (se houver): cada pessoa convidada, com a própria senha, a própria pulseira conectada e o próprio backup.

## Reconexão do WHOOP
O código não guarda data de expiração para o acesso ao WHOOP. Quando o WHOOP recusa a renovação do acesso, o
sistema marca a conexão como pendente, o painel oferece **Reconectar WHOOP** e o alerta **"Reconecte o WHOOP"** é
gerado. Nesse caso, a própria pessoa toca no botão e autoriza de novo. Para conferir o estado no terminal:
```bash
docker compose run --rm healthmon healthmon --pessoa <usuário> whoop
```
Esse comando não mostra segredos: informa se o app do WHOOP está configurado, o endereço de retorno, se a conta
está conectada e se já foi validada.

Se você usa Garmin, veja a nota no fim deste documento.

## Atualização do sistema
```bash
cd ~/healthmon && git pull && docker compose build && docker compose up -d
```
A atualização não exige comando por pessoa: o contêiner é recriado e o serviço volta com as mesmas contas.

## Recuperação de falhas
| Situação | O que acontece sozinho | O que fazer |
|---|---|---|
| VM reinicia | O contêiner volta; tarefas interrompidas são marcadas e relatórios atrasados do dia são gerados | Nada |
| **WHOOP pede reconexão** (renovação recusada ou acesso recusado na coleta) | A conexão da pessoa é marcada como pendente; o painel oferece **Reconectar WHOOP** e o alerta **"Reconecte o WHOOP"** é gerado | A pessoa toca em *Reconectar WHOOP* no painel e autoriza de novo |
| WHOOP fora do ar ou erro 5xx | Novas tentativas com espera crescente; a próxima coleta repete | Nada |
| Limite de requisições do WHOOP (429) | A coleta para pelo tempo informado pelo WHOOP (no mínimo 60 segundos) | Se repetir, confira `[whoop] max_requisicoes_dia` e `[coleta] intervalo_min` |
| Teto diário próprio de requisições atingido | A coleta espera o próximo dia (UTC) | Nada |
| Falha de rede | Novas tentativas; se persistir, o erro fica registrado | Ver o último erro em Configurações → Histórico de execuções |
| Validação reprovada (`validar-whoop`) | O relatório mostra quais checagens falharam | Ler as checagens no relatório; o sistema não corrige nada sozinho |
| Fuso dos registros diferente do configurado | `validar-whoop` avisa | Conferir `[perfil] fuso_horario` em `config.toml` |
| Sono não sincronizou às 08h | Até 4 novas tentativas a cada 30 minutos; depois o relatório sai com aviso | Abrir o app WHOOP com a pulseira por perto |
| Formato da resposta mudou | O endpoint é marcado com erro, o resto continua; alerta | `validar-whoop` e ajuste do leitor |
| Backup local falhou | Alerta "Backup diário falhou" | `--pessoa <usuário> backup`, depois `--pessoa <usuário> verificar-backup`; ver o histórico de execuções |
| Envio externo falhou | Novas tentativas às 9h20, 15h20 e 21h20; alerta após 2 falhas ou 36 h sem envio | Conferir a validade da URL do bucket (`RECUPERACAO_DESASTRES.md`, passo 4) |
| Banco corrompido | — | Parar o serviço e restaurar a conta: `RECUPERACAO_DESASTRES.md`, "Restaurar sobre um servidor que continua de pé" |
| VM perdida ou recuperada pela Oracle | — | VM nova e `./deploy/oracle/configurar.sh --recuperar` (`RECUPERACAO_DESASTRES.md`) |
| Esqueci a senha do painel | — | Modo família: `docker compose run --rm healthmon healthmon pessoa-senha <usuário>`. Modo de uma conta: `docker compose run --rm healthmon healthmon senha-dashboard` |
| Perdi a chave de recuperação | Os backups antigos ficam ilegíveis | Com o servidor de pé, gere uma nova (`chaves-recuperacao --forcar`, abaixo) e guarde a nova chave. Os backups antigos continuam exigindo a chave antiga |

Comando para gerar uma nova chave da casa, na VM. Para a chave própria de uma conta, use `--pessoa <usuário>` antes de `chaves-recuperacao`:
```bash
docker run --rm -it --log-driver none -v "$PWD/data:/data" healthmon:local healthmon chaves-recuperacao --forcar
```

## Modo família: contas extras
Use este roteiro para acrescentar **cada** pessoa depois da instalação do administrador.

**Antes de criar a conta, avise a pessoa**, em conversa direta, de que:
- ela terá o próprio usuário, senha, banco e pulseira, separados dos das demais;
- **você, como administrador do servidor, tem acesso técnico aos arquivos de todas as contas**, inclusive ao banco
  e aos tokens do WHOOP. O sistema separa as contas no acesso pelo painel, não contra quem administra a VM;
- **o sistema não é para menores de 18 anos**: a triagem bloqueia todas as áreas personalizadas para quem tem menos
  de 18 anos. O cadastro da conta não confere a idade. Não crie conta para menor de idade.
- o limite do sistema é de 10 contas (`MAX_PEOPLE`, no código).
- **Avisos:** cada pessoa recebe os próprios avisos **só por push no iPhone dela**, com conteúdo mínimo. Telegram e
  e-mail não são usados no modo família, e os segredos de quem administra (Telegram, SMTP) não são herdados.
- **Inteligência artificial externa:** o consentimento para IA em nuvem não pode ser dado pelo terminal no modo
  família. A IA externa permanece desligada.

1. 🔶 No terminal da VM:
   ```bash
   ./deploy/oracle/configurar.sh --pessoa
   ```
   O script pede um SIM da pessoa, depois o usuário e o nome a exibir. A **própria pessoa** digita a senha dela
   (10 caracteres ou mais, duas vezes, oculta). Em seguida tenta baixar a tabela de alimentos para a conta e
   reinicia o serviço.
2. 🔶 **Convite na Tailscale:** painel da Tailscale → *Users → Invite*. Confira o limite de usuários do plano antes.
3. 🔶 **No iPhone da pessoa:** app Tailscale ligado; no Safari, abrir o endereço do painel; entrar com o usuário e a
   senha dela (a senha foi digitada por ela na criação da conta); tocar em **Mais → Configurações → Fonte de dados e
   sistema → Conectar WHOOP** e autorizar com a conta WHOOP dela, **no mesmo aparelho** (ver seção 7). Ela pode trocar
   a senha em **Mais → Configurações → Senha**. Adicionar o painel à Tela de Início e ativar as notificações, se quiser.
4. Você, no terminal, confere:
   ```bash
   docker compose run --rm healthmon healthmon pessoas
   docker compose run --rm healthmon healthmon --pessoa <usuário> validar-whoop
   docker compose run --rm healthmon healthmon --pessoa <usuário> historico --dias 365
   ```
   `pessoas` lista as contas e informa se a pulseira de cada uma está conectada.

**Operação por pessoa.** Cada conta tem suas próprias tarefas (sincronização, relatórios, backup), identificadas
com o usuário no nome. Reinicie o serviço depois de criar uma conta (o script já faz isso).

**Senha de uma pessoa:** a própria pessoa troca a senha no painel (**Mais → Configurações → Senha**). Quem
administra só define a senha inicial e pode redefini-la com `pessoa-senha`, que não leva `--pessoa`:
`docker compose run --rm healthmon healthmon pessoa-senha <usuário>`. Nesse caso, a própria pessoa digita a nova senha.

**Remover uma pessoa:** `docker compose run --rm healthmon healthmon pessoa-remover <usuário>`. O comando pede que
você digite `APAGAR <usuário>`, desconecta o WHOOP dela e apaga a pasta da conta, com o banco e os tokens. **Não
alcança** as cópias que já estão no bucket (`<usuário>/…`) nem as cópias baixadas no iPhone dela. Os objetos do
bucket só podem ser apagados pelo console da Oracle (a PAR não apaga).

## Exportar, apagar e desativar tudo
- Exportar os dados de uma conta em JSON (**o arquivo não é cifrado** e **não inclui os arquivos de exames**, que ficam
  na pasta `exames/` da conta; só o banco é exportado). `exportar` recusa `--pessoa todas`:
  `docker compose run --rm healthmon healthmon --pessoa <usuário> exportar /data/exportacao-<usuário>.json`
- Desconectar o WHOOP de uma conta (revoga o acesso no WHOOP e apaga os tokens do servidor):
  `docker compose run --rm healthmon healthmon --pessoa <usuário> desconectar-whoop`.
  Se o comando não conseguir confirmar a revogação, remova o app em WHOOP → Mais → Integrações.
- Apagar os dados de uma conta: `docker compose run --rm healthmon healthmon --pessoa <usuário> apagar-dados --confirmar`
  (é preciso digitar `APAGAR`). Esse comando **não** revoga o WHOOP: rode `desconectar-whoop` antes. Ele apaga só a
  pasta da conta, não os arquivos compartilhados da casa.
- Desativação completa, na ordem:
  1. Para cada pessoa: `desconectar-whoop` (ou remover o app em WHOOP → Mais → Integrações).
  2. `docker compose down`, depois `apagar-dados --confirmar` de cada conta (com `--pessoa`) e, por último, apagar a
     pasta `data/` do repositório na VM, que ainda guarda os segredos compartilhados (Client ID e Client Secret do WHOOP,
     URL do bucket) e a chave pública.
  3. No console da Oracle: apagar os objetos e o bucket (as versões antigas também), depois *Terminate* na
     instância marcando a exclusão do volume de inicialização.
  4. No painel da Tailscale: remover a máquina e os convidados.
  5. No painel de desenvolvedor do WHOOP: remover o app criado na etapa 9 (não verificado neste ambiente).
  6. No iPhone: apagar o ícone do painel, as cópias de backup no app Arquivos e a chave no app Senhas.
  7. No GitHub: remover a *deploy key*.

---

## Nota: se usar Garmin
A Garmin deixou de ser o caminho principal. Ela continua disponível como opção (`[fonte] dispositivo = "garmin"` em
`config.toml`). Nesse caso, em vez das etapas 9 e 10 do WHOOP:
- Gere a chave pessoal em connect.garmin.com/app/settings/personalApiToken e grave-a com
  `docker compose run --rm healthmon healthmon trocar-chave-garmin` (digitação oculta; a chave não pode passar por linha de comando).
- Valide com `docker compose run --rm healthmon healthmon --pessoa <usuário> validar-garmin`.
- A conferência é a mesma tela **Conferência com o app**; o texto da tela indica o app do dispositivo em uso
  (Garmin Connect, nesse caso), e os itens são os da Garmin.
- A chave expira. O sistema avisa 14 e 3 dias antes da data informada. Para trocar: gere a nova, rode
  `trocar-chave-garmin`, reinicie o serviço e rode `validar-garmin`.
- Revogação: a chave é revogada em connect.garmin.com/app/settings/personalApiToken.

Este documento não foi testado com Garmin em ambiente real.
