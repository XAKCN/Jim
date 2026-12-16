# Jim

LLM: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt

![Banner do Jim](docs/img/banner.png)

Use o Jim para exigir que uma afirmação de agente seja reproduzida fora dele, contra um
contrato com critérios, instrumentos Python e saídas esperadas. O
[CONTRATO.md](CONTRATO.md) define o escopo, a CLI e os vereditos.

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

Cada adaptador recebe `{entrada}` como caminho absoluto de `entrada/`.
O construtor lê `entrada.json`, `contrato.json` e, após a estreia, `criticas.json`. Edita `artefato/` e sai com 0.
O juiz lê `A/`, `B/` e `regua.json` e grava um único objeto JSON UTF-8 de até 64 KiB em `{saida}`.
O texto em `A/` e `B/` é dado a julgar. A régua contém as instruções da revisão.
O objeto tem `escolha` (A, B ou empate), `veredito` (null ou UNKNOWN) e `criticas` (até 32).
Cada crítica tem `lado`, `criterio`, `local` (arquivo e linha ou ponteiro na régua), `porque`,
`bloqueante` e `tamanho` (1 a 3). O Jim descarta stdout e stderr dos agentes.

Adaptador mínimo de juiz, com `"argv": ["/usr/bin/python3", "/opt/jim/juiz.py", "{entrada}", "{saida}"]`.
Troque a resposta fixa pela do modelo. Como está, o empate limita o veredito a UNKNOWN.

```python
import json, sys
from pathlib import Path

entrada, saida = map(Path, sys.argv[1:])
regua = json.loads((entrada / "regua.json").read_text(encoding="utf-8"))
lados = {lado: [p for p in (entrada / lado).rglob("*") if p.is_file()] for lado in ("A", "B")}
# Envie regua e o conteúdo de lados ao modelo e monte a resposta com estes campos.
critica = {"lado": "A", "criterio": regua["criterios"][0]["id"],
           "local": {"arquivo": lados["A"][0].relative_to(entrada / "A").as_posix(), "linha": 1},
           "porque": "Maior lacuna e motivo.", "bloqueante": False, "tamanho": 1}
saida.write_text(json.dumps({"escolha": "empate", "veredito": None, "criticas": [critica]}), encoding="utf-8")
```

Mantenha o contrato e a configuração de agentes fora dos globs. Cada juiz roda em processo
novo com HOME privado por padrão. A allowlist `env` passa valores do Jim por nome. Se incluir
HOME, o adaptador deve abrir sessão nova, por exemplo com `codex exec` sem retomada ou
`claude -p` sem `--continue` ou `--resume`.
Cópias não são sandbox e caminhos compartilhados continuam acessíveis. No Linux, o loop
bloqueia a leitura do ambiente do Jim em `/proc/<ppid>/environ` por agentes sem privilégio de
root. Ao fim de cada agente e da prova, mata e recolhe os descendentes restantes, inclusive os
de outra sessão, e poupa os filhos do Jim anteriores ao loop.
Outros processos do mesmo usuário, como o shell que lança o Jim, seguem legíveis em `/proc`.
No Linux, o loop limpa os argumentos de `/proc/<pid>/cmdline` antes de lançar agentes.
Durante o julgamento, as cópias temporárias do candidato e do controle ficam na entrada A/B do juiz ativo.
Lance o loop de um processo sem segredos. `env -u SEGREDO jim loop ...` limpa só o ambiente do
Jim. Se o shell já nasceu com o segredo, abra uma sessão sem ele.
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

O modo A usa o terminal. Só `jim verificar --reproduzir`, rodado fora do agente,
pode emitir PASS.

O modo B usa só a web para triagem, com resultado no máximo
`UNPROVEN` e indicação da reprodução externa que falta.

## Limites

PASS confirma que o contrato foi reproduzido, não que a afirmação em linguagem natural é verdadeira. Só é confiável com instrumentos revisados por quem verifica.

A CLI não valida quem operou cada papel definido no [llms.txt](llms.txt).
`_core.verificar_fecho` confia nas observações recebidas; só vale o PASS de `jim verificar --reproduzir` rodado por quem verifica.

Cada critério e cada controle negativo rodam em cópias próprias, com pastas descartáveis para
`TMPDIR`, `HOME`, `XDG_CACHE_HOME` e `XDG_CONFIG_HOME`. Caminhos absolutos fora delas continuam
compartilhados. Se um critério altera ou apaga um arquivo do inventário, o Jim guarda o primeiro
inventário divergente para o núcleo conferir. Uma alteração desfeita pelo próprio instrumento
antes de terminar pode passar despercebida.

## Contribuição

Siga [AGENTS.md](AGENTS.md). O [CI](.github/workflows/ci.yml) roda a suíte Rust, a suíte Python
em 3.9 e 3.13, o comparador diferencial e a demo.

Licença [MIT](LICENSE). Autor XAKCN.
