# Agentes no Jim

Um PASS só sai com reprodução fora do agente em Modo A. Sem reprodução, o máximo em A é `UNPROVEN`.
Em Modo A, o agente não declara PASS, mesmo que veja saída 0. Em Modo B, siga [llms.txt](llms.txt) (C0-15).

Em terminal, registre a evidência com `jim provar` conforme [llms.txt](llms.txt).
Só com `gauntlet`, abra [llms.txt](llms.txt) e responda com o template dele.

## Código

- Siga [CONTRATO.md](CONTRATO.md) e os arquivos congelados em [contract/](contract/).
- Divisão Python/Rust e dados de decisão seguem §§2 e 5.
- Com o Jim instalado, rode `PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -v`.
- Antes de mudar o Jim, leia o [§8 do contrato](CONTRATO.md#8-emendas) e registre decisões ali por emenda.
- Juízes cegos ([llms.txt](llms.txt)), separados do construtor, revisam toda mudança contra a suíte, `tests/diferencial` e o CI. Não elevam veredito.
