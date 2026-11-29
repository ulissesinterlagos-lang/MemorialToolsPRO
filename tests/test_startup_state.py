"""Testes unitarios para validar o estado inicial limpo do software CAD (TASK-15).

Verifica se a aplicacao inicia sem poligonais, vertices ou entidades demonstrativas,
garantindo que o canvas esteja totalmente vazio na inicializacao sem depender
da abertura de janelas DearPyGui.
"""

from main import TopoCadApp
from ui.cad_viewport import CadViewportModel


def test_initial_application_state_is_empty():
    """Valida que TopoCadApp inicia com modelo de dados totalmente vazio."""
    app = TopoCadApp()

    # Nao deve conter nenhuma entidade de demonstracao (M-01 a M-05)
    assert len(app.viewport_model.entities) == 0

    # Nao deve conter pontos de medicao ativos
    assert len(app.viewport_model.active_ruler_points) == 0
    assert len(app.viewport_model.drawing_points) == 0

    # Bounding box deve ser None quando vazio
    assert app.viewport_model.get_bounding_box() is None


def test_zoom_extents_empty_canvas_safe_reset():
    """Valida que chamar Zoom Extents em um canvas vazio reseta a vista com seguranca sem erro."""
    app = TopoCadApp()

    # Deve retornar False indicando ausencia de entidades delimitadoras, sem lancar excecao
    result = app.viewport_model.zoom_extents()
    assert result is False

    # A camera deve ter sido resetada para coordenadas padrao seguras
    assert app.viewport_model.camera.center_x == 0.0
    assert app.viewport_model.camera.center_y == 0.0
    assert app.viewport_model.camera.scale > 0.0


def test_new_project_clears_canvas():
    """Valida que a funcao _on_new_project limpa o canvas e nao recarrega dados demonstrativos."""
    app = TopoCadApp()

    # Adiciona dados manuais
    app.viewport_model.add_point_entity(100.0, 200.0, 50.0, layer_name="VERTICES", name="P_TESTE")
    assert len(app.viewport_model.entities) == 1

    # Executa Novo Projeto
    app._on_new_project()

    # Deve voltar a ficar totalmente vazio
    assert len(app.viewport_model.entities) == 0
    assert app.viewport_model.get_bounding_box() is None
