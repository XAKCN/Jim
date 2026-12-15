# Jim

LLM: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt

![Banner do Jim](docs/img/banner.png)

O loop obriga o agente a **provar**. Não há teto UNPROVEN no loop enquanto houver um teste novo e
viável para a lacuna. O agente registra a evidência com `jim provar`, cujo veredito máximo é `UNPROVEN`.
A regra do contrato é que, sem reprodução, o resultado é `UNPROVEN`, nunca PASS. O agente nunca declara PASS.
Só `jim verificar --reproduzir` com saída 0 fora do agente emite PASS, com contrato confiável e âncora do fecho.

## Quando usar e quando não usar

Use para exigir que uma afirmação de agente seja reproduzida fora dele, contra um contrato com
critérios, instrumentos Python e saídas esperadas.

Limites:

- PASS da CLI confirma que o contrato foi reproduzido. A verdade da afirmação em linguagem natural fica fora desse veredito.
- O isolamento do sistema de arquivos não é garantido além das pastas descartáveis. Caminhos absolutos fora delas continuam compartilhados.
- PASS da CLI só é confiável com instrumentos revisados por quem verifica.
- Só Linux. Em macOS e Windows o inventário recusa com `J-C7: abertura segura indisponível`.

## Instalação

```sh
uvx --from git+https://github.com/XAKCN/Jim jim --version
```

Imprime `jim 0.1.0`. Com pip, use um venv: o pip do sistema pode recusar com
`externally-managed-environment` (PEP 668).

```sh
python3 -m venv .venv && .venv/bin/pip install git+https://github.com/XAKCN/Jim
```

Num clone, `.venv/bin/pip install .` instala a partir da fonte local.

### Requisitos

- CPython ≥ 3.9, sem dependências de runtime.
- Linux (CI em ubuntu-24.04).
- A instalação compila o núcleo Rust a partir da fonte. Não há pacote publicado no PyPI.
- Rust ≥ 1.85.
- maturin ≥ 1.9, < 2, baixado por pip/uv. Para desenvolver, `pip install -r requirements.txt` instala só ele.
- uv é opcional, para usar `uvx`.

## Vereditos de `provar` e `verificar`

| Veredito | Saída | Significado |
|---|---|---|
| PASS | 0 | O gate aceita a evidência íntegra e a reprodução fora do agente confere. |
| FAIL | 1 | A evidência contradiz um critério ou há divergência. |
| UNKNOWN | 2 | Falta informação ou a entrada está malformada. |
| UNPROVEN | 3 | O gate aceitaria, mas falta reprodução ou ela não cobre o fecho. |
| (erro, sem veredito) | 4 | Erro de uso, de entrada, de I/O, função não implementada ou falha interna. |

`jim provar` sai no máximo com UNPROVEN.

## Exemplo mínimo

Na raiz de uma cópia confiável do repositório, com o Jim no PATH:

```sh
jim provar --raiz exemplos/minimo
# exit 3, UNPROVEN
hash_contrato=$(sha256sum exemplos/minimo/jim.json | cut -d' ' -f1)
ancora_fecho=$(sha256sum exemplos/minimo/.jim/fecho.json | cut -d' ' -f1)
jim verificar --raiz exemplos/minimo --contrato exemplos/minimo/jim.json --reproduzir \
  --contrato-sha256 "$hash_contrato" --ancora "$ancora_fecho"
# exit 0, PASS, só quando quem verifica roda fora do agente
```

O fecho e a cadeia ficam em `.jim/`, sob a raiz do candidato. Numa tarefa com várias rodadas,
passe um caminho diferente em `--fecho` a cada `jim provar` e reutilize esse caminho em
`jim verificar`. O caminho padrão é sobrescrito pela rodada seguinte; a cadeia guarda o hash,
não o arquivo. Detalhes em [exemplos/minimo/LEIAME.md](exemplos/minimo/LEIAME.md).

## Demo: falso PASS pego ao vivo

Em um clone, com o Jim instalado por pip no ambiente ativo (no venv acima, rode antes
`. .venv/bin/activate`):

```sh
python -B demo/rodar.py
```

```text
FALSO PASS alegado pelo instrumento (exit 0): {"dobro": 4}
Jim recusou (exit 2): R-2.9: campo adequado omitido
FALSO PASS tautológico (exit 0 com código correto e quebrado): {"passou": true}
Jim recusou (FAIL, exit 1): o teste aprovou o código quebrado (R-2.10: adequado deve ser True, registrado False)
Candidato honesto, provar (exit 3): UNPROVEN
Verificar --reproduzir (exit 0): PASS
```

1. Alegação sem prova: a sonda imprime um resultado fixo e o Jim sai UNKNOWN.
2. Teste tautológico: aprova até o código quebrado. O controle negativo expõe isso e sai FAIL.
3. Candidato honesto: `provar` dá UNPROVEN. A reprodução ilustra a saída 0 que quem verifica espera.

O exemplo mínimo troca o dado para demonstrar a rejeição de uma saída diferente de `esperado`.
A demo também exercita a detecção de código quebrado pelo controle negativo.

## Papéis e parada

- **Agente.** Busca PASS, verifica e usa o atrito para buscar controvérsias, melhorar a tarefa e o trabalho e provar de novo com `jim provar`. Não aprova; mudar o critério no loop não conta como PASS.
- **Juiz paralelo.** Fiscaliza, audita e refuta com as próprias evidências, crítica isolada e controle negativo. Gera atrito; não aprova. Se ausente, registre a lacuna.
- **Verificador.** Fixa o SHA-256 do contrato de confiança antes do ciclo 1. No modo A, roda `jim verificar --reproduzir` fora do agente com esse hash e a âncora e registra o veredito emitido pela CLI.
- **Avaliador.** Avalia o registro específico da reprodução. Se o registro mudar, avalie de novo, mesmo que ciclo, contrato e fecho sejam os mesmos.

No modo A, vincule a auditoria, o registro da reprodução e a avaliação a `(ciclo, hash do contrato, hash do fecho)`. O ciclo reúne os três registros. FAIL válido do critério prevalece no loop. Com avaliação desfavorável ou inconclusiva, volte às evidências. Novo fecho invalida os três registros.

Se o protocolo do Jim já estiver no contexto, `Rode gauntlet` é suficiente; caso contrário, informe o link.
Continue só se apontar o critério do contrato e um teste viável, ainda não feito, para essa lacuna. Confirmar o resultado também conta como evidência nova.

Impedimento: o ciclo para quando não houver como produzir evidência nova para uma lacuna do contrato. Exemplos: o instrumento não roda, falta um dado que ninguém consegue obter, ou a próxima rodada repete a evidência já testada. O primeiro FAIL do critério continua encerrando na hora. A rejeição esperada de uma versão quebrada pelo controle negativo não é esse FAIL.
Para decidir se vale continuar, aponte um teste viável, ainda não feito, que possa resolver uma lacuna do contrato. Se ele confirmar o resultado anterior, ainda assim é evidência nova. Sem esse teste, pare por impedimento.

Limite de paralelização: no máximo um agente, um juiz, um verificador e um avaliador ao mesmo tempo, até 4 papéis em paralelo. Trabalho extra só entra quando um desses terminar.

Papéis, sincronização e ciclos fazem parte do acompanhamento do trabalho. A CLI verifica a evidência e os hashes e emite o veredito independentemente desses registros.

## Ciclo e regra de PASS

```mermaid
flowchart TD
    C["Contrato (jim.json)"] --> P["jim provar<br/>agente; busca PASS"]
    P -->|UNPROVEN| V["jim verificar --reproduzir --contrato-sha256 HEX --ancora HEX<br/>quem verifica; fora do agente"]
    P -->|"FAIL ou UNKNOWN"| R["CLI: FAIL ou UNKNOWN"]
    V -->|duas reproduções idênticas| S["PASS da CLI"]
    V -->|evidência diverge ou contradiz| F["Veredito: FAIL"]
    V -->|falta informação ou entrada malformada| U["Veredito: UNKNOWN"]
    V -->|faltam condições para reproduzir ou as execuções diferem| N["Veredito: UNPROVEN"]
```

![Ilustração do loop de prova do Jim](docs/img/loop.png)

O núcleo Rust valida a evidência e decide cada veredito. A CLI combina os vereditos.
PASS em `verificar --reproduzir` exige `--contrato-sha256` e `--ancora`: o SHA-256 dos bytes do
contrato, obtido fora do candidato, e o `fecho_sha256` da prova. Exige também 2 reproduções
idênticas em cópias e ambientes separados, incluindo os streams completos. Sem isso, o máximo é
UNPROVEN.

## CI

- `testes`: CPython 3.9 e 3.13, núcleo Rust, suíte Python, comparador diferencial e demo.

## Relação com Gauntlet Loops

Jim é uma cópia enxuta, em Rust + Python, do Gauntlet Loops `v5-alpha` (repositório privado;
tag `v5-alpha`, commit `f761213`). Comparação de custo ou qualidade entre os dois: unproven.

## Uso num chatbot comum

Troque `<link do repositório>` pelo link do Jim e cole no chat:

```text
gauntlet <link do repositório>: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt e siga o modo A, B ou C usando o template obrigatório
```

O [llms.txt](https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt) traz os passos e o formato
da resposta. Para reproduzir fora do agente, use sua própria cópia confiável do contrato em
`--contrato`, o hash externo em `--contrato-sha256` e o `fecho_sha256` recebido em `--ancora`.

## Chatbot sem rede (Claude.ai, ChatGPT)

Sem rede no terminal, clone, `uvx`, `pip` e `curl` falham. Se o chatbot precisar dos arquivos,
cole o llms.txt ou anexe o zip do repositório. O zip serve só para leitura: instalar a partir
dele exige rede. No modo B (só web), a evidência é triagem, no máximo `UNPROVEN`. Registre a falta
de reprodução externa. Em B/C, o agente usa estas marcas de UNPROVEN na tabela de vereditos.

- `UNPROVEN (pronto)` = evidência forte na triagem, só falta reprodução externa.
- `UNPROVEN (falta prova)` = evidência insuficiente.

## Limites conhecidos

Cada critério e cada controle negativo rodam em cópias próprias, com pastas descartáveis
separadas para `TMPDIR`, `HOME`, `XDG_CACHE_HOME` e `XDG_CONFIG_HOME`. Se um critério altera
ou apaga um arquivo do inventário, o Jim guarda o primeiro inventário divergente para o núcleo
conferir. Uma alteração desfeita pelo próprio instrumento antes de terminar ainda pode passar
despercebida.

## Links

- [llms.txt](https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt): protocolo do gauntlet e template de resposta.
- [GAUNTLET.md](https://raw.githubusercontent.com/XAKCN/Jim/main/GAUNTLET.md): atalho para o protocolo.
- [Exemplo mínimo](https://raw.githubusercontent.com/XAKCN/Jim/main/exemplos/minimo/LEIAME.md): primeiro uso da CLI.
- [AGENTS.md](https://raw.githubusercontent.com/XAKCN/Jim/main/AGENTS.md): instruções para agentes de código.
- [CONTRATO.md](https://raw.githubusercontent.com/XAKCN/Jim/main/CONTRATO.md) e [contract/SEMANTICA.md](https://raw.githubusercontent.com/XAKCN/Jim/main/contract/SEMANTICA.md): semântica, formatos e CLI.
- Licença [MIT](https://raw.githubusercontent.com/XAKCN/Jim/main/LICENSE). Autor: XAKCN.
