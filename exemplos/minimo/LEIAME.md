# Exemplo mínimo

[Instale o Jim](../../README.md#instalação) e rode na raiz de uma cópia confiável do repositório.

| Comando | Código | Veredito |
|---|---|---|
| `jim provar --raiz exemplos/minimo` | 3 | UNPROVEN |
| `jim verificar --raiz exemplos/minimo --contrato exemplos/minimo/jim.json` | 3 | UNPROVEN |
| `jim verificar --raiz exemplos/minimo --contrato exemplos/minimo/jim.json --reproduzir` | 0 | PASS |

A última linha só vale quando quem verifica a roda fora do agente. Para um candidato recebido,
aponte `--raiz` para a cópia dele e `--contrato` para o `jim.json` da sua cópia confiável.
O fecho e a cadeia ficam em `.jim/`, sob a raiz do candidato.
