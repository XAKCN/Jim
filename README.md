# Jim

LLM: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt

![Banner do Jim](docs/img/banner.png)

O Jim é uma CLI para registrar evidências e verificar se elas se reproduzem. Nasceu do
Gauntlet Loops, um protocolo de refutação para respostas de LLMs, e leva esse processo para
uma verificação executável.

- **O agente registra a evidência** com `jim provar`. Ele pode reportar no máximo **UNPROVEN**,
  mesmo que um instrumento retorne 0.
- **Quem verifica decide fora do agente** com `jim verificar --reproduzir`. Um **PASS** exige
  contrato de confiança, âncora do fecho e duas reproduções idênticas.

**PASS vale para o que o contrato mede.** Não atesta, por si só, a verdade de uma afirmação
em linguagem natural nem a qualidade do próprio contrato.

[Rodar a demo](#demo-falso-pass-pego-ao-vivo) · [Ver a instalação](#instalação) · [Usar num chatbot](#uso-num-chatbot-comum)

## Vereditos

| Veredito | Código de saída | Significado |
|---|---|---|
| PASS | 0 | O gate passa sobre evidência íntegra e a reprodução fora do agente confere. |
| FAIL | 1 | A evidência contradiz o critério ou algo diverge. |
| UNKNOWN | 2 | Falta informação ou a entrada está malformada. |
| UNPROVEN | 3 | O gate passaria, mas a reprodução falta ou não cobre o fecho. |
| (erro, sem veredito) | 4 | Erro de uso, entrada ou I/O, função não implementada ou falha interna. |

## Instalação

Para checar a versão sem instalar o Jim no ambiente ativo, use `uvx`. Veja antes os
[requisitos](#requisitos).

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
- `jim confirmar` com isolamento requer Bubblewrap (`bwrap`) e suporte aos namespaces no Linux.
  A demo abaixo usa `provar` e `verificar`, sem depender de `bwrap`.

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
Quem verifica usa uma cópia confiável do contrato, fornece o SHA-256 dos seus bytes e
informa a âncora do fecho (`fecho_sha256`). O contrato e seu hash de confiança não devem
vir do candidato.

### Limites da verificação

As cópias descartáveis usadas por `provar` e `verificar` não são uma sandbox. Caminhos
absolutos fora delas continuam compartilhados. Revise os instrumentos antes de executá-los
e confira se os critérios medem o que você quer provar. O isolamento com `bwrap` descrito
abaixo é específico de `jim confirmar`.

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

A demo roda localmente, sem conta de LLM. Em Linux, na raiz do clone:

```sh
git clone https://github.com/XAKCN/Jim.git
cd Jim
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
python -B demo/rodar.py
```

Se o Jim já estiver instalado no ambiente ativo, rode só o último comando na raiz do clone.

```text
FALSO PASS alegado pelo instrumento (exit 0): {"dobro": 4}
Jim recusou (exit 2): R-2.9: campo adequado omitido
FALSO PASS tautológico (exit 0 com código correto e quebrado): {"passou": true}
Jim recusou (FAIL, exit 1): o teste aprovou o código quebrado (R-2.10: adequado deve ser True, registrado False)
Candidato honesto, provar (exit 3): UNPROVEN
Verificar --reproduzir (exit 0): PASS
```

1. **UNKNOWN (2):** a sonda imprime um resultado fixo, mas falta a evidência exigida.
2. **FAIL (1):** o teste tautológico também aprova o código quebrado; o controle negativo expõe isso.
3. **UNPROVEN (3) → PASS (0):** o candidato honesto registra a evidência. Só a verificação com
   reprodução chega a PASS no exemplo.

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
