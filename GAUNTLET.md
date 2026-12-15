# Gauntlet no Jim

A fonte única do protocolo e do template de resposta é o
[llms.txt](https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt).

Ao receber `gauntlet`, abra o llms.txt (no repositório: [llms.txt](llms.txt)),
siga o protocolo e responda com o template dele.
Não há teto UNPROVEN no loop enquanto houver um teste novo e viável para a lacuna. `jim provar` sai no máximo com `UNPROVEN`.
A regra do contrato é que, sem reprodução, o resultado é `UNPROVEN`, nunca PASS. O agente nunca escreve PASS.
Só `jim verificar --reproduzir --contrato-sha256 HEX --ancora HEX` com saída 0 fora do agente emite PASS. O veredito confirma a reprodução do contrato. A verdade da afirmação em linguagem natural fica fora desse veredito.
No modo B (só web), as checagens são triagem, no máximo `UNPROVEN`. Registre a falta de reprodução externa. Em B/C, use as marcas da tabela definidas no [README](README.md).
