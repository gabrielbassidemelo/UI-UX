# healthmon — inteligência fisiológica pessoal (WHOOP ou Garmin)

Sistema pessoal que coleta os dados da sua pulseira **WHOOP** pela API oficial (v2), guarda o histórico num
banco SQLite, constrói linhas de base individuais e produz, todos os dias, um plano com treino, metas
nutricionais e pontos de atenção, cada item com justificativa, dados usados, evidência científica e grau
de confiança. Roda sozinho numa VM gratuita e é usado pelo iPhone como um app (PWA). A Garmin continua disponível
como opção. Uma mesma instalação pode atender **várias pessoas da família**, cada uma com conta, banco e backups próprios.

> **Estado em 09/12/2026:** a suíte `pytest -q` teve 368 testes: 367 passaram e 1 falhou
> (`tests/test_whoop_demo.py`, arquivo novo, ainda sem commit), todos com **dados sintéticos**. **A integração real
> com o WHOOP, o envio à cópia externa, a restauração em VM nova e as contas da família em operação não foram
> validados com dados reais**, e nada foi implantado: isso depende de você criar a VM, criar o app no WHOOP e digitar
> os segredos no servidor. Veja `docs/IMPLANTACAO.md`. O relatório da fase 2 está em `docs/RELATORIO_FASE2.md`.

## O que faz
- **Coleta oficial (WHOOP):** API oficial v2 do WHOOP, com autorização OAuth por pessoa, pelo painel. Lê ciclo,
  recuperação, sono e treinos, respeita os limites publicados, sincroniza por intervalo de datas e avisa quando a
  pulseira precisa ser reconectada. A Garmin (Personal API oficial) é a alternativa, com chave pessoal.
- **Estatística individual:** faixa usual por mediana e MAD, EWMA, tendências, detecção de mudança,
  efeito do dia da semana, qualidade dos dados e backtesting de previsões.
- **Metabolismo:** taxa basal (Mifflin-St Jeor; Cunningham com percentual de gordura), três estimativas de
  gasto diário com intervalo e recalibração pela sua ingestão e evolução de peso.
- **Treino adaptativo:** plano periodizado conforme objetivo, nível, equipamento e limitações; progressão
  de carga; ajuste diário por vários sinais mais a sua percepção; limites de segurança fixos.
- **Nutrição:** metas de calorias, macros, fibra e água; registro de refeições por texto com a tabela
  TACO; sugestão de cardápio por programação linear.
- **Suplementação e base científica:** fichas de 8 suplementos, regras que podem concluir "desnecessário",
  56 referências com busca local.
- **Exames, experimentos e evolução:** exames com a referência do laboratório; experimentos A/B em você
  mesmo; objetivos; histórico de decisões e resultados.
- **Relatórios e notificações:** diário (08h), noturno (22h), semanal e mensal; push no iPhone com texto
  genérico.
- **Triagem e calibração:** triagem de saúde obrigatória antes das recomendações personalizadas;
  estágios de calibração pelos dias válidos (observação, linha de base, personalizado, longitudinal);
  referências com classes de verificação, que desabilitam a regra quando abaixo do nível mínimo.
- **Conferência com o app:** tela para comparar, indicador por indicador, o valor do sistema com o do app WHOOP
  (ou do Garmin Connect, se a pulseira for a Garmin).
- **Contas da família:** uma pasta e um banco por pessoa, login por usuário, tokens e backups separados. Quem
  administra o servidor tem acesso técnico aos arquivos de todas as contas (ver `docs/SEGURANCA_LGPD.md`).
- **Segurança:** painel só em rede privada (Tailscale), senha com scrypt, backups cifrados com chave pública
  (o servidor cria, mas não abre), cópia externa, exportação e exclusão dos dados. Os testes desses mecanismos
  usam dados sintéticos.

## Documentação
| Documento | Conteúdo |
|---|---|
| [docs/RELATORIO_FASE2.md](docs/RELATORIO_FASE2.md) | Relatório da fase 2: auditoria, testes, o que está pronto, o que falta, limitações |
| [docs/INFRAESTRUTURA.md](docs/INFRAESTRUTURA.md) | Comparação Oracle × Supabase/Cloudflare, custos, riscos |
| [docs/IMPLANTACAO.md](docs/IMPLANTACAO.md) | Passo a passo pelo iPhone (WHOOP e contas da família), validação real (pendente), critérios de pronto |
| [docs/MANUAL_IPHONE.md](docs/MANUAL_IPHONE.md) | Como usar no dia a dia: entrar, conectar a pulseira, check-in, estágios, selos, backup |
| [docs/OPERACAO.md](docs/OPERACAO.md) | Comandos do `healthmon` (com `--pessoa`), agenda de tarefas, alertas, recuperação de falhas |
| [docs/ARQUITETURA.md](docs/ARQUITETURA.md) | Módulos, contas da família, fluxo de decisão, modelos estatísticos, modalidades de IA |
| [docs/METODOLOGIA.md](docs/METODOLOGIA.md) | Métodos de análise, estágios de calibração e referências dos métodos |
| [docs/EVIDENCIAS.md](docs/EVIDENCIAS.md) | Referências, classes de verificação, regras e limites de segurança |
| [docs/VALIDACAO_ESTATISTICA.md](docs/VALIDACAO_ESTATISTICA.md) | Medição dos detectores por simulação com dados sintéticos (não é validação com dados reais) |
| [docs/SEGURANCA_LGPD.md](docs/SEGURANCA_LGPD.md) | Relatório de segurança e privacidade (seção 0: antes de usar dados reais) |
| [docs/RECUPERACAO_DESASTRES.md](docs/RECUPERACAO_DESASTRES.md) | Backup externo por conta, formato HMBK2, ensaio de recuperação (ainda não executado com bucket real) |
| [docs/PESQUISA_INTEGRACOES.md](docs/PESQUISA_INTEGRACOES.md) | Integrações avaliadas: WHOOP (adotado) e Garmin (histórico) |

## Desenvolvimento
```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
pytest -q                                   # suíte completa, só dados sintéticos
HEALTHMON_HOME=/tmp/hm-demo healthmon init && HEALTHMON_HOME=/tmp/hm-demo healthmon demo   # banco de demonstração
```
Subagentes do Claude Code para manutenção estão em `.claude/agents/` (arquiteto, desenvolvedor,
científico, segurança, qualidade e operacional). A versão estável da fase 1 é o commit `39796ea`.

## Aviso
Ferramenta informativa de acompanhamento pessoal. Não faz diagnóstico, não prescreve tratamento nem
suplementos e não substitui médico, nutricionista ou professor de educação física. Medições de vestíveis
e os valores calculados aqui são estimativas, não exames clínicos.
