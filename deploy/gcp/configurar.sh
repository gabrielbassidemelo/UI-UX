#!/usr/bin/env bash
# Configuração guiada do healthmon em uma VM do Google Cloud (e2-micro do nível gratuito).
# Execute com o seu usuário da VM, dentro do repositório clonado:
#     ./deploy/gcp/configurar.sh              primeira instalação
#     ./deploy/gcp/configurar.sh --recuperar  VM nova, restaurando o histórico da cópia externa
#     ./deploy/gcp/configurar.sh --pessoa     acrescenta a conta de mais uma pessoa da família
#
# Ordem: a conta de quem administra, a chave de recuperação e a cópia externa são configuradas e TESTADAS com o
# banco ainda vazio. Só depois, e com a sua autorização explícita, o app do WHOOP é configurado e dados reais chegam.
# Todo segredo é digitado dentro do contêiner, com eco desligado e sem registro de saída (--log-driver none):
# não passa por linha de comando, histórico do shell, log do sudo, conversas, código ou GitHub.
# O script pode ser repetido: etapas já concluídas são puladas.
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
MODO="${1:-instalar}"
C="docker compose"
RUN="$C run --rm healthmon healthmon"
# Comandos que mostram ou recebem segredos: contêiner avulso, interativo, sem log em disco.
SEC="docker run --rm -it --log-driver none --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges -v $PWD/data:/data healthmon:local healthmon"
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
ask() { local a; read -r -p "$1 " a; printf '%s' "$a"; }
has() { sudo grep -q "^$1=..*" data/secrets.env; }
tem_bucket() { sudo grep -Eq '^offsite_bucket = "[a-z0-9]' data/config.toml; }
pede_bucket() {
  local b; b=$(ask "Nome do bucket do Google Cloud Storage (docs/IMPLANTACAO_GOOGLE.md, seção 5):")
  [[ "$b" =~ ^[a-z0-9][a-z0-9._-]{1,61}[a-z0-9]$ ]] || { echo "Nome de bucket inválido."; exit 1; }
  $RUN definir-config backup offsite_bucket "$b"
}
nova_pessoa() {   # pergunta o usuário e o nome, cria a conta e devolve o usuário em $PID_NOVO
  PID_NOVO=$(ask "Usuário (2 a 24 letras minúsculas, sem espaços; ex.: gabriel):")
  [[ "$PID_NOVO" =~ ^[a-z][a-z0-9_-]{1,23}$ ]] || { echo "Usuário inválido."; exit 1; }
  local nome; nome=$(ask "Nome a exibir no painel:")
  $SEC pessoa-adicionar "$PID_NOVO" "$nome"
}

sudo -n true 2>/dev/null || { echo "Este script precisa de sudo sem senha (o usuário criado pelo SSH do Google já tem)."; exit 1; }
command -v docker >/dev/null || { echo "Docker ainda não instalado. O script de inicialização da VM leva uns 5 minutos; tente de novo em seguida."; exit 1; }
if ! docker info >/dev/null 2>&1; then
  sudo usermod -aG docker "$USER"
  echo "Seu usuário foi colocado no grupo docker. Feche este terminal, abra de novo e rode o script outra vez."; exit 1
fi
sudo mkdir -p data && sudo chown 10001:10001 data && sudo chmod 700 data

if [ "$MODO" = "--pessoa" ]; then
  say "Nova conta da família"
  echo "A própria pessoa deve digitar a senha dela. Você, como administrador do servidor, tem acesso técnico aos"
  echo "arquivos de todos: avise a pessoa disso antes de criar a conta. As recomendações são só para adultos: com data"
  echo "de nascimento de menor de 18 anos, o painel só descreve os dados e não recomenda nada."
  [ "$(ask 'A pessoa está ciente e de acordo? Digite SIM:')" = "SIM" ] || { echo "Nada foi criado."; exit 0; }
  nova_pessoa
  $RUN --pessoa "$PID_NOVO" alimentos baixar-taco || echo "Tabela TACO não baixada agora (pode repetir depois)."
  $C restart healthmon
  echo "Conta criada. Convide a pessoa para a sua rede Tailscale (painel da Tailscale → Users → Invite); no iPhone dela:"
  echo "app Tailscale, abrir o endereço do painel, entrar com o usuário '$PID_NOVO' e tocar em Conectar WHOOP."
  exit 0
fi

say "1 Construindo a imagem ($(uname -m)); alguns minutos na primeira vez…"
$C build --quiet

say "2 Criando a estrutura de dados…"
$RUN init >/dev/null

say "3 Sua conta (você é a primeira pessoa e quem administra o servidor)"
ADMIN=$(sudo cat data/administrador 2>/dev/null || true)          # gravado na primeira instalação
if [ -n "$ADMIN" ] && sudo test -d "data/pessoas/$ADMIN"; then
  echo "Já existe: $ADMIN"
else
  nova_pessoa; ADMIN="$PID_NOVO"
  echo "$ADMIN" | sudo tee data/administrador >/dev/null && sudo chown 10001:10001 data/administrador && sudo chmod 600 data/administrador
fi
P="--pessoa $ADMIN"

if [ "$MODO" = "--recuperar" ]; then
  say "4 Recuperação: bucket da cópia externa"
  tem_bucket || pede_bucket
  say "5 Recuperação: escolher e restaurar o backup de cada pessoa (pede a chave de recuperação)"
  echo "Nenhuma chave nova é gerada e nenhum backup é enviado antes de a restauração terminar."
  QUEM="$ADMIN"
  while [ -n "$QUEM" ]; do
    echo "Restaurando a conta '$QUEM'…"
    $SEC --pessoa "$QUEM" restaurar
    QUEM=""
    if [ "$(ask 'Restaurar a conta de outra pessoa da família? Digite SIM ou Enter para seguir:')" = "SIM" ]; then nova_pessoa; QUEM="$PID_NOVO"; fi
  done
  echo "Conferindo que os próximos backups funcionam com a mesma chave: backup → envio…"
  $RUN --pessoa todas backup >/dev/null && $RUN --pessoa todas backup-externo || { echo "O backup após a restauração falhou; resolva antes de seguir."; exit 1; }
else
  say "4 Chave de recuperação dos backups (vale para todas as contas da casa)"
  if sudo test -s data/recovery_public.key; then
    echo "Já existe. (Os backups só abrem com a chave de recuperação que você guardou.)"
  else
    echo "A chave aparece UMA vez. Guarde no app Senhas do iPhone; em seguida o sistema pede que você a cole de volta para conferir."
    NOVA_CHAVE=1
  fi
  say "5 Cópia externa dos backups (Google Cloud Storage)"
  tem_bucket || pede_bucket
  N=$($RUN $P backup-externo --contar | tr -dc '0-9') || { echo "Não consegui listar o bucket. Confira o nome e se a VM foi criada com Storage em Read Write (Access scopes)."; sudo sed -i 's/^offsite_bucket = .*/offsite_bucket = ""/' data/config.toml; exit 1; }
  if [ "${NOVA_CHAVE:-0}" = 1 ] && [ "${N:-0}" -gt 0 ]; then
    echo "O bucket JÁ CONTÉM $N backup(s) desta conta e esta máquina não tem chave de recuperação."
    echo "Se você está reconstruindo o servidor, use:  ./deploy/gcp/configurar.sh --recuperar"
    echo "Se quer mesmo começar do zero, crie um bucket novo."
    exit 1
  fi
  [ "${NOVA_CHAVE:-0}" = 1 ] && $SEC chaves-recuperacao
  echo "Testando com o banco ainda vazio: backup → envio → conferência…"
  $RUN $P backup >/dev/null
  if ! $RUN $P backup-externo; then
    echo "O envio externo FALHOU. Confira o bucket e o acesso Read Write ao Storage na VM, e rode o script de novo."
    echo "Nenhum dado real será solicitado enquanto o backup externo não funcionar."
    exit 1
  fi
  echo "Agora a prova de que a SUA chave abre o backup (cole a chave guardada):"
  $SEC $P verificar-backup --com-chave || { echo "A chave não abriu o backup. Não prossiga: gere outra com 'chaves-recuperacao --forcar'."; exit 1; }
fi

say "6 Verificações de segurança"
FAIL=0
chk() { if eval "$2"; then echo "  ok    $1"; else echo "  FALHA $1"; FAIL=1; fi; }
chk "secrets.env com permissão 600"            '[ "$(sudo stat -c %a data/secrets.env)" = "600" ]'
chk "pasta data/ com permissão 700"            '[ "$(sudo stat -c %a data)" = "700" ]'
chk "pastas das pessoas com permissão 700"     '! sudo find data/pessoas -maxdepth 1 -mindepth 1 ! -perm 700 | grep -q .'
chk "painel publicado só em 127.0.0.1"         'grep -q "127.0.0.1:8765:8765" docker-compose.yml'
chk "contêiner roda sem root (uid 10001)"      '[ "$(docker run --rm --entrypoint id healthmon:local -u)" = "10001" ]'
chk "contêiner somente leitura"                'grep -q "read_only: true" docker-compose.yml'
chk "chave pública de recuperação presente"    'sudo test -s data/recovery_public.key'
chk "IA externa desabilitada"                  'sudo grep -Eq "^modo = \"regras\"" data/config.toml'
chk "pulseira configurada: WHOOP (API oficial)" 'sudo grep -Eq "^dispositivo = \"whoop\"" data/config.toml'
chk "Tailscale conectado"                      'command -v tailscale >/dev/null && tailscale status >/dev/null 2>&1'
chk "Tailscale Funnel (exposição pública) desligado" '! (sudo tailscale funnel status 2>/dev/null | grep -q "Funnel on")'
[ "$FAIL" = 0 ] || { echo "Corrija as falhas acima e rode o script de novo (para o Tailscale: sudo tailscale up --ssh)."; exit 1; }

say "7 Autorização para receber dados reais de saúde"
cat <<'TXT'
A partir daqui o WHOOP será conectado e dados reais chegarão a ESTA máquina.
  • Onde ficam: em data/pessoas/<usuário>/healthmon.db nesta VM (Google Cloud, em um datacenter nos
    Estados Unidos), um banco separado por pessoa.
  • Quem tem acesso técnico: você (administra o servidor e alcança os arquivos de todas as contas), o Google
    (infraestrutura da VM e do bucket; no bucket só existe arquivo cifrado), a Tailscale (coordena a conexão;
    o tráfego é cifrado de ponta a ponta) e o WHOOP (origem dos dados).
  • O que sai da VM: pedidos de leitura à API do WHOOP; o backup JÁ CIFRADO para o bucket; avisos curtos de
    notificação para o iPhone de cada pessoa. Nenhum dado de saúde vai para GitHub, serviços de IA ou terceiros.
  • Como desfazer: desconectar o WHOOP no painel, `healthmon apagar-dados`, apagar bucket e VM.
Detalhes: docs/SEGURANCA_LGPD.md (seção "Antes de usar dados reais").
TXT
[ "$(ask 'Digite AUTORIZO para continuar (qualquer outra coisa encerra sem configurar o WHOOP):')" = "AUTORIZO" ] || { echo "Encerrado sem dados reais novos. Tudo o que foi feito até aqui continua válido."; exit 0; }

say "8 Iniciando o serviço e publicando só dentro da sua rede Tailscale…"
$RUN definir-config dashboard https true
URL="https://$(tailscale status --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
$RUN definir-config notificacoes url_dashboard "$URL"
$C up -d
sudo tailscale serve --bg 8765

say "9 App do WHOOP (um só, serve para toda a família)"
if has WHOOP_CLIENT_ID && has WHOOP_CLIENT_SECRET; then
  echo "Client ID e Client Secret já gravados."
else
  cat <<TXT
No iPhone, abra https://developer-dashboard.whoop.com, entre com a sua conta WHOOP e crie um App:
  • Scopes: read:recovery, read:cycles, read:sleep, read:workout e offline
  • Redirect URI (copie exatamente):   $URL/whoop/callback
Depois cole abaixo o Client ID e o Client Secret (não aparecem na tela).
TXT
  $SEC definir-segredo WHOOP_CLIENT_ID
  $SEC definir-segredo WHOOP_CLIENT_SECRET
  $C restart healthmon
fi
$RUN --pessoa todas alimentos baixar-taco >/dev/null 2>&1 || echo "Tabela TACO não baixada agora (pode repetir depois)."

say "10 Conecte a sua pulseira pelo painel"
cat <<TXT
Painel: $URL   (abra no Safari do iPhone com o Tailscale ligado e adicione à Tela de Início)
  1. Entre com o usuário '$ADMIN' e a senha que você criou.
  2. Mais → Configurações → Conectar WHOOP, e autorize no site do WHOOP.
  3. Volte aqui e rode a validação (o relatório não contém valores de saúde):
       $RUN $P validar-whoop
  4. Importe o histórico:
       $RUN $P historico --dias 365
  5. (Opcional) Receba o relatório da manhã e os avisos no seu Telegram:
       $SEC $P configurar-telegram
       $C restart healthmon
Próximos passos (docs/IMPLANTACAO_GOOGLE.md, seção 7): conferência com o app WHOOP, ensaio de recuperação, contas da
família (./deploy/gcp/configurar.sh --pessoa) e fechar o SSH público.
TXT
