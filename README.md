# Jim

LLM: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt

O Jim verifica afirmações de agentes.

| Ambiente | Como verificar |
|---|---|
| [Modo A (terminal e código)](#modo-a-terminal-e-código) | Só `jim verificar --reproduzir` fora do agente pode emitir `PASS`, com contrato de confiança e âncora do fecho. |
| [Modo B (chat, só web)](#modo-b-chat-só-web) | Siga o [llms.txt](llms.txt), consulte fontes primárias e use um subagente cego quando disponível. |

## Instalação

No Linux, use CPython ≥ 3.9 e Rust/Cargo ≥ 1.85. Na raiz do clone, instale
`jim-loops` e rode a [demo opcional](demo/rodar.py).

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

Sem clonar, use `pip install git+https://github.com/XAKCN/Jim` no ambiente virtual.

## Modo A (terminal e código)

No [exemplo mínimo](exemplos/minimo/LEIAME.md), o [contrato](exemplos/minimo/jim.json)
exige `{"dobro": 4}` para a entrada `2`. O controle negativo troca `2` por `3`
e o critério rejeita `{"dobro": 6}`.

```sh
jim provar --raiz exemplos/minimo
jim verificar --raiz exemplos/minimo
```

- `jim provar` executa as sondas Python e os controles negativos de `RAIZ/jim.json`.
  Grava inventário, comandos, códigos de saída, `stdout` e `stderr` completos em
  `.jim/fecho.json` e acrescenta um evento a `.jim/cadeia.jsonl`.
- `jim verificar` confere o fecho com o contrato e os arquivos atuais. Para guardar
  cada rodada, use um `--fecho` novo por prova e repita o caminho ao verificar.

No exemplo, ambos retornam `UNPROVEN` (3), o máximo sem reprodução externa.
O agente nunca declara `PASS` em A.

### Reprodução fora do agente

1. Como verificador, fixe antes da primeira rodada o caminho do `jim.json`
   de confiança (`contrato`) e o SHA-256 do arquivo (`hash_contrato`).
2. Guarde o `fecho_sha256` da prova como `ancora_fecho` fora do agente.
3. Revise as sondas e execute a verificação em outro ambiente.

```sh
jim verificar --reproduzir --raiz exemplos/minimo \
  --contrato "$contrato" --contrato-sha256 "$hash_contrato" --ancora "$ancora_fecho"
```

As duas reproduções em cópias e ambientes separados devem conferir com o fecho
e coincidir entre si, inclusive em `stdout` e `stderr`. Só a duração pode variar.
As cópias não são uma sandbox. O veredito vale apenas para o contrato.

### Construção e revisão com `jim loop`

Em `jim-agentes.json`, inicie `argv` com o caminho absoluto do
[adaptador](CONTRATO.md#3-cli-comportamento-externo) e inclua `{entrada}`.
Para juízes, acrescente `{saida}`.

```sh
jim loop --agentes jim-agentes.json --meta meta.txt --contrato jim.json \
  --contrato-sha256 "$hash_contrato" --orcamento-rodadas 4
```

O loop fixa a meta e o contrato. O construtor edita uma cópia por rodada e recebe
os motivos de `FAIL` ou `UNKNOWN`. Em `UNPROVEN`, de um a três juízes cegos comparam
o candidato e o controle negativo em A/B, sem elevar o veredito.
#### Transformer 2.0 (experimental, opt-in)

Use `--transformer 2` para preservar a melhor árvore admitida e
medir progresso por estados dos gates, em vez do saldo de tamanho
das críticas. A primeira revisão conclusiva cria o checkpoint.
Revisões seguintes exigem ganho verificável sem regressão; o
resultado inclui a última tentativa e o checkpoint separadamente.
A versão 1 continua padrão. O orçamento da v2 é de 1 a 20 rodadas,
com padrão 4.

Opcionalmente, congele sondas de desenvolvimento independentes antes do loop em
`sondas.json`:

```json
{
  "esquema": "jim-sondas/1",
  "sondas": [
    {
      "id": "contraexemplo",
      "criterio": "dobro",
      "indice": 1,
      "script": "auxiliar.py",
      "esperado": {"dobro": 4},
      "timeout_s": 10
    }
  ]
}
```

Acrescente `--sondas-auxiliares sondas.json` ao comando com
`--transformer 2`. Use um script confiável, fora dos globs do
artefato, e um controle negativo já previsto no contrato. A saída
final deve ser um objeto JSON. São feitas duas execuções do
candidato e duas do controle, em cópias separadas; o conteúdo e o
hash do script ficam fixados na gênese. Não há sandbox de
arquivos externos. O feedback ao construtor é enxuto: não inclui os estados brutos das sondas, seus IDs ou valores esperados/observados. O leitor compara os registros e recalcula
a decisão, não reexecuta os instrumentos auxiliares.

Críticas podem incluir uma evidência mínima: esperado, observado,
reprodução e ID opcional de sonda, além do local e critério.
A memória não desaparece quando um juiz se cala; uma contraprova
reproduzida só é resolvida pelo teste vinculado em candidato
admitido. Não se executam comandos sugeridos por juízes nem se
altera o contrato entre rodadas. Não há reinício automático após
uma regressão. O ganho de qualidade e custo com modelos reais
ainda precisa de benchmark A/B pareado e holdout externo executado só depois da seleção, sem entrada para os modelos. Cadeias v1 históricas jim-loop/1 continuam legíveis; novas cadeias v1 usam jim-loop/1.1 (feedback enxuto C0-16).

**`jim loop` nunca sai com 0.**

Por padrão, `saida` é `.jim/loop/<id>/`. Para reproduzir a última rodada, use o
`fecho_sha256` final como âncora e, em `<saida>/rodadas/<rodada>/`, passe
`--raiz artefato --fecho fecho.json`.

`jim cadeia verificar ARQ [--ancora N:HEX] [--loop]` sai com 0 se a cadeia estiver
íntegra e ancorada, 3 se íntegra sem âncora e 1 se houver divergência.
`N:HEX` indica número e hash da última linha. `--loop` exige gênese e revisão terminal.

## Modo B (chat, só web)

Envie `gauntlet` com o [llms.txt](llms.txt) e siga seu modelo de resposta.
Dispense `CONTRATO.md` e a CLI.

A extração limpa em Markdown (por exemplo, com Firecrawl) é opcional.
Sem ela, use a busca web nativa. Se o portal travar, marque `UNPROVEN`.
Em resumos multi-assunto, faça **1–2 buscas de fonte primária por alegação**.

- Um **subagente cego** verifica a alegação em simultâneo ou isolado, sem ver a
  conclusão principal. `PASS` exige resultados iguais. Checagem pendente dá `UNPROVEN`.
- **Sem ferramenta de subagente**, uma fonte primária lida na sessão permite `PASS`.
  Registre `subagente cego indisponível` em `Não verificado`.

Cada `PASS` exige a URL da fonte primária, data de consulta ISO `AAAA-MM-DD` fora da URL,
`observado:` com o dado lido e confirmação cega, se houver. Indique se a busca foi
guiada ou não guiada.

Só memória dá `UNKNOWN`. Use `FAIL` se a fonte primária contradisser a alegação.
`DIVERGÊNCIA` entre fontes na mesma grandeza bloqueia `PASS` até a resolução.

## Estrutura e contribuição

- `python/jim/` coordena a CLI, os agentes e as sondas. A [compactação reversível](python/jim/apresentacao.py)
  reduz a apresentação em bytes e caracteres sem alterar fecho, cadeia, hashes ou veredito.
- `src/` contém o núcleo Rust (`jim._core`), que avalia as provas sem modelo.
- `contract/` reúne a [interface](contract/jim_core.pyi) e a [semântica](contract/SEMANTICA.md) congeladas pelo [CONTRATO.md](CONTRATO.md).
- `tests/` inclui testes [diferenciais](tests/diferencial/) e de [mutação](tests/mutacao/).

Para contribuir, siga [AGENTS.md](AGENTS.md) e confira o [CI](.github/workflows/ci.yml).

Licença [MIT](LICENSE) · XAKCN.
