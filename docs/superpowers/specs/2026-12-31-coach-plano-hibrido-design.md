# Coach do plano híbrido (design resumido)

## Intenção
O painel passa a conduzir o plano de treino híbrido de 12 semanas (força, corrida, natação, bike) rumo ao
Ironman: diz o treino do dia pela manhã, cobra o registro à noite, ajusta carga e volume pelas regras do
próprio plano e pelos sinais do WHOOP, e oferece uma conversa simples dentro do painel.

## Decisões do usuário
- Sem IA generativa e sem API paga: o coach é um motor de regras. Nenhum dado sai da máquina.
- Telegram ainda não foi ativado: os avisos saem pelos canais já configurados (hoje, push) e passam a ir ao
  Telegram quando ele for ligado, sem mudança de código.

## Objetivos
- O plano (arquivo fornecido pelo usuário, versão 1, início 04/01/2027) é a fonte: semana tipo, três versões
  (completa, enxuta, mínima), tabela de 12 semanas, testes da semana 1, regras de progressão e de revisão.
- Mensagem da manhã com o treino do dia; lembrete à noite se não houver registro; revisão no domingo.
- Conversa por frases curtas ("treino", "feito", "não deu", "dor 4 joelho", "corri 12 min", "semana",
  "versão enxuta"), no painel e no Telegram.

## Não objetivos
- Conversa livre sobre qualquer assunto; prescrição médica; nutrição (segue no módulo existente).
- Reescrever o gerador de plano de musculação existente: ele continua disponível quando o coach está desligado.

## Antiobjetivos
- Passar por cima da triagem de saúde, dos sintomas de alerta ou dos bloqueios de segurança existentes.
- Registrar treino presumido: só entra no histórico o que o usuário relatou.
- Repor treino perdido.

## Abordagens consideradas
1. **Motor de regras (escolhida).** Grátis, privado, previsível e testável. Limite: não conversa livremente.
2. IA na nuvem. Conversa livre, mas custa por uso e envia dados de saúde para fora: contraria duas regras do
   usuário, que a recusou.
3. Modelo local (Ollama). Não cabe na máquina gratuita (1 GB de memória).

## Como funciona
- `healthmon/coach.py`: plano embutido como dados; estado em `settings` (início, versão, linha da tabela por
  semana, linha da corrida); tabelas novas `coach_log` (sessão planejada: feita ou perdida, esforço, dor) e
  `coach_messages` (conversa).
- Sessão do dia = linha da semana × dia da semana × versão. Quarta tem duas sessões (corrida e força).
- Segurança, nesta ordem: sintomas de alerta e triagem do perfil (módulo `safety`, inalterado) bloqueiam;
  depois os sinais do plano (batimentos ao acordar, sono, dor, disposição): 1 amarelo mantém a carga,
  2 amarelos cortam 30% do volume por 3 dias, 1 vermelho manda descansar 2 dias.
- Carga: sobe 2,5 kg (superiores) ou 5 kg (inferiores) quando todas as séries chegam ao topo da faixa com a
  folga prevista; obedece ao mesmo bloqueio de calibração já usado pelo painel.
- Corrida: só avança de linha sem dor relatada após a corrida anterior; entrada na tabela pelo teste da semana 1.
- Revisão semanal: 6–7 sessões feitas avança; 4–5 repete; até 3 volta uma semana e usa a versão mínima; duas
  semanas seguidas abaixo de 5 tornam a versão mínima oficial.
- A revisão da semana é decidida na segunda de manhã, pelo que foi relatado até domingo, e vem na mensagem do dia.
- Sinal de força (queda em treinos seguidos) não é automático nesta versão.
- Nas versões enxuta e mínima vale a mesma folga da completa: faltar até 1 sessão avança (decisão de implementação).
- Integração: mensagem diária (`reports`), lembrete das 20h30 (`service`), Telegram (`inbox`),
  rotas `/api/coach*` e tela "Coach" no painel.

## A cargo de quem implementa
Texto exato das mensagens, formato da tela, nomes internos e a gramática das frases aceitas.
