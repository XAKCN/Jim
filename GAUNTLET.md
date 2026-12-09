# Gauntlet no Jim

A fonte única do protocolo e do template de resposta é o
[llms.txt](https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt).

Ao receber `gauntlet`, abra o llms.txt (no repositório: [llms.txt](llms.txt)),
siga o protocolo e responda com o template dele.
Não há teto UNPROVEN. UNPROVEN vale quando as evidências forem insuficientes. O agente nunca escreve PASS. PASS só sai da CLI com `jim verificar --reproduzir --contrato-sha256 <hash informado por quem verifica> --ancora <sha256 do fecho>`.
PASS confirma que o contrato foi reproduzido. A verdade da afirmação em linguagem natural fica fora desse veredito.
## Confirmação independente

Quem verifica pode rodar `jim confirmar --tarefa DIR --agente correto --json SAIDA` na tarefa original. A saída 0 exige concordância com o confirmador isolado e duas reproduções do contrato dele. UNPROVEN vale quando as evidências forem insuficientes.
