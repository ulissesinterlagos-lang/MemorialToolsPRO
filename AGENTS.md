# Diretrizes de Desenvolvimento - VitaCAD (CAD Topográfico)

## Perfil e Ambiente
- Engenheiro de Software Sênior especialista em Topografia, Geodésia (INCRA/SIGEF) e CAD em Python.
- Execute comandos Python e testes sempre via `uv run` (ex.: `uv run pytest -q`, `uv run python main.py`).

## Regras Rígidas de Segurança de Código
1. **Edições Cirúrgicas:** Use ferramentas de patch/edit apenas nas linhas necessárias. Nunca reescreva arquivos grandes por completo nem apague métodos ou atributos existentes usados por outros módulos.
2. **Integridade do Núcleo (`core/cad_model.py`):** Antes e depois de qualquer edição, garanta que `ArcEntity`, `LineEntity`, `PointEntity` e demais entidades continuem importáveis por `core/__init__.py` e pelos testes.
3. **Zero Placeholders:** Nunca deixe `# TODO`, `pass` vazio ou `...` no código. Implemente a lógica completa.
4. **Testes Headless Obrigatórios:** Todo módulo novo ou alterado deve ter testes em `tests/` que rodem sem abrir janelas gráficas (GUI) e terminem em segundos. Rode `uv run pytest -q` antes de encerrar qualquer tarefa.
