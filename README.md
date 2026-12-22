# Jim

LLM: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt

![Banner do Jim](docs/img/banner.png)

O Jim exige reprodução externa de afirmações de agentes, com critérios, instrumentos Python
e saídas esperadas. Três artigos deram origem ao protocolo.

- [Gauntlet Loop](https://somethingbig.ai/gauntlet-loop)
- [Use Your Subagents as Judges](https://somethingbig.ai/use-your-subagents-as-judges)
- [Make Your Work AI-Legible](https://somethingbig.ai/make-your-work-ai-legible)

O `jim loop` coordena construtor e juízes cegos. A cadeia Rust vincula rodadas, fechos e
revisões. O gate e a verificação conferem evidências e controles negativos. Testes diferenciais
conferem a semântica e testes de mutação exercitam a suíte. O [CONTRATO.md](CONTRATO.md) define
escopo, CLI e vereditos.

## Construção e revisão com `jim loop`

```sh
jim loop --agentes jim-agentes.json --meta meta.txt --contrato jim.json \
  --contrato-sha256 "$hash_contrato" --orcamento-rodadas 4
```

Exemplo de `jim-agentes.json` com sessões novas para Codex, Claude e agy.

```json
{
  "esquema":"jim-agentes/1",
  "construtor":{"perfil":"codex","argv":["/opt/jim/codex","{entrada}"],"env":["HOME","PATH"],"prazo_s":900},
  "juizes":[
    {"perfil":"claude","papel":"cético","argv":["/opt/jim/claude","{entrada}","{saida}"],"env":["HOME","PATH"],"prazo_s":300},
    {"perfil":"agy","papel":"auditor","argv":["/opt/jim/agy","{entrada}","{saida}"],"env":["HOME","PATH"],"prazo_s":300}
  ]
}
```

O `argv` exige `{entrada}` e, para o juiz, `{saida}`. `env` repassa variáveis por nome. O juiz
roda em processo novo com `HOME` privado por padrão. Se `env` incluir `HOME`, abra sessão
nova no adaptador. Caminhos externos às cópias seguem acessíveis. [Contrato do adaptador](CONTRATO.md#3-cli-comportamento-externo) e [limites do loop](CONTRATO.md#8-emendas).

No adaptador Python, `jim.agentes.apresentar_construtor(entrada)` lê os documentos
para o modelo. Para o juiz, envie `apresentar_lados(entrada)` como dados com a régua
original. Cada lado inclui os arquivos em `comum a A e B`. Use `expandir_lados`
para recuperar os bytes.

Com várias falhas, `jim provar` pode resumir o stderr em linhas JSON. Use
`jim.cli.expandir_resumo(texto)` para recuperar o resumo original. `jim verificar`
emite a `Verificacao` integral em JSON canônico no stdout.

Adaptadores podem chamar `jim.cli.apresentar_verificacao(resultado, original)` com
o objeto de verificação e os bytes da linha canônica. A função devolve os bytes
originais se a tabela não reduzir o tamanho ou se a reconstrução alterar a linha.
Após `json.loads`, use `jim.apresentacao.expandir_campo(valor, ("gate", "criterios"))`
para recuperar o mapa integral. A mesma função expande os campos `criterios` e
`criticas` do construtor. Cada linha contém as células das `colunas` na ordem,
pulando os campos em `comuns`.

A cadeia e os fechos ficam em `--saida` ou `.jim/loop/<id>`. Dentro da raiz, `--saida` deve
ficar em `.jim/`. Use `jim cadeia verificar ARQ --loop` para exigir uma cadeia de loop completa.

`jim loop` sai só com 1 (FAIL), 2 (UNKNOWN), 3 (UNPROVEN) ou 4 (erro ou ajuda), nunca com 0.
Para a reprodução externa, fora do agente, use `saida`, `rodada` (N) e `fecho_sha256` da linha JSON final.

```sh
jim verificar --raiz <saida>/rodadas/<N>/artefato --contrato <contrato de confiança> \
  --contrato-sha256 HEX --fecho <saida>/rodadas/<N>/fecho.json --ancora <fecho_sha256> --reproduzir
```

## Instalação

```sh
uvx --from git+https://github.com/XAKCN/Jim jim --version
```

Imprime `jim 0.1.0`. Use pip num venv (PEP 668).

```sh
python3 -m venv .venv && .venv/bin/pip install git+https://github.com/XAKCN/Jim
```

Para instalar do clone, use `.venv/bin/pip install .`.

### Requisitos

- Linux e CPython ≥ 3.9, sem dependências de runtime. Em macOS e Windows, o inventário recusa com `J-C7: abertura segura indisponível`.
- Rust ≥ 1.85 e maturin ≥ 1.9, < 2 para compilar da fonte. Para desenvolver, `pip install -r requirements.txt` instala o maturin.
- uv é opcional, para usar `uvx`. O Jim é distribuído pelo GitHub.

## Exemplos

O [exemplo mínimo](exemplos/minimo/LEIAME.md) mostra como produzir um fecho e reproduzi-lo
com um contrato de confiança.

A demo rejeita saída fixa e teste que aceita código quebrado. Rode no clone com Jim instalado.

```sh
python -B demo/rodar.py
```

![Ilustração do loop de prova do Jim](docs/img/loop.png)

## Uso num chatbot

Envie `gauntlet` com o link [GAUNTLET.md](https://raw.githubusercontent.com/XAKCN/Jim/main/GAUNTLET.md),
o [llms.txt](llms.txt) ou o zip do repositório. Instalar do zip exige rede.

No **Modo A (terminal/código)**, só `jim verificar --reproduzir`, executado fora do agente,
emite `PASS`.

No **Modo B (só web)**, siga a seção Evidência web em B do [llms.txt](llms.txt).
Cada `PASS` exige fonte primária lida na sessão, data ISO fora da URL, `observado:`
e confirmação cega quando houver ferramenta de subagente. `DIVERGÊNCIA` bloqueia `PASS` até resolver.

## Limites

Em A, `PASS` atesta a reprodução do contrato. O verificador revisa os instrumentos
e roda a reprodução externa. A CLI não identifica o operador de cada papel.
`_core.verificar_fecho` confia nas observações recebidas.

Cada critério e cada controle negativo rodam em cópias próprias, com pastas descartáveis para
`TMPDIR`, `HOME`, `XDG_CACHE_HOME` e `XDG_CONFIG_HOME`. Se um critério altera ou apaga um arquivo
do inventário, o Jim guarda o primeiro inventário divergente para o núcleo conferir. Uma alteração
desfeita pelo próprio instrumento antes de terminar pode passar despercebida.

## Contribuição

Siga [AGENTS.md](AGENTS.md). O [CI](.github/workflows/ci.yml) roda a suíte Rust, a suíte Python
em 3.9 e 3.13, o comparador diferencial e a demo.

Licença [MIT](LICENSE). Autor XAKCN.
