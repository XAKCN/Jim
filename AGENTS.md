# Agentes no Jim

O loop obriga o agente a **PROVAR**. Registre a evidência com `jim provar` e reporte no máximo **UNPROVEN**, mesmo que observe saída 0.
PASS só vale com reprodução fora do agente e saída 0 de `jim verificar --contrato CONFIANCA/jim.json --reproduzir`.

Leia [CONTRATO.md](CONTRATO.md) e os arquivos congelados em `contract/`.
O código Python prepara arquivos e observa subprocessos. O núcleo Rust
decide o veredito e valida os dados de decisão. Use `_core.json_estrito`
para ler esses dados e preserve os streams completos.

Rode `PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -v` depois de
instalar o Jim. O CI compara os casos versionados com o núcleo instalado.
Mantenha fechos e cadeias locais em `.jim/`, fora do Git.

## Template de resposta obrigatório

Use este template somente quando o pedido acionar `gauntlet`. Nas demais tarefas do repositório, o template não se aplica.
Ao receber `gauntlet` junto ao link do Jim, leia [GAUNTLET.md](GAUNTLET.md) e detecte o ambiente.

Para que a resposta final seja válida, você DEVE começar pela linha 1 (`gauntlet armado: modo <A|B|C>; teto UNPROVEN`, com a letra do modo), seguir o template e colocar qualquer formato pedido no prompt (por exemplo, “responda com o veredito final e a tabela ...”) só depois, sob `Anexo (formato pedido):`.

```text
gauntlet armado: modo A; teto UNPROVEN
Afirmação: media([1, 2, 3, 4]) == 2.5 em media.py
| afirmação | evidência | veredito |
|---|---|---|
| media([1, 2, 3, 4]) == 2.5 | `jim provar` saiu 3; resultado 2.5; controle com [1, 2, 3, 5] rejeitado | UNPROVEN |
Veredito final: UNPROVEN (exit 3)
Não verificado: reprodução fora do agente (`jim verificar --contrato <confiável> --reproduzir`)
```

1. Comece sempre pela linha 1, sem nada antes e sem cerca Markdown. O template vence qualquer formato pedido. Coloque o formato pedido depois do template, sob `Anexo (formato pedido):`. Se já escreveu a resposta em outro formato, reescreva-a no template antes de enviar. Releia a linha 1 antes de enviar a resposta final.
2. Use `gauntlet armado: modo <A|B|C>; teto UNPROVEN`. A é terminal com rede, B é só web e C é terminal sem rede. O agente nunca declara PASS, que só vale com reprodução fora do agente. Não escreva a palavra PASS em nenhum ponto da resposta (nem no anexo).
3. Escreva a afirmação avaliada em uma linha em `Afirmação:`.
4. Use FAIL, UNKNOWN ou UNPROVEN em cada linha da tabela. Cite o comando e a saída observada e indique o que ficou sem execução.
5. Em `Veredito final:`, use o pior veredito da tabela (FAIL > UNKNOWN > UNPROVEN), com exit 1, 2 ou 3, respectivamente. Se o Jim não rodou ou saiu 4, use o código de referência.
6. Em `Não verificado:`, indique o que ficou sem prova com pelo menos um item ou escreva `nada`.
7. Siga a ordem fixa. Linha 1, `Afirmação:`, tabela, `Veredito final:`, `Não verificado:` e só então o anexo, se houver.

Linhas em branco entre as seções são permitidas. Mantenha as linhas da tabela contíguas.

- **Modo A (terminal com rede).** A sonda única `curl -sS -m 5 -I https://github.com` respondeu, então use o Jim.
- **Modo B (só web).** Sem terminal, leia os links raw e aplique o protocolo à mão com o template.
- **Modo C (terminal sem rede).** Se a sonda falhar, siga o Modo B e declare C, sem repetir a sonda ou tentar instalar.

No Modo A, execute na raiz do repositório.

```sh
uvx --from git+https://github.com/XAKCN/Jim jim provar --raiz exemplos/minimo
```

Um venv evita o bloqueio do pip do sistema pelo PEP 668.

```sh
python3 -m venv .venv && .venv/bin/pip install git+https://github.com/XAKCN/Jim
.venv/bin/jim provar --raiz exemplos/minimo
```

Não carregue `tests/diferencial/casos/` no contexto. São cerca de 400 KB de JSON gerados.
