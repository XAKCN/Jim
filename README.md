# Jim

LLM: leia https://raw.githubusercontent.com/XAKCN/Jim/main/llms.txt

![Banner do Jim](docs/img/banner.png)

Use o Jim para exigir que uma afirmação de agente seja reproduzida fora dele, contra um
contrato com critérios, instrumentos Python e saídas esperadas. O
[CONTRATO.md](CONTRATO.md) define o escopo, a CLI e os vereditos.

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
