# Implantação no Google Cloud, pelo iPhone

**Estado em 27/12/2026:** este roteiro substitui a Oracle para quem não tem CNPJ (o cadastro da Oracle no Brasil
passou a oferecer só conta "Corporate"). Os scripts e o envio de backup ao Google foram testados apenas no
ambiente de desenvolvimento, com o Google **simulado** e dados sintéticos. **Nada foi executado em uma VM real
do Google, em um bucket real, contra a API real do WHOOP ou em um iPhone real.** Espere ajustes na primeira
execução. As etapas depois da instalação (validação, conferência com o app, ensaio de recuperação) são as da
seção 7 de `IMPLANTACAO.md`.

## Custos e limites (leia antes)
Conferido em 27/12/2026 na página oficial do nível gratuito do Google Cloud (docs.cloud.google.com/free):
- **Gratuito sem prazo:** 1 VM `e2-micro` por mês em `us-central1`, `us-west1` ou `us-east1`; 30 GB de disco
  **padrão** (*Standard persistent disk*); 1 GB de tráfego de saída por mês; 5 GB de Cloud Storage nas mesmas regiões.
- **Fora dessas regiões ou desses tipos, é cobrado.** O console mostra uma estimativa mensal em dólares mesmo para
  a VM gratuita; o desconto do nível gratuito aparece só na fatura.
- **Teste de 90 dias:** durante o teste o cartão não é cobrado. Para manter a VM depois, a conta precisa ser
  ativada como conta paga. Dentro dos limites acima o uso continua gratuito; o que passar deles é cobrado.
  **Essa ativação é uma decisão sua**; crie o alerta de orçamento da seção 1 antes dela.
- **Local dos dados:** a VM e o bucket ficam nos Estados Unidos.
- A VM tem 1 GB de memória. O sistema foi desenhado para isso, mas não foi executado nela.

Regra geral: **segredos nunca passam pelo chat.** Senhas, Client ID e Client Secret do WHOOP são digitados só no
terminal do servidor. A chave de recuperação aparece no terminal e vai direto para o app Senhas do iPhone.

## 1. 🔶 Contas
1. **Google Cloud:** cloud.google.com/free → *Get started for free*. Tipo de conta: **Indivíduo**. O cadastro pede
   CPF e cartão para verificação.
2. **Alerta de orçamento:** no console, *Billing → Budgets & alerts → Create budget*, valor de R$ 5, com aviso por
   e-mail em 50%, 90% e 100%. O alerta avisa; ele não bloqueia cobranças.
3. **Tailscale:** conta gratuita (plano Personal), app no iPhone, e em login.tailscale.com → *DNS* ligue
   **MagicDNS** e **HTTPS Certificates**.
4. **WHOOP:** confirme que consegue entrar em developer-dashboard.whoop.com com a conta da pulseira.

## 2. 🔶 Criar o bucket dos backups
*Cloud Storage → Buckets → Create*:
- **Nome:** único no mundo, só letras minúsculas, números e hífen (ex.: `healthmon-backup-` seguido de letras ao acaso). Anote.
- **Location type:** *Region* → `us-central1` (a mesma região da VM).
- **Storage class:** *Standard*.
- **Access control:** *Uniform*, com **Enforce public access prevention** marcado.
- Deixe a proteção *Soft delete* no padrão (7 dias): ela permite recuperar um backup apagado por engano.

No bucket só entram arquivos já cifrados. Um bucket serve a casa inteira; cada conta grava em uma pasta própria.

## 3. 🔶 Criar a máquina virtual
*Compute Engine → VM instances → Create instance* (na primeira vez o console pede para ativar a Compute Engine API).
- **Region:** `us-central1` (Iowa). **Machine type:** série *E2* → **e2-micro**.
- **Boot disk → Change:** *Ubuntu 24.04 LTS* (x86/64), tipo **Standard persistent disk**, tamanho **30 GB**.
  O padrão do console é *Balanced*, que **não** é gratuito: troque.
- **Identity and API access → Access scopes:** *Set access for each API* → **Storage: Read Write**. Sem isso o
  backup externo falha com erro 403.
- **Firewall:** deixe *Allow HTTP* e *Allow HTTPS* desmarcados.
- **Advanced options → Management → Automation → Startup script:** cole todo o conteúdo de `deploy/gcp/startup.sh`.
- *Create* e aguarde uns 5 minutos (o script instala Docker e Tailscale).

## 4. 🔶 Rede privada
1. Na lista de VMs, toque em **SSH** (abre um terminal no navegador).
2. No terminal:
   ```bash
   sudo tailscale up --ssh
   ```
   Abra o link exibido e autorize a máquina na sua conta Tailscale.
3. A partir daqui você pode usar o terminal da Tailscale: login.tailscale.com → *Machines* → a VM → *SSH*.

## 5. 🔶 Obter o código
```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519 && cat ~/.ssh/id_ed25519.pub
```
Copie a linha exibida e adicione em GitHub → repositório → *Settings → Deploy keys → Add deploy key* (somente
leitura, **sem** marcar *Allow write access*). Depois:
```bash
git clone git@github.com:gabrielbassidemelo/UI-UX.git healthmon
cd healthmon
git checkout claude/garmin-cirqa-health-monitoring-2mpc9g
```

## 6. 🔶 Configuração guiada
```bash
./deploy/gcp/configurar.sh
```
Na primeira vez o script coloca o seu usuário no grupo `docker` e pede para fechar e abrir o terminal; rode de novo.
Ele então: constrói a imagem, cria a sua conta, gera a chave de recuperação (guarde no app Senhas), pede o **nome do
bucket**, testa backup → envio → conferência com o banco vazio, faz as verificações de segurança, pede `AUTORIZO`,
publica o painel só na sua rede Tailscale e pede as credenciais do app do WHOOP.

Depois: abra o painel no iPhone, conecte o WHOOP e siga a seção 7 de `IMPLANTACAO.md` (onde aparecer
`deploy/oracle/`, use `deploy/gcp/`). Para fechar o SSH público: `./deploy/gcp/fechar-ssh-publico.sh` e apague a
regra `default-allow-ssh` em *VPC network → Firewall*.

## Recuperação em uma VM nova
Crie outra VM (seção 3) **no mesmo projeto do Google**, repita as seções 4 e 5 e rode
`./deploy/gcp/configurar.sh --recuperar`, informando o mesmo bucket e a chave de recuperação.
Você também pode baixar qualquer backup pelo console do Google (*Cloud Storage → o bucket*) e guardar uma cópia fora dele.
