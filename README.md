# Jim

LLM: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt

![Banner do Jim](docs/img/banner.png)

Use o Jim para exigir que uma afirmação de agente seja reproduzida fora dele, contra um
contrato com critérios, instrumentos Python e saídas esperadas. Três artigos dão origem ao
protocolo do Jim.

- [Gauntlet Loop](https://somethingbig.ai/gauntlet-loop)
- [Use Your Subagents as Judges](https://somethingbig.ai/use-your-subagents-as-judges)
- [Make Your Work AI-Legible](https://somethingbig.ai/make-your-work-ai-legible)

O `jim loop` orquestra o construtor e os juízes cegos. A cadeia de hashes em Rust vincula
as rodadas aos seus fechos e às revisões. O gate e a verificação conferem a evidência e os
controles negativos. Em Modo A, `PASS` exige reprodução fora do agente. Os testes diferenciais conferem
a semântica do núcleo e os testes de mutação exercitam a capacidade da suíte de detectar
regressões. O [CONTRATO.md](CONTRATO.md) define o escopo, a CLI e os vereditos.

## Construção e revisão com `jim loop`

```sh
jim loop --agentes jim-agentes.json --meta meta.txt --contrato jim.json \
  --contrato-sha256 "$hash_contrato" --orcamento-rodadas 4
```

Exemplo de `jim-agentes.json` com adaptadores locais de sessão nova para Codex, Claude e agy.

```json
{
  "esquema": "jim-agentes/1",
  "construtor": {"perfil": "codex", "argv": ["/opt/jim/codex", "{entrada}"], "env": ["HOME", "PATH"], "prazo_s": 900},
  "juizes": [
    {"perfil": "claude", "papel": "cético", "argv": ["/opt/jim/claude", "{entrada}", "{saida}"], "env": ["HOME", "PATH"], "prazo_s": 300},
    {"perfil": "agy", "papel": "auditor", "argv": ["/opt/jim/agy", "{entrada}", "{saida}"], "env": ["HOME", "PATH"], "prazo_s": 300}
  ]
}
```

O `argv` exige `{entrada}` e, no juiz, também `{saida}`. A allowlist `env` passa valores do
Jim por nome. O juiz roda em processo novo com `HOME` privado por padrão. Se a allowlist
passar `HOME`, o adaptador deve abrir sessão nova. Cópias não são sandbox e caminhos
compartilhados continuam acessíveis. Veja o [contrato do adaptador](CONTRATO.md#3-cli-comportamento-externo)
e os [limites do loop](CONTRATO.md#8-emendas).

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

Imprime `jim 0.1.0`. Com pip, use um venv para evitar a restrição
`externally-managed-environment` (PEP 668).

```sh
python3 -m venv .venv && .venv/bin/pip install git+https://github.com/XAKCN/Jim
```

Num clone, `.venv/bin/pip install .` instala a partir da fonte local.

### Requisitos

- Linux e CPython ≥ 3.9, sem dependências de runtime. Em macOS e Windows, o inventário recusa com `J-C7: abertura segura indisponível`.
- Rust ≥ 1.85 e maturin ≥ 1.9, < 2 para compilar da fonte. Para desenvolver, `pip install -r requirements.txt` instala o maturin.
- uv é opcional, para usar `uvx`. O Jim é distribuído pelo GitHub.

## Exemplos

O [exemplo mínimo](exemplos/minimo/LEIAME.md) mostra como produzir um fecho e reproduzi-lo
com um contrato de confiança.

A demo mostra a rejeição de uma saída fixa e de um teste que aprova até o código quebrado.
Num clone, com o Jim instalado no ambiente ativo:

```sh
python -B demo/rodar.py
```

![Ilustração do loop de prova do Jim](docs/img/loop.png)

## Uso num chatbot

Cole o link [GAUNTLET.md](https://raw.githubusercontent.com/XAKCN/Jim/main/GAUNTLET.md)
com o pedido `gauntlet`. Também é possível colar o [llms.txt](llms.txt) ou anexar o zip
do repositório para leitura. A instalação a partir do zip requer rede.

No **Modo A (terminal/código)**, só `jim verificar --reproduzir`, executado fora do agente,
emite `PASS`.

No **Modo B (só web)**, um agente paralelo cego que chega ao mesmo resultado permite `PASS`.
Sem ferramenta de subagente, a leitura da fonte primária na sessão permite `PASS`. Registre
em cada linha `PASS` a URL da fonte primária, a data de consulta ISO `AAAA-MM-DD` fora da URL,
`observado:` com o dado e a confirmação cega, se houve. Marque estimativas e projeções com
fonte, data ISO e base. Só memória dá `UNKNOWN`. `DIVERGÊNCIA` bloqueia `PASS` até ser resolvida.
[Regras da C0-15](CONTRATO.md#c0-15--modo-b)

## Limites

Em Modo A, `PASS` atesta apenas a reprodução do contrato. A confiança nessa reprodução
depende de instrumentos revisados por quem verifica.

A CLI não valida quem operou cada papel definido no [llms.txt](llms.txt).
`_core.verificar_fecho` confia nas observações recebidas. Em Modo A, cabe ao verificador rodar
`jim verificar --reproduzir` fora do agente.

Cada critério e cada controle negativo rodam em cópias próprias, com pastas descartáveis para
`TMPDIR`, `HOME`, `XDG_CACHE_HOME` e `XDG_CONFIG_HOME`. Se um critério altera ou apaga um arquivo
do inventário, o Jim guarda o primeiro inventário divergente para o núcleo conferir. Uma alteração
desfeita pelo próprio instrumento antes de terminar pode passar despercebida.

## Contribuição

Siga [AGENTS.md](AGENTS.md). O [CI](.github/workflows/ci.yml) roda a suíte Rust, a suíte Python
em 3.9 e 3.13, o comparador diferencial e a demo.

Licença [MIT](LICENSE). Autor XAKCN.
