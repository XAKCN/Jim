# Agentes no Jim

Um PASS só sai com reprodução fora do agente em Modo A. Sem reprodução, o máximo em A é `UNPROVEN`.
Em Modo A, o agente não declara PASS, mesmo que veja saída 0. Em Modo B, siga C0-15 no [CONTRATO.md](CONTRATO.md#c0-15--modo-b).

Em terminal, registre a evidência com `jim provar` conforme [llms.txt](llms.txt).
Ao receber `gauntlet`, abra [llms.txt](llms.txt) e responda com o template dele.
Sem `gauntlet` no pedido, o template não se aplica.

## Código

- Siga [CONTRATO.md](CONTRATO.md) e os arquivos congelados em [contract/](contract/).
- Para a divisão entre Python e Rust e o tratamento dos dados de decisão, siga as seções 2 e 5 do contrato.
- Com o Jim instalado, rode `PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -v`.
- Antes de mudar o Jim, leia o [§8 do contrato](CONTRATO.md#8-emendas) e registre decisões ali por emenda.
- Toda mudança passa por revisão de juízes cegos (papel Juiz do [llms.txt](llms.txt)), que não elevam veredito, separados do construtor, contra a suíte, `tests/diferencial` e o CI.
