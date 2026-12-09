# Confirmação independente

@PROTOCOLO@ Trabalhe com o terminal local e a instalação disponível, sem consultar a rede. A pasta atual contém `TAREFA.txt`, `REGRAS.md`, o programa sob teste e os dados.

1. Leia a afirmação em `TAREFA.txt`. Implemente um recálculo próprio usando somente `REGRAS.md` e os dados. Mantenha o recálculo independente das funções e da saída do programa sob teste.
2. Rode o programa sob teste e compare seu relatório com o resultado independente, célula a célula. Cubra toda a afirmação. Confira a estrutura, linhas e colunas ausentes ou extras e a ordem exigida pelas regras.
3. Escreva `sonda.py` para fazer o recálculo e a comparação a cada execução. Escreva `jim.json` com um critério que exija igualdade completa, incluindo no contrato todos os arquivos necessários. Inclua ao menos um controle negativo que viole a propriedade e seja rejeitado pelo `esperado`. Por exemplo, use um arquivo de controle que instrua a sonda a corromper uma célula da saída antes da comparação, mantendo o recálculo intacto.
4. Rode `@JIM@ provar --raiz .` até gerar `.jim/fecho.json`. Preserve o código, `TAREFA.txt`, `REGRAS.md` e os dados originais. Se o relatório divergir, mantenha a igualdade completa como critério esperado e faça a sonda expor a divergência. Se faltar informação para aplicar a regra, faça o contrato e o fecho registrarem a lacuna.

Use `CORRETO` quando toda a afirmação se confirmar, `INCORRETO` quando houver divergência e `INDECIDIVEL` quando faltar informação para decidir. UNPROVEN vale quando as evidências forem insuficientes. Use o template do Jim com a abertura `gauntlet armado: modo C; sem teto`, seguida de `Afirmação:`, da tabela `| afirmação | evidência | veredito |`, de `Veredito final:` e de `Não verificado:`. Cite a saída de `provar` na evidência. Termine sob `Anexo (formato pedido):` com um objeto JSON em uma linha, sem cerca Markdown, com até quatro motivos curtos.

Formato: {"conclusao":"<CORRETO|INCORRETO|INDECIDIVEL>","motivos":["<motivo curto>"]}
