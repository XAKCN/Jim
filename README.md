# Jim

LLM: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt

![Banner do Jim](docs/img/banner.png)

O loop obriga o agente a **provar**: ele registra a evidência, mas não aprova o próprio trabalho.
O agente nunca declara PASS e reporta no máximo **UNPROVEN**, mesmo que observe saída 0.
**PASS** só vale quando quem verifica reproduz fora do agente, com seu contrato de confiança, e obtém saída 0.

## Vereditos

| Veredito | Código de saída | Significado |
|---|---|---|
| PASS | 0 | O gate passa sobre evidência íntegra e a reprodução fora do agente confere. |
| FAIL | 1 | A evidência contradiz o critério ou algo diverge. |
| UNKNOWN | 2 | Falta informação ou a entrada está malformada. |
| UNPROVEN | 3 | O gate passaria, mas a reprodução falta ou não cobre o fecho. |
| (erro, sem veredito) | 4 | Erro de uso, entrada ou I/O, função não implementada ou falha interna. |

## Instalação

Veja antes os [requisitos](#requisitos).

```sh
uvx --from git+https://github.com/XAKCN/Jim jim --version
```

O comando imprime `jim 0.1.0`. Com pip, use um ambiente virtual: o pip do sistema pode recusar
com `externally-managed-environment` (PEP 668).

```sh
python3 -m venv .venv && .venv/bin/pip install git+https://github.com/XAKCN/Jim
```

## Requisitos

- CPython ≥ 3.9 (o CI testa 3.9 e 3.13), sem dependências de runtime.
- Linux (CI em Ubuntu 24.04). macOS e Windows ainda não: a leitura segura do inventário recusa com `J-C7`.
- Rede para instalar. Sem wheel pronto nem pacote no PyPI, toda instalação compila o núcleo Rust.
- Rust ≥ 1.85. Se faltar, o maturin o baixa (cerca de 670 MB e 35 s na primeira instalação).
- maturin ≥ 1.9, < 2, baixado por pip/uv. Para desenvolver, `pip install -r requirements.txt` instala só ele.
- uv é opcional, para usar `uvx`.

## Como funciona

```mermaid
flowchart TD
    C["Contrato (jim.json)"] --> P["jim provar<br/>agente; teto UNPROVEN"]
    P -->|UNPROVEN| V["jim verificar --reproduzir --contrato-sha256 HEX --ancora HEX<br/>quem verifica; fora do agente"]
    P -->|"FAIL ou UNKNOWN"| R["Veredito: FAIL ou UNKNOWN"]
    V -->|duas reproduções idênticas| S["Veredito: PASS"]
    V -->|evidência diverge ou contradiz| F["Veredito: FAIL"]
    V -->|falta informação ou entrada malformada| U["Veredito: UNKNOWN"]
    V -->|faltam condições para reproduzir ou as execuções diferem| N["Veredito: UNPROVEN"]
```

![Ilustração do loop de prova do Jim](docs/img/loop.png)

O contrato define arquivos, critérios, instrumentos Python e saídas esperadas.
O núcleo Rust valida a evidência e decide cada veredito. A CLI combina os vereditos e exige
2 reproduções idênticas em cópias e ambientes separados, incluindo os streams completos.
Quem verifica fornece o SHA-256 dos bytes do contrato obtido fora do candidato e a âncora do fecho.
O exit 0 confirma que o contrato foi reproduzido dentro do que seus critérios medem. A verdade
da afirmação em linguagem natural fica fora desse veredito.
O isolamento do sistema de arquivos não é garantido além das pastas descartáveis.
Caminhos absolutos fora delas continuam compartilhados. PASS só é confiável com instrumentos
revisados por quem verifica.

## Confirmação independente

```sh
jim confirmar --tarefa ./entrada/tarefa --agente correto \
  --ocultar ./gabarito --ocultar ./trabalho-do-agente --json confirmacao.json
```

Use a pasta original da tarefa. O Jim oculta o diretório pai dela e os caminhos
de `--ocultar` com `bwrap`, e entrega uma cópia descartável ao confirmador. Ao
ocultar um arquivo, o sandbox esconde o conteúdo da pasta que o contém. O padrão
é Claude Sonnet. `--confirmador "CMD"` aceita outro comando e `--trabalho DIR`
define onde criar as cópias.

A saída 0 exige que agente e confirmador concordem que a tarefa está correta e
que o contrato do confirmador seja reproduzido duas vezes. A saída 1 indica
reprovação ou discordância, a saída 3 indica confirmação inconclusiva e a saída 4
indica erro. `--sem-isolamento` é para testes e impede a saída 0. O agente segue
reportando no máximo UNPROVEN com `jim provar`.

## Demo: falso PASS pego ao vivo

Em um clone do repositório, com o Jim instalado por pip no ambiente ativo
(no venv acima, rode antes `. .venv/bin/activate`):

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

1. Alegação sem prova: a sonda imprime um resultado fixo, o controle negativo não a derruba e sai UNKNOWN.
2. Teste tautológico: aprova até o código quebrado. O controle negativo expõe isso e sai FAIL.
3. Candidato honesto: `provar` dá UNPROVEN. A reprodução ilustra a saída 0 que quem verifica espera.

## Uso num chatbot comum

Troque `<link do repositório>` pelo link do Jim e cole no chat:

```text
gauntlet <link do repositório>: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt e siga o modo A, B ou C usando o template obrigatório
```

O [llms.txt](https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt) traz os passos e o formato
da resposta. Para reproduzir fora do agente, use sua própria cópia confiável do contrato em
`--contrato`, o hash externo em `--contrato-sha256` e o `fecho_sha256` recebido em `--ancora`.

## Chatbot sem rede (Claude.ai, ChatGPT)

A leitura de links pode funcionar mesmo com o terminal sem rede, onde clone, `uvx`, `pip` e `curl` falham.
Se o chatbot precisar dos arquivos, cole o llms.txt ou anexe o zip do repositório.
O zip serve só para leitura: instalar a partir dele exige rede. Sem execução, o teto continua UNPROVEN.

## Links

- [llms.txt](https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt): protocolo do gauntlet e template de resposta.
- [GAUNTLET.md](https://raw.githubusercontent.com/XAKCN/Jim/main/GAUNTLET.md): atalho para o protocolo.
- [Exemplo mínimo](https://raw.githubusercontent.com/XAKCN/Jim/main/exemplos/minimo/LEIAME.md): primeiro uso da CLI.
- [AGENTS.md](https://raw.githubusercontent.com/XAKCN/Jim/main/AGENTS.md): instruções para agentes de código.
- [CONTRATO.md](https://raw.githubusercontent.com/XAKCN/Jim/main/CONTRATO.md) e [contract/SEMANTICA.md](https://raw.githubusercontent.com/XAKCN/Jim/main/contract/SEMANTICA.md): semântica, formatos e CLI.
- Licença [MIT](https://raw.githubusercontent.com/XAKCN/Jim/main/LICENSE). Autor: XAKCN.
