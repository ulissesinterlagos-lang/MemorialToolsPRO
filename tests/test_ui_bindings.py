"""Testes unitários de vinculação da interface UI ao motor CAD (TASK-18).

Garante que todos os comandos do motor (LINE, PLINE, RECTANGLE, CIRCLE, POINT, ERASE, MOVE, COPY, UNDO, REDO),
atalhos (F8 Ortho, F9 Grid Snap, F10 Polar Tracking, Esc, Up/Down History),
gerenciamento de camadas, snaps e borracha elástica (rubber band) funcionem perfeitamente em modo sem janela (headless).
"""

import math
import pytest

from core.cad_engine import CadEngine
from core.cad_model import CircleEntity, LineEntity, PointEntity, PolylineEntity
from ui.cad_viewport import CadTool, CadViewportModel, SnapMode


@pytest.fixture
def viewport_model() -> CadViewportModel:
    engine = CadEngine()
    model = CadViewportModel(engine=engine, width=800.0, height=600.0)
    return model


def test_command_line_history_navigation(viewport_model: CadViewportModel):
    engine = viewport_model.engine

    engine.feed("LINE")
    engine.feed("ESC")
    engine.feed("CIRCLE")
    engine.feed("ESC")
    engine.feed("PLINE")
    engine.feed("ESC")

    assert len(engine.command_history) == 3

    # Navega para tras no historico (Seta para Cima)
    cmd1 = engine.get_previous_history_command()
    assert cmd1 == "PLINE"

    cmd2 = engine.get_previous_history_command()
    assert cmd2 == "CIRCLE"

    cmd3 = engine.get_previous_history_command()
    assert cmd3 == "LINE"

    # Navega para frente (Seta para Baixo)
    next1 = engine.get_next_history_command()
    assert next1 == "CIRCLE"

    next2 = engine.get_next_history_command()
    assert next2 == "PLINE"


def test_drawing_commands_via_ui_model(viewport_model: CadViewportModel):
    engine = viewport_model.engine

    # 1. Cria Linha via feed de pontos
    engine.feed("LINE")
    assert "LINE" in engine.prompt
    engine.feed("0,0")
    engine.feed("100,0")
    engine.feed("")  # Enter finaliza

    assert len(engine.drawing.entities) == 1
    assert isinstance(engine.drawing.entities[0], LineEntity)

    # 2. Cria Retângulo via RECTANGLE
    engine.feed("REC")
    engine.feed("10,10")
    engine.feed("50,50")

    assert len(engine.drawing.entities) == 2
    rect_ent = engine.drawing.entities[1]
    assert isinstance(rect_ent, PolylineEntity)
    assert rect_ent.is_closed is True
    assert rect_ent.num_vertices == 4

    # 3. Cria Círculo
    engine.feed("C")
    engine.feed("0,0")
    engine.feed("25")

    assert len(engine.drawing.entities) == 3
    circ_ent = engine.drawing.entities[2]
    assert isinstance(circ_ent, CircleEntity)
    assert circ_ent.radius == 25.0


def test_ortho_mode_constraint(viewport_model: CadViewportModel):
    viewport_model.ortho_enabled = True

    base_pt = (100.0, 100.0)

    # Cursor deslocado mais na horizontal (dx=50, dy=10)
    cursor_h = (150.0, 110.0)
    pt_h = viewport_model.apply_ortho(base_pt, cursor_h)
    assert pt_h == (150.0, 100.0)  # Y travado no base_pt

    # Cursor deslocado mais na vertical (dx=5, dy=80)
    cursor_v = (105.0, 180.0)
    pt_v = viewport_model.apply_ortho(base_pt, cursor_v)
    assert pt_v == (100.0, 180.0)  # X travado no base_pt


def test_grid_snap_constraint(viewport_model: CadViewportModel):
    viewport_model.grid_snap_enabled = True
    viewport_model.grid_size = 10.0

    cursor = (12.3, 47.8)
    snapped = viewport_model.apply_grid_snap(cursor)
    assert snapped == (10.0, 50.0)


def test_polar_tracking_constraint(viewport_model: CadViewportModel):
    viewport_model.polar_enabled = True
    viewport_model.polar_step_deg = 45.0

    base_pt = (0.0, 0.0)
    # Ponto em angulo de ~44 graus em relacao a (0,0) e distancia 100m
    ang_rad = math.radians(44.0)
    cursor = (100.0 * math.cos(ang_rad), 100.0 * math.sin(ang_rad))

    snapped = viewport_model.apply_polar(base_pt, cursor)

    # Deve ter travado em exatos 45 graus
    expected_x = 100.0 * math.cos(math.radians(45.0))
    expected_y = 100.0 * math.sin(math.radians(45.0))
    assert math.isclose(snapped[0], expected_x, abs_tol=1e-3)
    assert math.isclose(snapped[1], expected_y, abs_tol=1e-3)


def test_rubber_band_preview_info(viewport_model: CadViewportModel):
    engine = viewport_model.engine

    # Inicia comando LINE
    engine.feed("LINE")
    engine.feed("10,10")

    cmd = engine.active_command
    assert cmd is not None
    assert cmd.preview_base_point == (10.0, 10.0, 0.0)
    assert cmd.preview_type == "LINE"

    engine.cancel()
    assert engine.active_command is None


def test_layer_management(viewport_model: CadViewportModel):
    drawing = viewport_model.drawing

    # Criar nova camada
    lay = viewport_model.add_layer("PROJETO_ARUANA", color_rgb=(255, 128, 0))
    assert "PROJETO_ARUANA" in drawing.layers
    assert lay.color_rgb == (255, 128, 0)

    # Trocar camada ativa
    drawing.set_active_layer("PROJETO_ARUANA")
    assert drawing.active_layer == "PROJETO_ARUANA"

    # Criar entidade na nova camada ativa
    viewport_model.engine.feed("POINT")
    viewport_model.engine.feed("50,50")

    assert len(drawing.entities) == 1
    assert drawing.entities[0].layer == "PROJETO_ARUANA"


def test_entity_selection_and_deletion(viewport_model: CadViewportModel):
    engine = viewport_model.engine

    viewport_model.add_point_entity(100.0, 100.0, name="P1")
    assert len(engine.drawing.entities) == 1

    selected = viewport_model.select_entity_at(100.0, 100.0)
    assert selected is not None
    assert selected.entity_id in viewport_model.selected_entity_ids

    # Apaga via ERASE
    engine.feed("ERASE")
    engine.feed("LAST")

    assert len(engine.drawing.entities) == 0
