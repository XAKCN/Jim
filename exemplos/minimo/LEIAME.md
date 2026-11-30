# Exemplo mínimo

[Instale o Jim](../../README.md#instalação) e rode na raiz de uma cópia confiável do repositório.

| Comando | Código | Veredito |
|---|---|---|
| `jim provar --raiz exemplos/minimo` | 3 | UNPROVEN |
| `jim verificar --raiz exemplos/minimo --contrato exemplos/minimo/jim.json` | 3 | UNPROVEN |
| `jim verificar --raiz exemplos/minimo --reproduzir` | 3 | UNPROVEN |
| `jim verificar --raiz exemplos/minimo --contrato exemplos/minimo/jim.json --reproduzir --contrato-sha256 "$hash_contrato" --ancora "$ancora_fecho"` | 0 | PASS |

A última linha só vale quando quem verifica a roda fora do agente. Defina `hash_contrato` com o
SHA-256 dos bytes do seu `jim.json` confiável (primeira coluna de `sha256sum exemplos/minimo/jim.json`)
e `ancora_fecho` com o `fecho_sha256` informado pela prova. Para um candidato recebido, aponte
`--raiz` para a cópia dele e `--contrato` para o seu `jim.json` confiável.
O fecho e a cadeia ficam em `.jim/`, sob a raiz do candidato.
