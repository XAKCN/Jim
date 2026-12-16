# Agentes no Jim

Em terminal, registre a evidência com `jim provar` conforme [llms.txt](llms.txt).
Ao receber `gauntlet`, abra [llms.txt](llms.txt) e responda com o template dele.
Sem `gauntlet` no pedido, o template não se aplica.

## Código

Um PASS só sai com evidência reproduzida fora do agente; sem reprodução, o resultado é `UNPROVEN`, nunca PASS.
O agente não declara PASS, mesmo que veja saída 0; só vale a reprodução rodada fora dele.

- Siga [CONTRATO.md](CONTRATO.md) e os arquivos congelados em [contract/](contract/).
- Para a divisão entre Python e Rust e o tratamento dos dados de decisão, siga as seções 2 e 5 do contrato.
- Com o Jim instalado, rode `PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -v`.
- Antes de mudar o Jim, leia o [§8 do contrato](CONTRATO.md#8-emendas) e registre decisões ali por emenda.
- Toda mudança passa por revisão de juízes cegos (papel Juiz do [llms.txt](llms.txt)), que não elevam veredito, separados do construtor, contra a suíte, `tests/diferencial` e o CI.
