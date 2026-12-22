# Jim

LLM: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt

O Jim verifica afirmações de agentes em dois modos.

| Ambiente | Como verificar |
|---|---|
| [Modo A (terminal e código)](#modo-a-terminal-e-código) | Só `jim verificar --reproduzir` fora do agente pode emitir `PASS`, com contrato de confiança e âncora do fecho. |
| [Modo B (chat, só web)](#modo-b-chat-só-web) | Consulte fontes primárias e siga o [llms.txt](llms.txt). Use um subagente cego quando disponível. |

## Instalação

<img src="docs/img/banner.png" alt="Jim confere uma lista de critérios" width="220" align="right">

Para a CLI no Linux, use CPython ≥ 3.9 e Rust/Cargo ≥ 1.85. O pip usa
`maturin>=1.9,<2` na compilação. `jim-loops` não tem dependências Python de execução.

Na raiz do clone, instale a CLI e rode a [demo opcional](demo/rodar.py).

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install .
jim --version  # jim 0.1.0
jim --help
python3 -B demo/rodar.py
```

A demo rejeita uma saída fixa e um teste que aceita código quebrado.
Depois reproduz a execução correta.

Sem clonar, use `pip install git+https://github.com/XAKCN/Jim` no ambiente virtual
ou `uvx --from git+https://github.com/XAKCN/Jim jim --version` para uma execução avulsa.

## Modo A (terminal e código)

No [exemplo mínimo](exemplos/minimo/LEIAME.md), o [contrato](exemplos/minimo/jim.json)
exige `{"dobro": 4}` para a entrada `2`. O controle negativo troca `2` por `3`
e o critério rejeita `{"dobro": 6}`.

```sh
jim provar --raiz exemplos/minimo
jim verificar --raiz exemplos/minimo
```

Ambos retornam `UNPROVEN` (3) no exemplo, o máximo sem reprodução externa.

- `jim provar` executa as sondas Python e os controles de `RAIZ/jim.json`.
  Grava inventário, comandos, códigos de saída, `stdout` e `stderr` completos em
  `.jim/fecho.json` e acrescenta um evento a `.jim/cadeia.jsonl`.
- `jim verificar` confere o fecho, o contrato e os arquivos atuais. Para preservar
  as rodadas, use um `--fecho` novo em cada prova e o mesmo caminho na verificação.

### Reprodução fora do agente

Como verificador, fixe o SHA-256 (`hash_contrato`) do seu `jim.json` de confiança
(`contrato`) antes da primeira rodada. Guarde o `fecho_sha256` da prova como
`ancora_fecho` fora do agente. Em outro ambiente, revise as sondas e reproduza a prova.

```sh
jim verificar --reproduzir --raiz exemplos/minimo \
  --contrato "$contrato" --contrato-sha256 "$hash_contrato" --ancora "$ancora_fecho"
```

As duas reproduções em cópias e ambientes separados devem conferir com o fecho
e coincidir entre si, inclusive em `stdout` e `stderr`. Só a duração pode variar.
As cópias não são uma sandbox. A CLI não identifica o operador.

Em A, o agente nunca declara `PASS`. O veredito vale apenas para o contrato.
`provar` e `verificar` usam os códigos 0 (`PASS`, só na reprodução externa),
1 (`FAIL`), 2 (`UNKNOWN`), 3 (`UNPROVEN`) e 4 (erro sem veredito).

### Construção e revisão com `jim loop`

```sh
jim loop --agentes jim-agentes.json --meta meta.txt --contrato jim.json \
  --contrato-sha256 "$hash_contrato" --orcamento-rodadas 4
```

<img src="docs/img/loop.png" alt="Ciclo de prova do Jim" width="128" align="right">

O loop fixa meta e contrato. O construtor edita uma cópia por rodada. Se a prova
der `FAIL` ou `UNKNOWN`, recebe os motivos. Em `UNPROVEN`, de um a três juízes cegos
comparam o candidato e o controle negativo em A/B, sem elevar o veredito.
O loop nunca sai com 0. Até `jim loop --help` sai com 4.

<details>
<summary>Exemplo de <code>jim-agentes.json</code></summary>

O `argv` começa com o caminho absoluto do [adaptador](CONTRATO.md#3-cli-comportamento-externo)
e exige `{entrada}`. Para o juiz, inclua também `{saida}` e abra uma sessão nova.

```json
{
  "esquema": "jim-agentes/1",
  "construtor": {"perfil": "autor", "argv": ["/opt/jim/autor", "{entrada}"], "prazo_s": 900},
  "juizes": [
    {"perfil": "revisor", "papel": "cético", "prazo_s": 300,
     "argv": ["/opt/jim/revisor", "{entrada}", "{saida}"]}
  ]
}
```

</details>

Dentro da raiz, `--saida` deve ficar em `.jim/` (padrão `.jim/loop/<id>/`).
Para reproduzir, use o `fecho_sha256` do JSON final como âncora. Em
`<saida>/rodadas/<rodada>/`, passe `--raiz artefato` e `--fecho fecho.json`.

`jim cadeia verificar ARQ [--ancora N:HEX] [--loop]` retorna 0 se a cadeia estiver
íntegra e ancorada, 3 se íntegra sem âncora e 1 se houver divergência.
`N:HEX` indica número e hash da última linha. `--loop` exige gênese e revisão terminal.

## Modo B (chat, só web)

Envie `gauntlet` com o [llms.txt](llms.txt) e siga o modelo de resposta do arquivo.
Dispense `CONTRATO.md` e a CLI.

Prefira extração limpa em Markdown (como a do Firecrawl) quando disponível.
Sem ela, use a busca web nativa. Em resumos multi-assunto, faça
**1–2 buscas de fonte primária por alegação**. Se o portal travar, marque `UNPROVEN`.

- **Com ferramenta de subagente**, um **subagente cego** verifica a alegação por conta
  própria, em simultâneo ou isolado, sem ver a conclusão principal. `PASS` exige
  resultados iguais. Checagem pendente dá `UNPROVEN`.
- **Sem ferramenta de subagente**, uma fonte primária lida na sessão permite `PASS`.
  Registre `subagente cego indisponível` em `Não verificado`.

Cada `PASS` exige a URL da fonte primária, a data de consulta ISO `AAAA-MM-DD` fora da URL,
`observado:` com o dado lido e confirmação cega, se houver. Indique se a busca foi
guiada ou não guiada. Só memória dá `UNKNOWN`. Se a fonte primária contradiz a alegação,
use `FAIL`. `DIVERGÊNCIA` entre fontes na mesma grandeza bloqueia `PASS` até a resolução.

## Economia de tokens (PR #40)

A compactação reversível em [python/jim/apresentacao.py](python/jim/apresentacao.py)
exige redução em bytes e caracteres. Preserva fecho, cadeia, hashes e veredito.

- `jim.agentes.apresentar_construtor(entrada)` preserva `entrada.json` e pode
  compactar `contrato.json` e `criticas.json` sem alterar os arquivos.
- `jim.agentes.apresentar_lados(entrada)` pode agrupar arquivos idênticos em
  `comum a A e B`. Envie os lados como dados com a régua original.
  `jim.agentes.expandir_lados(dados)` recupera os bytes dos dois lados.
- Com dois ou mais critérios em `FAIL` ou `UNKNOWN`, `jim provar` pode usar linhas JSON
  no `stderr`. `jim.cli.expandir_resumo(texto)` restaura o resumo original.
- `jim verificar` mantém o JSON canônico integral no `stdout`. A partir de dois critérios
  em `FAIL` ou `UNKNOWN`, `jim.cli.apresentar_verificacao(resultado, original)` pode
  agrupar `gate.criterios` para adaptadores. Se a expansão alterar a linha canônica,
  a função devolve os bytes originais.

Após `json.loads`, `jim.apresentacao.expandir_campo(valor, ("gate", "criterios"))`
desfaz a tabela de `comuns`, `colunas` e `linhas`. No construtor, use `("criterios",)`
ou `("criticas",)`.

## Estrutura e contribuição

- `python/jim/` coordena a CLI, os agentes e as sondas.
- `src/` implementa o núcleo Rust (`jim._core`), que avalia critérios, fechos, reproduções e cadeias sem modelo.
- `contract/` reúne a [interface](contract/jim_core.pyi) e a [semântica](contract/SEMANTICA.md) congeladas pelo [CONTRATO.md](CONTRATO.md).
- `tests/` inclui testes diferenciais (`tests/diferencial/`) e de mutação (`tests/mutacao/`).

Siga [AGENTS.md](AGENTS.md). O [CI](.github/workflows/ci.yml) roda os testes Rust,
a suíte Python em 3.9 e 3.13, o comparador diferencial e a demo.

Licença [MIT](LICENSE) · XAKCN.
