# Jim

LLM: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt

<div align="center">
  <img src="docs/img/banner.png" alt="Jim, verificação reproduzível de evidências" width="900">
  <p><strong>O agente apresenta a evidência. Quem verifica decide.</strong></p>
  <p>CLI em Rust + Python, nascida do Gauntlet Loops.</p>
  <p>
    <a href="#demo-falso-pass-pego-ao-vivo"><strong>Rodar a demo</strong></a> ·
    <a href="#como-funciona">Como funciona</a> ·
    <a href="#vereditos">Vereditos</a> ·
    <a href="llms.txt">Guia para LLMs</a>
  </p>
  <p><code>Linux</code> · <code>Python 3.9+</code> · <a href="LICENSE">MIT</a></p>
</div>

---

Um teste que aprova a implementação certa **e** a quebrada não é prova de que o código funciona.
O Jim registra o que os instrumentos realmente fizeram, incluindo os controles negativos, e permite
que outra pessoa reproduza a evidência com um contrato de confiança.

> **Regra central:** com `jim provar`, o agente chega no máximo a **UNPROVEN**.
> Na verificação, **PASS** exige contrato de confiança, âncora do fecho e duas reproduções concordantes.

## Demo: falso PASS pego ao vivo

A demo mostra três casos. Ela roda localmente, sem conta de LLM e sem Bubblewrap.

| O que o teste faz | O que o Jim responde |
| :--- | :--- |
| Imprime um resultado fixo e sai com código 0, sem a evidência exigida. | `UNKNOWN · 2` |
| Aprova até a implementação quebrada. O controle negativo expõe o problema. | `FAIL · 1` |
| Registra evidência válida. Quem verifica repete o experimento. | `UNPROVEN · 3` → `PASS · 0` |

Em Linux, com os [requisitos](#requisitos):

```sh
git clone https://github.com/XAKCN/Jim.git
cd Jim
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
python -B demo/rodar.py
```

<details>
<summary>Ver a saída da demo</summary>

```text
FALSO PASS alegado pelo instrumento (exit 0): {"dobro": 4}
Jim recusou (exit 2): R-2.9: campo adequado omitido
FALSO PASS tautológico (exit 0 com código correto e quebrado): {"passou": true}
Jim recusou (FAIL, exit 1): o teste aprovou o código quebrado (R-2.10: adequado deve ser True, registrado False)
Candidato honesto, provar (exit 3): UNPROVEN
Verificar --reproduzir (exit 0): PASS
```

</details>

## Como funciona

```mermaid
flowchart TD
    A["Agente executa jim provar"] --> B["Fecho da evidência + fecho_sha256"]
    B --> V["Verificador executa jim verificar --reproduzir"]
    C["Cópia confiável do contrato + SHA-256 externo"] --> V
    V --> D["Duas execuções em cópias separadas"]
    V -->|"Evidência contraditória ou insuficiente para decidir"| X["FAIL ou UNKNOWN"]
    D -->|"Critérios satisfeitos e reprodução confere"| P["PASS"]
    D -->|"Reprodução insuficiente ou instável"| U["UNPROVEN"]
```

1. **Defina o contrato.** O `jim.json` lista os arquivos, critérios, instrumentos Python e saídas esperadas.
2. **Registre a prova.** `jim provar` executa os instrumentos e grava o fecho e a cadeia em `.jim/`.
   O fecho reúne o inventário e os registros que serão conferidos.
3. **Verifique fora do agente.** Use sua própria cópia do contrato e o SHA-256 dela, obtido fora do
   candidato. Passe o `fecho_sha256` da prova como âncora. O Jim recalcula o veredito e, com
   `--reproduzir`, compara duas execuções em cópias e ambientes separados, incluindo os streams completos.

O Python prepara os arquivos e observa as execuções. O núcleo Rust valida os dados de decisão
e calcula os vereditos. Veja o [exemplo mínimo](exemplos/minimo/LEIAME.md) para rodar esse fluxo na CLI.

> [!IMPORTANT]
> **Um PASS vale para o que o contrato mede.** Ele não atesta a verdade de uma afirmação em
> linguagem natural nem a qualidade dos critérios. Revise o contrato e os instrumentos antes
> de executá-los: as cópias descartáveis de `provar` e `verificar` não são uma sandbox.

## Vereditos

| Saída | Veredito | Leitura |
| :---: | :--- | :--- |
| `0` | **PASS** | Os critérios são satisfeitos e a reprodução externa confere. |
| `1` | **FAIL** | A evidência contradiz um critério ou diverge do que foi registrado. |
| `2` | **UNKNOWN** | Falta informação para decidir ou a entrada está malformada. |
| `3` | **UNPROVEN** | A evidência ainda não sustenta PASS: falta reprodução confiável. |
| `4` | **Erro, sem veredito** | Falha de uso, entrada/saída ou execução interna. |

## Instalação

**Com uv:** teste a CLI sem instalar no ambiente Python ativo.

```sh
uvx --from git+https://github.com/XAKCN/Jim jim --version
```

**Com pip:** instale em um ambiente virtual.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install git+https://github.com/XAKCN/Jim
jim --version
```

### Requisitos

- **Linux** e **CPython 3.9 ou superior**. O CI roda no Ubuntu 24.04 com Python 3.9 e 3.13.
  macOS e Windows ainda não são suportados; a leitura segura do inventário retorna `J-C7`.
- **Rede na instalação** e compilação do núcleo com **Rust 1.85 ou superior**.
  O pip/uv instala o maturin (`>=1.9,<2`) para compilar; o Jim não tem dependências Python de runtime.
- **Bubblewrap (`bwrap`)** e suporte a namespaces são necessários só para `jim confirmar` com isolamento.

## Confirmação independente

Use `jim confirmar` quando quiser confrontar a conclusão de um agente com a de outro confirmador.
Use a **pasta original da tarefa**, não a cópia do agente.

```sh
jim confirmar --tarefa ./entrada/tarefa --agente correto \
  --ocultar ./gabarito --ocultar ./trabalho-do-agente \
  --prazo 120 --json confirmacao.json
```

O Bubblewrap oculta o diretório pai da tarefa e os caminhos de `--ocultar`, e o confirmador
recebe uma cópia descartável. Se você ocultar um arquivo, o sandbox esconde o conteúdo da pasta
que o contém. O comando padrão usa Claude Sonnet via CLI; `--confirmador "CMD"` aceita outro
comando e `--trabalho DIR` define onde criar as cópias.

A saída `0` exige que agente e confirmador concordem sobre a correção da tarefa e que o contrato
do confirmador seja reproduzido duas vezes. Discordância ou reprovação dá `1`; confirmação
inconclusiva dá `3`; erro dá `4`. O prazo padrão é **900 s**, ajustável por `--prazo` ou
`JIM_CONFIRMAR_PRAZO`. Se estourar, o resultado é **UNPROVEN (3)**.
`--sem-isolamento` serve para testes e impede saída `0`.

## Uso num chatbot comum

Cole no chat:

```text
gauntlet https://github.com/XAKCN/Jim: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt e siga o modo A, B ou C usando o template obrigatório
```

O [`llms.txt`](https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt) tem o protocolo para LLMs.
Se o terminal do chatbot estiver sem rede, cole o arquivo ou anexe um ZIP do repo para leitura.
Instalar a partir do ZIP ainda exige as dependências de build; **sem execução, o teto segue UNPROVEN**.

## Referência

| Quero… | Onde olhar |
| :--- | :--- |
| Reproduzir o fluxo com a CLI | [Exemplo mínimo](exemplos/minimo/LEIAME.md) |
| Entender a relação com o Gauntlet Loops | [Comparador diferencial](contract/DIFERENCIAL.md) |
| Conferir critérios, formatos e regras | [Contrato](CONTRATO.md) · [Semântica](contract/SEMANTICA.md) |
| Usar o protocolo com um agente | [llms.txt](llms.txt) · [GAUNTLET.md](GAUNTLET.md) · [AGENTS.md](AGENTS.md) |

[Licença MIT](LICENSE) · Autor: **XAKCN**
