# Protocolo A/B do Loop Transformer (C0-17)

**Status:** piloto experimental. CI e testes de regressão verificam o
software, não vantagem empírica com modelos reais.

## Pré-registro

- Oito tarefas sintéticas inéditas, balanceadas por dificuldade (simples,
  defeitos múltiplos e regressão), cinco casos de desenvolvimento e
  cinco casos finais independentes por tarefa. Ordem AB/BA balanceada e
  fixada antes de contatar modelos. Começo, contrato, modelos de cada
  papel, effort, limite de três rodadas e timeout idênticos.
- A = algoritmo v1 com feedback enxuto C0-16; B = v2 com feedback
  enxuto C0-17 e checkpoint verificável. Sem sondas extras exclusivas
  de B, para não confundir benefício do decisor com informação ou
  testes adicionais. Avaliar o uso de sondas extras em uma ablação
  separada.
- Construtor e juiz recebem texto, em sessões novas; sem ferramentas
  externas, sem continuidade de conversa, sem dados do holdout.
  Registrar modelo/configuração, chamadas, tokens fornecidos pelo
  provedor, tempo, códigos de saída, âncora e candidato escolhido.
  Medir cota do provedor separadamente; não inferir custo monetário
  de uma assinatura.
- Holdout fixado por hash em armazenamento separado antes do
  experimento, acessível apenas ao avaliador final. Não o inclua
  na árvore, régua, cadeia, feedback ou instruções. Materialize-o
  somente depois de encerradas as sessões. Execute sobre cópias
  dos selecionados: última árvore de A; checkpoint admitido de B
  (ausência de checkpoint é falha). Não selecione ou repare com
  base nos resultados finais. Não confunda esse protocolo com
  sandbox OS fornecido pelo Jim.
- Infraestrutura ou resposta inválida é registrada, não reexecutada
  seletivamente. Qualquer modificação após observar holdout exige
  um **novo** conjunto congelado. Stubs servem apenas para validar
  o harness.

## Régua antes da execução

O piloto não autoriza merge se faltar CI/revisão independente ou
contagem real de tokens, ou se houver qualquer violação de
integridade/cegamento/seleção. Nos oito pares, exige pelo menos
duas vitórias discordantes a favor da v2 e zero derrotas discordantes
(falha = ausência de candidato ou falha em qualquer caso final).
Mediana de tempo e tokens da v2 não pode superar 1,25 × v1;
limite igual de rodadas, chamadas e tempo em ambos. Reportar
também casos aprovados, empates, regressões observadas, latência e
tokens por par. Oito pares são um piloto, não evidência estatística
de superioridade generalizável; ampliar e usar análise pareada
(McNemar exato e intervalos de confiança) para tal conclusão.
