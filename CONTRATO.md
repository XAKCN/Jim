# CONTRATO — Jim 0.1.0 (sessão C0)

Um PASS só sai com reprodução fora do agente em Modo A. Sem reprodução, o máximo em A é `UNPROVEN`.

Jim é uma cópia enxuta, em Rust + Python, do Gauntlet Loops `v5-alpha` (repositório privado;
tag `v5-alpha`, commit `f761213`). Ideia central: **o loop obriga o agente a provar.**

Documentos congelados por este contrato: este arquivo, `contract/jim_core.pyi` (interface),
`contract/SEMANTICA.md` (semântica exata), `contract/DIFERENCIAL.md` (testes contra a v5-alpha),
`Cargo.toml` e `pyproject.toml`.

## 1. Escopo da v0.1

### Entra

- **Gate** `gate_43` / `avaliar_criterio_43` com a semântica da v5-alpha, bit a bit, para entradas JSON.
- **Derivação de evidências** a partir de execuções observadas (parte de `tools/release.py`:
  `registros`, `avaliar_saida`, controles negativos), regras `esperado` e `todos_aprovados`.
- **Fecho**: inventário {caminho: SHA-256}, hash canônico (= `hash_arvore` da v5-alpha) e o
  documento `jim-fecho/1`, que substitui o manifesto de release.
- **Verificação** (equivalente enxuto de `tools/verificar.py`): fecho, contrato, árvore, streams,
  registros e gate recalculados; reprodução fora do agente.
- **Cadeia de hashes** JSONL (`cadeia.py`) para o registro local `.jim/cadeia.jsonl`.
- Orquestrador `jim loop` para construção e revisão cega A/B com até três juízes. Modelos atuam
  na construção e revisão. No Modo A (núcleo/CLI), gate, verificação e decisão de PASS rodam
  sem modelo. No Modo B (chat web sem shell), a decisão segue [C0-15](#c0-15--modo-b).
- CLI `jim provar | verificar | loop | cadeia verificar` e testes diferenciais por casos JSON.

### Fica fora (confirmado, com dois ajustes no fim)

| Item da v5-alpha | Motivo |
|---|---|
| `trabalho/` | histórico de lotes, validações e mutação; não é produto |
| specs antigas (`spec/4.2`–`4.5`) | a v0.1 congela `SEMANTICA.md`; as specs só servem de consulta privada |
| `releases/`, `INDICE.json`, manifestos, `tools/ancora.py`, `versao.py`, publicação de `release.py` | o Jim não lê nem publica releases antigas; o fecho faz o papel do manifesto |
| artefatos versionados (fechos, cadeias, saídas, `EVIDENCIAS.sha256`) | `.jim/` fica fora do git; a prova é refeita, não guardada |
| `index.html`, `tools/pagina.py` | página do projeto, sem papel na decisão |
| runner TypeScript (`runner/`, swarm, `trace_swarm`, `ponte_swarm`) | segunda implementação da cadeia e orquestração multiagente; no Jim há uma só (Rust) |
| juiz Jev/API (`juiz_jev`, `auditor`, `extrator_evidencia`, `comparador_numerico`, `jev_*`) | depende de modelo e API paga. A decisão do núcleo/CLI em Modo A roda sem modelo |
| GPU/local (`gpu.py`, `local.py`, alocação, fronteira, Wilson) | em Modo A, a escolha de modelo só afeta a construção e a revisão |
| `core.gate` 4.2, parada e triagem | substituídos por `gate_43` e pelo veredito do Jim |
| `trace.py`, `historico*.py` | trace tipado 4.3–4.7; a 0.1 usa a cadeia crua com eventos simples |
| regras e campanhas de mutação (`sem_sobreviventes*`, `mutar*`, `checar_mutacao45`) | ferramenta de qualidade do Gauntlet, não do loop |
| aprovação humana no fluxo derivado | `gate_43` a suporta (e o diferencial a cobre), mas `jim-contrato/1` só gera evidência `execucao` |
| instrumento fora do fecho ou não-Python | o instrumento precisa estar no hash; comando arbitrário fica para depois |

Ajustes à lista proposta: (a) `tools/release.py` **entra em parte** (derivação, sem publicação),
porque é dele que sai o `adequado` que o gate lê — sem isso o gate decide sobre campos
autodeclarados; (b) as regras de mutação **saem**, para manter o núcleo pequeno (contrato que
as usa é recusado, J-K4).

## 2. Mapa de módulos

### Rust — crate `jim`, biblioteca `_core`, módulo `jim._core`: tudo que decide PASS/FAIL no Modo A (núcleo/CLI)

| `src/` | Conteúdo | Origem na v5-alpha |
|---|---|---|
| `lib.rs` | ligação PyO3 (feature `python`), exceções, conversão J-D | — |
| `json.rs` | `json_estrito`, `json_canonico`, `iguais`, `repr_py` | `cadeia._carregar`, `release.iguais` |
| `hash.rs` | `sha256_hex`, `hash_linha`, `validar_caminho`, `hash_fecho`, `inventariar` | `cadeia.hash_linha`, `release.hash_arvore`, `caminho_seguro` |
| `gate.rs` | `avaliar_criterio_43`, `gate_43` | `gate43.py`, constantes de `core.py` |
| `registros.rs` | `validar_contrato`, `contrato_gate`, `ultima_linha_json`, `avaliar_saida`, `controles_aprovados`, `derivar_registros` | `tools/release.py` |
| `fecho.rs` | `montar_fecho`, `verificar_fecho`, `comparar_reproducao` | `tools/verificar.py` |
| `cadeia.rs` | `verificar_cadeia`, `eventos_cadeia`, `proxima_linha`, `preparar_revisao`, `regua_revisao` | `cadeia.py` |

A lógica fica em módulos sem PyO3; `cargo test --no-default-features` a testa sem Python.

### Python — pacote `jim` em `python/jim`: orquestra, não decide

| Módulo | Conteúdo |
|---|---|
| `__init__.py` | `__version__` |
| `cli.py` | `main(argv=None) -> int`, subcomandos de §3 |
| `arquivos.py` | globs, leitura de bytes, cópia para diretório temporário, gravação atômica |
| `executor.py` | instrumentos e controles negativos em subprocesso; captura dos streams |
| `fluxo.py` | prova, reprodução e rodadas chamando `_core` |
| `agentes.py` | configuração, montagem dos pacotes e lançamento supervisionado |
| `registro.py` | `.jim/cadeia.jsonl` via `proxima_linha` |
| `_core.pyi` | cópia sem edição de `contract/jim_core.pyi` |

Exceto a saída antecipada J-N2 (§3, C0-11), a CLI só rebaixa, nunca eleva o veredito do núcleo.
Fora desses ajustes, o Python só mapeia o veredito para o código de saída. Nunca usa `json.loads`
em dado que entra em decisão (usa `_core.json_estrito`). Nunca captura exceção de `_core` para seguir como sucesso.
Nunca escreve "PASS" que `_core` não devolveu.

## 3. CLI (comportamento externo)

**`jim provar [--raiz DIR] [--contrato ARQ] [--fecho ARQ] [--cadeia ARQ]`**

1. Lê o contrato (padrão `RAIZ/jim.json`), `json_estrito` + `validar_contrato` com os arquivos
   resolvidos dos globs `arquivos` (glob recursivo relativo à raiz; só arquivos regulares; sem
   `__pycache__` e `.jim/`; ordenados, sem repetição; padrão sem arquivo = erro).
2. Copia esses arquivos para um diretório temporário novo; `executados = inventariar(cópia)`, que
   tem de ser igual a `inventariar(raiz)`.
3. Por critério, na ordem: primeiro os controles negativos (cada um numa cópia nova; texto grava
   UTF-8, `null` apaga; `alterado` = algum byte mudou), depois o comando
   `[sys.executable, "-B", *comando]` com cwd na cópia, `PYTHONDONTWRITEBYTECODE=1` e timeout
   `timeout_s` (padrão 900; estouro → exit 124, stdout `""`, stderr `"R-5.3: timeout do instrumento"`).
   Streams: bytes capturados, UTF-8 estrito, sem tradução de fim de linha; não-UTF-8 → erro (4).
4. `arquivos_depois` = `inventariar` dos caminhos que ainda são arquivos regulares na cópia;
   `contrato_sha256_depois` = SHA-256 do contrato relido em `jim provar` e dos bytes fixados em `jim loop`.
5. `montar_fecho`; grava `dados` em `--fecho` (padrão `RAIZ/.jim/fecho.json`) de forma atômica;
   acrescenta à cadeia (padrão `RAIZ/.jim/cadeia.jsonl`) o evento
   `{"tipo": "fecho", "fecho_sha256", "candidato", "veredito"}`.
6. Imprime uma linha JSON canônica com `veredito`, `fecho_sha256`, `candidato`, `ancora_cadeia`.
   O veredito máximo de `provar` é `UNPROVEN`: quem rodou foi o agente.

**`jim verificar [--raiz DIR] [--contrato ARQ] [--contrato-sha256 HEX] [--fecho ARQ] [--ancora HEX] [--reproduzir]`**

1. Lê fecho e contrato do disco. O contrato vem do caminho dado por quem verifica, não do fecho.
2. `atuais` = `inventariar` dos globs do contrato resolvidos agora (`{}` se não resolver).
3. Sem `--reproduzir`: `verificar_fecho(..., reproducao=None)`; máximo `UNPROVEN`.
4. Com `--reproduzir`: só se o passo 3 deu `UNPROVEN` (nunca executa código de fecho que falhou
   na integridade): copia os caminhos de `fecho.arquivos` para temporário novo, mede
   `inventario_antes`, roda como em `provar`, mede `inventario_depois` e chama
   `verificar_fecho(..., reproducao)`. Só aqui pode sair PASS.
   Com `--reproduzir`, PASS exige `--contrato-sha256` informado por fora, `--ancora` e duas reproduções independentes idênticas (ver C0-11). A CLI apenas combina os vereditos do núcleo, exceto na saída antecipada J-N2 (C0-11). Sem essas condições, o máximo é UNPROVEN (exit 3).
5. Imprime a `Verificacao` em JSON canônico.

**`jim loop --agentes ARQ --meta ARQ --contrato ARQ --contrato-sha256 HEX`**
**`[--raiz DIR] [--saida DIR] [--controle CRITÉRIO:ÍNDICE] [--orcamento-rodadas N]`**

Fixa meta e contrato antes dos agentes. Recusa globs que incluam o contrato ou a configuração de
agentes. Por padrão usa o primeiro controle do primeiro critério
com controles e grava sob `RAIZ/.jim/loop/<id>`. Dentro da raiz, `--saida` deve ficar em `.jim/`.
O construtor edita uma cópia por rodada. Após a rejeição do controle pelo gate, cada juiz compara
o fecho em A/B com o controle e escreve um JSON em `{saida}`.
Em FAIL ou UNKNOWN do fecho, o Jim pula os juízes e devolve ao construtor críticas sintéticas
bloqueantes de tamanho 3 com os motivos do gate, conforme a regra de nova rodada de C0-13.
O loop publica a cadeia, os artefatos e fechos por rodada e uma âncora final. Sai com 1 (FAIL),
2 (UNKNOWN), 3 (UNPROVEN) ou 4 (erro ou ajuda). A reprodução externa usa a âncora do fecho.

No `argv`, `{entrada}` é o caminho absoluto de `entrada/`. O construtor lê `entrada.json`,
`contrato.json` e, após a estreia, `criticas.json`. Edita `artefato/` e sai com 0.
O juiz recebe os dados a julgar em `A/` e `B/` e as instruções em `regua.json`.
O juiz grava um único objeto JSON UTF-8 de até 64 KiB em `{saida}`. Em um adaptador ligado a
um modelo, preencha o objeto com a resposta do modelo. O objeto tem `escolha` (A, B ou empate),
`veredito` (null ou UNKNOWN) e até 32 `criticas`, cada uma com `lado`, `criterio`, `local`
(arquivo e linha ou ponteiro na régua), `porque`, `bloqueante` e `tamanho` (1 a 3).
Empate limita o veredito do loop a UNKNOWN.
O Jim descarta stdout e stderr dos agentes.

**`jim cadeia verificar ARQ [--ancora N:HEX] [--loop]`** chama `verificar_cadeia`. Sai 0 se
íntegra e ancorada, 3 se íntegra sem âncora e 1 nos demais casos. Com `--loop`, exige a gênese
de loop reconhecida e a revisão terminal. **`jim --version`** mostra `jim 0.1.0`.

**Códigos de saída de `jim provar` e `jim verificar`**: 0 PASS · 1 FAIL · 2 UNKNOWN · 3 UNPROVEN (J-N2 encerra antes do gate e sem JSON por hash externo do contrato divergente) · 4 erro (uso, I/O,
`EntradaInvalida`, `NaoImplementado`, falha interna). Fora de J-N2, stdout tem só a linha JSON; diagnóstico vai
para stderr, começando pelo código do requisito. A CLI não imprime variáveis de ambiente.

## 4. Veredito: quatro valores

| Valor | Significa | Quem pode emitir |
|---|---|---|
| PASS | Em Modo A, gate PASS sobre evidência íntegra **e** reprodução fora do agente igual ao gravado | Em Modo A, só `jim verificar --reproduzir` emite o PASS público, sob as condições do §3. O PASS de `verificar_fecho` com P7 é interno ao núcleo e pode ser rebaixado pela CLI (C0-11). Em Modo B, vale [C0-15](#c0-15--modo-b). |
| UNPROVEN | o gate passaria, mas falta reprodução, ela está incompleta ou não cobre o fecho (J-P2/J-P3), ou duas reproduções aceitas pelo núcleo divergem entre si (J-N3). J-N2 é saída 3 antecipada, sem JSON, antes do gate, por hash externo do contrato divergente | `montar_fecho`, `verificar_fecho`, CLI (J-N3) |
| FAIL | evidência contradiz o critério, há divergência de integridade (hash, contrato, árvore, stream) ou uma reprodução que cobre o fecho diverge no resultado ou no controle negativo | todas |
| UNKNOWN | falta informação ou a entrada está malformada | todas |

`gate_43` continua com três valores (PASS/FAIL/UNKNOWN), como na v5-alpha; o PASS dele é
insumo, não veredito do Jim. Detalhe em `SEMANTICA.md` §5.4.

## 5. Decisão tools-N7: streams inteiros

**Contexto.** Na v5-alpha a execução grava só `stdout_sha256`, `stderr_sha256` e as últimas cinco
linhas do stderr; a `saida` que o gate lê é escrita por quem gravou e o verificador não a refaz
sem reexecutar. A validação da 4.5 achou 20 hashes de stdout sem vínculo por critério.

**Decisão.** O Jim **exige os streams inteiros** (stdout e stderr, texto UTF-8 exato) em toda
execução e todo controle negativo, no fecho e na reprodução. O núcleo confere
`sha256(stream) == hash gravado` e recalcula `saida` a partir do stdout (J-N7). Sem stream
inteiro, a execução não é aceita: fecho sem stream é malformado (UNKNOWN) e reprodução sem
stream é recusada.

**Motivo.** (1) A prova fica autocontida: o verificador refaz a derivação a partir do observado,
em vez de confiar num campo. (2) O Jim não lê releases antigas, então não há legado só-com-hash
para aceitar. (3) "stderr vazio" nos controles negativos vira fato conferível, não convenção de
campo ausente.

**Custos aceitos.** Fechos maiores; o que o instrumento imprime fica gravado (instrumento não
deve imprimir segredo; `.jim/` fica fora do git). A reprodução compara `exit_code` e a `saida`
derivada, não o stdout byte a byte (tempo e ordem de linhas variam); o stream inteiro continua
exigido dos dois lados (ver C0-11).

## 6. Governança

| Arquivo | Dono |
|---|---|
| `CONTRATO.md`, `contract/*`, `Cargo.toml`, `pyproject.toml` | sessão de contrato (C0 e emendas) |
| `src/**` | sessão Rust |
| `python/jim/**`, `tests/**` (fora `tests/diferencial/casos/`) | lado Python |
| `tests/diferencial/casos/*` | só o gerador (`DIFERENCIAL.md`) |

- Interface ou semântica só mudam por emenda numerada (C0-1, C0-2…) registrada em §8; `.pyi`
  e `SEMANTICA.md` mudam no mesmo commit da emenda.
- Ambiguidade achada por quem implementa: registrar em [§8](#8-emendas) (pergunta, onde,
  proposta) e seguir a leitura mais restritiva — a que não dá PASS — até a emenda.
- Versão `0.1.0` igual em `Cargo.toml`, `pyproject.toml`, `jim.__version__` e `_core.VERSAO`.

## 7. Critérios de aceitação externos (v0.1.0)

- **A1** Um comando: em venv limpo com CPython ≥ 3.9 e Rust ≥ 1.85, `pip install .` instala `jim`
  sem dependência de runtime; `uvx --from . jim --version` imprime `jim 0.1.0`.
- **A2** `cargo build` e `cargo test --no-default-features` passam com Rust 1.85.
- **A3** `jim._core` expõe exatamente os nomes de `contract/jim_core.pyi`, com as mesmas
  assinaturas (`inspect.signature`); `python/jim/_core.pyi` é idêntico ao do contrato.
- **A4** `_core.IMPLEMENTADO is True`; a suíte diferencial roda sem pulo e aprova 100% dos casos,
  em CPython 3.9 e 3.13 (Linux).
- **A5** Todo item de `SEMANTICA.md` §7 tem ao menos um caso (DIFERENCIAL C6).
- **A6** Zero `PASS INDEVIDO` e zero `ACHADO CANDIDATO` (DIFERENCIAL C3, C5).
- **A7** `jim provar` nunca sai com 0; `jim verificar` sem `--reproduzir` nunca sai com 0.
- **A8** Ponta a ponta, num exemplo com um critério real: `provar` → 3; `verificar` → 3;
  `verificar --reproduzir` com `--contrato-sha256` e `--ancora` → 0; um byte trocado num arquivo
  do fecho → 1; um byte trocado no fecho → 1 ou 2, nunca 0; instrumento que lê relógio e muda a
  `saida` → reprodução 1.
- **A9** Esqueleto C0: toda função de `_core` levanta `NaoImplementado` (nenhuma devolve valor).
- **A10** Repositório público limpo: sem nome pessoal (só o handle XAKCN), sem caminho absoluto
  da máquina de desenvolvimento (exceto o exemplo documentado de `JIM_ORACULO` em
  `contract/DIFERENCIAL.md`), sem segredo ou token, sem arquivo de `.jim/` versionado.
- **A11** Testes só com biblioteca padrão (`unittest`); o CI não acessa o oráculo nem a rede,
  fora baixar crates e o maturin.

## 8. Emendas

| Id | Data | Mudança |
|---|---|---|
| C0 | 2026-11-27 | versão inicial do contrato |
| C0-1 | 2026-11-27 | Distribuição Python `jim-loops`, pois `jim` já identifica outro projeto. Módulo e comando continuam `jim`. |
| C0-2 | 2026-11-27 | `jim-fecho/1` ganha a chave `selo` (SEMANTICA §5.1, V4b em §5.3, item novo em §7 J). Motivo: A8 exige que um byte trocado no fecho nunca dê 0, mas `ambiente`, `duracao_s` e `contrato.caminho` não são recalculáveis; sem selo, trocá-los mantinha PASS. Interface (`.pyi`) sem mudança. |
| C0-3 | 2026-11-27 | V8 confere presença e quantidade de controles negativos contra o contrato (J-V8). Um controle fora do contrato invalidava a reprodução na v5-alpha e podia ser aceito pelas funções do núcleo se repetido em ambas as observações. |
| C0-4 | 2026-11-27 | §2.7 abre cada componente do inventário a partir do descritor do pai, sem seguir symlinks, e confere o descritor obtido. Sem essa abertura segura, o inventário de arquivos é recusado com J-C7. |
| C0-5 | 2026-11-27 | §5.2 exige que a montagem submeta os bytes do fecho ao mesmo leitor estrito de V2. Se excederem o limite de §2.1, a montagem devolve EntradaInvalida. |
| C0-6 | 2026-11-27 | §4.6 recusa execuções e controles com chaves ou tipos fora do formato gravado de §5.1, usando a mesma validação de formato do fecho. |
| C0-7 | 2026-11-27 | §4.2 exige caminhos válidos em `depende_de` mesmo sem a lista de arquivos resolvidos. Uma dependência inválida na projeção devolve EntradaInvalida R-2.12. |
| C0-8 | 2026-11-27 | §2.7 distingue caminho ausente (J-C4) de erro de acesso em qualquer componente (J-C7). |
| C0-9 | 2026-11-27 | §2.7 aplica J-C7 também a falhas de acesso (EACCES/EPERM) na raiz ou em seus ancestrais. J-C8 indica ausência de diretório no caminho da raiz. |
| C0-10 | 2026-12-15 | Reverte o PASS na web do modo B, introduzido pelo [PR #33](https://github.com/XAKCN/Jim/pull/33) (`2167c00`) sem emenda de §8. A mudança contrariava a regra da tabela do §1 de que a decisão do Jim não chama modelo. Só `jim verificar --reproduzir`, nas condições do §3, emite o PASS público. Evidência web serve à triagem. Regras de LLM em prosa não são verificáveis por máquina, por isso fica congelada a inclusão de novas regras em prosa no `llms.txt`. O método vem do [Gauntlet Loop](https://somethingbig.ai/gauntlet-loop). A emenda restaura a redação de antes de `2167c00` na abertura, no §2, no passo 4 do §3 e no §4, com os ajustes registrados em C0-11. |
| C0-11 | 2026-12-15 | No passo 4 do §3, «idênticas» exige que as duas reproduções coincidam, incluindo `stdout` e `stderr` completos e excluindo `duracao_s`. No §4, numa reprodução que cobre o fecho, divergência do resultado ou do controle negativo é FAIL. Reprodução incompleta ou sem cobertura do fecho é UNPROVEN (J-P2/J-P3). Divergência entre as duas reproduções rebaixa o resultado a UNPROVEN (saída 3, J-N3) quando ambas conferem com o fecho e recebem PASS do núcleo. Hash externo do contrato divergente dá saída 3 sem JSON (J-N2). No §5, «não o stdout byte a byte» vale só para a comparação entre o fecho e a reprodução. No §2, a CLI pode apenas rebaixar o veredito do núcleo, nunca elevá-lo. A sinopse do §3 e A8 devem ser lidas com `--contrato-sha256 HEX` e `--ancora` para a reprodução que sai com 0. Os códigos de veredito do §3 valem para `jim provar` e `jim verificar`. `jim --version` e `jim cadeia verificar` também podem sair com 0 sem emitir PASS. |
| C0-12 | 2026-12-16 | Histórico. Introduziu os papéis do Agente e do Juiz, o vínculo por fecho e o limite de três juízes no `llms.txt`. |
| C0-13 | 2026-12-16 | Torna executável o ciclo de C0-12 via `jim loop`. Mantém C0-12 como histórico e C0-11 para PASS. Valida a régua no núcleo e preserva o leitor legado (§6.5). A revisão de manutenção segue `AGENTS.md`. |
| C0-14 | 2026-12-16 | Revisão documental. §6 aponta o registro de ambiguidades para §8. O contrato detalhado dos adaptadores e as garantias e limites do loop no Linux ficam no §3 e no complemento de C0-13. O complemento descreve o ambiente das sondas conforme o executor. |
| C0-15 | 2026-12-18 | Emenda os §§1, 2 e 4 para limitar ao Modo A (núcleo/CLI) a decisão de PASS sem modelo, o papel decisório do núcleo Rust e as regras da tabela sobre o significado e a emissão de PASS. No Modo B (chat web sem shell), revoga, no escopo do complemento abaixo, a vedação de PASS web e o congelamento de novas regras em prosa no `llms.txt` impostos por C0-10. O Modo A segue §§3–4 e C0-11. |
| C0-16 | 2026-12-30 | Feedback enxuto ao construtor: sem papel, motivo em uma linha de até 200 pontos de código e “…” quando cortado. Cadeias novas usam jim-loop/1.1; jim-loop/1 permanece verificável com a devolução completa histórica. Veto, parada e PASS inalterados. |
| C0-17 | 2026-12-30 | Transformer experimental opt-in: checkpoints, contraprovas de desenvolvimento congeladas, devolução mínima e avaliação final externa cega. Ver complemento abaixo. |

Complemento de C0-13. No `jim loop`, FAIL ou UNKNOWN do fecho volta ao construtor com os motivos do gate.
A primeira devolução com bloqueio pode iniciar outra rodada. A partir da segunda rodada,
prosseguir exige árvore inédita em relação à semente e às rodadas anteriores, mais queda de
saldo, observados o orçamento e as demais condições de parada de §6.5. No fluxo manual sem
`jim loop`, inclusive no modo B, valem as regras do `llms.txt`: indicar teste inédito e viável,
critério e lacuna antes de repetir, voltar às evidências após avaliação desfavorável ou inconclusiva
e respeitar o limite de participantes por papel em paralelo.

Loop, provar e verificar usam a mesma regra de ambiente para as sondas e seus controles.
Do chamador, só passam, quando definidas, `PATH`, `LANG`, `LC_ALL`, `LC_CTYPE`, `LC_COLLATE`,
`LC_MESSAGES`, `LC_MONETARY`, `LC_NUMERIC` e `LC_TIME`. Cada execução recebe pastas privadas
para `HOME`, `TMPDIR`, `XDG_CACHE_HOME` e `XDG_CONFIG_HOME`. O executor fixa
`PYTHONDONTWRITEBYTECODE=1`, conforme o §3.

O hash do contrato no fecho usa os bytes fixados na gênese. As cópias não dão sandbox e
caminhos externos às cópias e pastas privadas continuam compartilhados. Durante o julgamento,
as cópias temporárias do candidato e do controle ficam na entrada A/B do juiz ativo.
No Linux, o loop bloqueia o acesso de agentes sem privilégio de root ao ambiente do Jim por
`/proc/<ppid>/environ` e limpa os argumentos em `/proc/<pid>/cmdline` antes de lançar agentes.
Ao fim de cada agente e da prova, mata e recolhe os descendentes adotados, inclusive de outra
sessão, e poupa os filhos anteriores ao loop. Outros processos do mesmo usuário, como o shell
que lança o Jim, seguem legíveis em `/proc`. Lance o loop de um processo sem segredos.
`env -u SEGREDO jim loop ...` limpa só o ambiente do Jim. Se o shell nasceu com o segredo,
abra uma sessão sem ele. Antes de devolver o resultado, o loop confere o fecho e o artefato
da última rodada. Divergência é erro (4).

A régua pede um juiz duro. O `argv` exige `{entrada}` e, no juiz, também `{saida}`. O juiz
roda em processo novo, com `HOME` privado por padrão. A allowlist `env` passa valores do Jim
por nome. Se incluir `HOME`, abra sessão nova, por exemplo com `codex exec` sem retomada ou
`claude -p` sem `--continue` ou `--resume`.

Complemento de C0-4. Uma única abertura resolve a raiz e obtém o descritor usado para
todo o inventário. Renomear um ancestral da raiz depois da abertura não altera a árvore lida.

### C0-15 — Modo B

Emenda os §§1, 2 e 4 para limitar ao Modo A (núcleo/CLI) a decisão de PASS sem modelo,
o papel decisório do núcleo Rust e as regras da tabela sobre o significado e a emissão de PASS.
No Modo B (chat web sem shell), a decisão segue as regras abaixo. Para esse escopo, a
emenda revoga tanto a vedação de PASS web quanto o congelamento de novas regras em prosa no
`llms.txt` impostos por C0-10.

- Com ferramenta de subagente, um subagente cego verifica a evidência por conta própria,
  simultaneamente ou em execução isolada (por exemplo, em sequência), sem ver a conclusão do
  agente principal. Se chegar ao mesmo resultado, o agente principal pode emitir PASS. Sem
  ferramenta de subagente, pode emitir PASS com fonte primária lida na sessão.
- Toda linha PASS traz URL da fonte primária, data de consulta ISO `AAAA-MM-DD` fora da URL e
  `observado:` com o dado lido, além da confirmação do subagente cego quando usado.
  Estimativas ou projeções são permitidas quando explicitamente marcadas, com fonte, data ISO e base.
- Só memória ou ausência de consulta web à fonte primária dá UNKNOWN. Se a fonte primária
  contradiz a afirmação, use FAIL. Se as fontes divergem na mesma grandeza, marque
  `DIVERGÊNCIA` na evidência, cite valores, fontes, unidade e base quando conhecidas e bloqueie
  PASS na linha até resolver. Reserve UNPROVEN para triagem incompleta sem fonte primária ou
  verificação pendente pelo subagente cego.
- A tabela e o veredito final usam PASS (0), FAIL (1), UNKNOWN (2) e UNPROVEN (3), com códigos
  de referência. O veredito final é o pior da tabela, na ordem FAIL > UNKNOWN > UNPROVEN > PASS.
  `Veredito final:` e `Não verificado:` ficam fora da tabela. Preencha `Não verificado:` com lacunas
  honestas ou `nada` após PASS com subagente cego.
- O checador de formato confere URL, data ISO fora da URL e `observado:` na evidência de cada
  linha PASS em B e rejeita PASS nela com `DIVERGÊNCIA`, incluindo suas variantes de acento e
  plural. No Modo A o agente não declara PASS nem aprovação manual no template, inclusive no
  anexo. O PASS público de terminal só sai por
  `jim verificar --reproduzir` fora do agente, nas condições do §3 e de C0-11.

### C0-17 — Transformer 2.0 experimental

Emenda opt-in somente para Modo A: `jim loop --transformer 2` usa
`jim-loop/2`. Sem a flag, o algoritmo C0-13 continua padrão com a projeção C0-16. Cadeias históricas `jim-loop/1` continuam verificáveis; novas cadeias v1 usam `jim-loop/1.1`. A decisão de admissão e parada é exclusivamente Rust;
o construtor e os juízes não podem alterar a régua, o contrato ou
as sondas auxiliares fixadas na gênese. O orçamento padrão é quatro
rodadas, com mínimo um e máximo vinte.

O fecho canônico completo fica vinculado à árvore e à rodada. O
núcleo recalcula o gate na validação de cada registro. Na primeira
rodada admite uma linha de base quando a revisão é conclusiva;
admissões seguintes exigem árvore inédita, pelo menos um estado
verificado antes não aprovado que se tornou aprovado e nenhuma
regressão de estado já aprovado. Juízes inválidos e controles
idênticos tornam a revisão inconclusiva. A tentativa rejeitada não
substitui o checkpoint. O resultado distingue a tentativa final e
o checkpoint selecionado; ambos são reconferidos quando presentes.

Sondas auxiliares opcionais são código Python confiável fornecido
pelo operador, separado do artefato, com conteúdo e hash congelados.
Não se executam comandos sugeridos pelos juízes. Duas execuções no
candidato e duas no controle negativo, em cópias novas, devem
concordar, preservar os arquivos rastreados e rejeitar um controle
alterado. Sem todas essas condições o estado é inconclusivo. O
testemunho de execução é observação registrada, não isolamento, nem
prova de autenticidade de quem executou. O leitor da cadeia recalcula
as decisões a partir das observações e não reexecuta as sondas.

O 5W2H integral não é obrigatório: a crítica mantém localização,
motivo e critério, com evidência opcional (esperado, observado,
reprodução e ID de sonda). Uma crítica bloqueante real não some
por silêncio na próxima rodada. Só um testemunho associado a uma
sonda com contraprova reproduzida pode ser resolvido pelo sucesso
da mesma sonda em candidato admitido. UNKNOWN explícito sem ficha
também bloqueia. O loop para por inconclusão, regressão, repetição,
ausência de ganho, ausência de bloqueios ou orçamento. Estratégias
alternativas automáticas e síntese dinâmica de sondas ficam fora
desta emenda; exigem avaliação separada. O loop nunca emite PASS
público; C0-11 permanece íntegra.

A projeção de feedback v2 é derivada no Rust e espelhada em Python:
críticas atuais e memória bloqueante são projetadas como C0-16,
omitindo papel, perfil, evidência estruturada, IDs de sondas, estados,
valores esperado/observado e checkpoint. Para critérios com uma
sonda de desenvolvimento não aprovada, apenas uma indicação genérica
por critério é acrescentada. Texto livre dos juízes pode mencionar
o que inferiram dos dados de desenvolvimento; não é canal de holdout.

A avaliação final cega não é uma sonda de desenvolvimento e não entra
em nenhuma gênese, régua, manifesto, feedback ou decisão do ciclo.
O operador congela testes finais separados antes da execução e só
os executa depois do término sobre uma cópia do candidato selecionado.
O Jim não recebe arquivos nem resultado do holdout e não troca o
checkpoint a partir desse resultado. Não há sandbox de caminhos
externos; mantenha o holdout numa máquina/conta não acessível aos
agentes ou use adaptador estritamente textual sem ferramentas.
