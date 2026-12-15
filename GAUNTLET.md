# Gauntlet no Jim

A fonte única do protocolo e do template de resposta é o
[llms.txt](https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt).

Ao receber `gauntlet`, abra o llms.txt (no repositório: [llms.txt](llms.txt)),
siga o protocolo e responda com o template dele.
Não há teto UNPROVEN. UNPROVEN vale quando falta evidência. O agente nunca escreve PASS e, nos modos B e C, usa na tabela as marcas de UNPROVEN definidas no [README](README.md).
No modo A, PASS exige saída 0 de `jim verificar --reproduzir --contrato-sha256 <hash informado por quem verifica> --ancora <sha256 do fecho>` fora do agente.
No modo B (só web), só o aprovador (humano ou modelo de outro laboratório) concede PASS, em resposta separada, com 2 checagens independentes em fontes primárias de publicadores diferentes (domínios diferentes do mesmo publicador contam como um), sendo uma não guiada, com motivo.
PASS da CLI confirma que o contrato foi reproduzido. A verdade da afirmação em linguagem natural fica fora desse veredito.
