# Agentes no Jim

O loop obriga o agente a **PROVAR**. Registre a evidência com `jim provar`. Não há teto UNPROVEN: UNPROVEN vale quando as evidências forem
insuficientes; nunca declare PASS. PASS só vale com reprodução fora
do agente e saída 0 de `jim verificar --contrato CONFIANCA/jim.json --reproduzir --contrato-sha256 HEX --ancora HEX`.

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
