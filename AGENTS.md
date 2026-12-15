# Agentes no Jim

O loop obriga o agente a **PROVAR**. Registre a evidência com `jim provar`, cujo veredito máximo é `UNPROVEN`.
Não há teto UNPROVEN no loop enquanto houver um teste novo e viável para a lacuna.
A regra do contrato é que, sem reprodução, o resultado é `UNPROVEN`, nunca PASS. Mesmo que veja saída 0, nunca declare PASS.
Só vale a saída 0 de `jim verificar --contrato CONFIANCA/jim.json --reproduzir --contrato-sha256 HEX --ancora HEX` fora do agente.
No modo B, a evidência web é triagem, no máximo `UNPROVEN`. Registre a falta de reprodução externa.

## Gauntlet

Ao receber `gauntlet`, abra [llms.txt](llms.txt) e responda com o template dele. Comece pela
linha 1 (`gauntlet armado: modo <A|B|C>; sem teto`, com a letra do modo), mesmo que o pedido
fixe outro formato. Esse formato vai depois, sob `Anexo (formato pedido):`. Sem `gauntlet` no
pedido, o template não se aplica.

## Código

- Leia [CONTRATO.md](CONTRATO.md) e os arquivos congelados em `contract/`.
- O Python prepara arquivos e observa subprocessos. O núcleo Rust valida os dados de decisão e
  decide o veredito. Leia esses dados com `_core.json_estrito` e preserve os streams completos.
- Com o Jim instalado, rode `PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -v`.
  O CI compara os casos versionados com o núcleo instalado.
- Mantenha fechos e cadeias locais em `.jim/`, fora do Git.
