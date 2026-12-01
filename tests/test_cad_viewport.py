"""Testes unitarios para a Viewport CAD, transformacoes matematicas, Snap e Regua (ui/cad_viewport.py)."""

import math
import pytest

from ui.cad_viewport import (
    CadTool,
    CadViewportModel,
    DearPyGuiCadViewport,
    SnapMode,
    SnapResult,
    ViewportCamera,
)
from core.cad_model import CadLayerDef

def test_camera_world_to_screen_and_back():
    """Valida a conversão bidirecional Mundo (Y para cima) <-> Tela (Y para baixo)."""
    camera = ViewportCamera(
        center_world_x=500000.0,
        center_world_y=8000000.0,
        pixels_per_meter=2.0,  # 1m = 2 pixels
        viewport_width=800.0,
        viewport_height=600.0,
    )

    # 1. O centro do mundo deve cair exatamente no centro da tela (400, 300)
    sx, sy = camera.world_to_screen(500000.0, 8000000.0)
    assert math.isclose(sx, 400.0, abs_tol=1e-5)
    assert math.isclose(sy, 300.0, abs_tol=1e-5)

    # 2. Ponto a 50m a Leste (+X) e 20m ao Norte (+Y):
    # sx deve ser 400 + 50*2 = 500
    # sy deve ser 300 - 20*2 = 260 (Y de tela decrementa quando Norte cresce)
    sx_p, sy_p = camera.world_to_screen(500050.0, 8000020.0)
    assert math.isclose(sx_p, 500.0, abs_tol=1e-5)
    assert math.isclose(sy_p, 260.0, abs_tol=1e-5)

    # 3. Conversao inversa Tela -> Mundo
    wx_back, wy_back = camera.screen_to_world(500.0, 260.0)
    assert math.isclose(wx_back, 500050.0, abs_tol=1e-5)
    assert math.isclose(wy_back, 8000020.0, abs_tol=1e-5)

def test_camera_pan():
    """Testa o deslocamento por arrasto do mouse (pan)."""
    camera = ViewportCamera(
        center_world_x=100.0,
        center_world_y=200.0,
        pixels_per_meter=1.0,
        viewport_width=800.0,
        viewport_height=600.0,
    )

    # Arrastar 50px para a direita e 30px para baixo
    camera.pan_screen_delta(50.0, 30.0)
    # Mundo se desloca em oposicao: center_x -= 50, center_y -= (-30) = +30
    assert math.isclose(camera.center_x, 50.0)
    assert math.isclose(camera.center_y, 230.0)

def test_camera_zoom_at_mouse_pos():
    """Testa se o ponto sob o cursor se mantem fixo no mundo durante o zoom."""
    camera = ViewportCamera(
        center_world_x=500.0,
        center_world_y=500.0,
        pixels_per_meter=2.0,
        viewport_width=800.0,
        viewport_height=600.0,
    )

    mouse_sx = 600.0
    mouse_sy = 200.0

    # Ponto do mundo sob o cursor antes do zoom
    wx_before, wy_before = camera.screen_to_world(mouse_sx, mouse_sy)

    # Aplica zoom in de 1.5x
    camera.zoom_at_screen_pos(mouse_sx, mouse_sy, zoom_factor=1.5)

    # Ponto do mundo sob o mesmo pixel de cursor apos o zoom
    wx_after, wy_after = camera.screen_to_world(mouse_sx, mouse_sy)

    assert math.isclose(wx_before, wx_after, abs_tol=1e-4)
    assert math.isclose(wy_before, wy_after, abs_tol=1e-4)
    assert math.isclose(camera.scale, 3.0, abs_tol=1e-5)

def test_camera_zoom_extents():
    """Testa enquadramento automatico para envelope delimitador."""
    camera = ViewportCamera(viewport_width=1000.0, viewport_height=800.0)

    # Caixa de 200m de largura por 100m de altura
    min_x, max_x = 1000.0, 1200.0
    min_y, max_y = 2000.0, 2100.0

    camera.zoom_extents(min_x, min_y, max_x, max_y, margin_factor=0.90)

    # Centro deve coincidir com o centro da caixa
    assert math.isclose(camera.center_x, 1100.0, abs_tol=1e-4)
    assert math.isclose(camera.center_y, 2050.0, abs_tol=1e-4)

    # Escala deve respeitar a margem de 90%
    expected_scale_x = (1000.0 * 0.90) / 200.0  # 4.5 px/m
    expected_scale_y = (800.0 * 0.90) / 100.0   # 7.2 px/m
    assert math.isclose(camera.scale, 4.5, abs_tol=1e-4)

def test_snap_vertex_and_endpoint():
    """Testa deteccao magnetica de vertice e endpoint."""
    model = CadViewportModel(width=800.0, height=600.0, snap_tolerance_px=15.0)
    model.camera.center_x = 100.0
    model.camera.center_y = 100.0
    model.camera.scale = 1.0  # 1m = 1px

    # Linha de (100, 100) ate (200, 100)
    model.add_line_entity((100.0, 100.0), (200.0, 100.0), layer_name="0")

    # Cursor proximo ao inicio (100, 100), que na tela fica em (400, 300)
    cursor_sx = 405.0  # 5 pixels de distancia
    cursor_sy = 302.0

    snap = model.compute_snap(cursor_sx, cursor_sy)

    assert snap.active
    assert snap.snap_type in (SnapMode.ENDPOINT, SnapMode.VERTEX)
    assert math.isclose(snap.world_pos[0], 100.0, abs_tol=1e-3)
    assert math.isclose(snap.world_pos[1], 100.0, abs_tol=1e-3)

def test_snap_midpoint():
    """Testa atracao magnetica no ponto medio da aresta."""
    model = CadViewportModel(width=800.0, height=600.0, snap_tolerance_px=15.0)
    model.camera.center_x = 100.0
    model.camera.center_y = 100.0
    model.camera.scale = 1.0

    # Linha de (0, 100) ate (200, 100) -> Midpoint em (100, 100)
    model.add_line_entity((0.0, 100.0), (200.0, 100.0), layer_name="0")

    # Midpoint do mundo (100, 100) projeta exatamente na tela em (400, 300)
    cursor_sx = 403.0
    cursor_sy = 301.0

    snap = model.compute_snap(cursor_sx, cursor_sy)

    assert snap.active
    assert snap.snap_type == SnapMode.MIDPOINT
    assert math.isclose(snap.world_pos[0], 100.0, abs_tol=1e-3)
    assert math.isclose(snap.world_pos[1], 100.0, abs_tol=1e-3)

def test_snap_respects_layer_visibility():
    """Garante que entidades em camadas invisiveis ou bloqueadas nao acionem o snap."""
    model = CadViewportModel(width=800.0, height=600.0)
    model.camera.center_x = 100.0
    model.camera.center_y = 100.0
    model.camera.scale = 1.0

    model.add_layer("CAMADA_INVISIVEL")
    model.layers["CAMADA_INVISIVEL"].visible = False
    model.add_point_entity(100.0, 100.0, layer_name="CAMADA_INVISIVEL")

    snap = model.compute_snap(400.0, 300.0)
    assert not snap.active

def test_ruler_distance_azimuth_measurement():
    """Valida calculo da regua de distancia e azimute topografico em tempo real."""
    model = CadViewportModel()
    model.active_tool = CadTool.RULER_DISTANCE_AZIMUTH

    # Define o primeiro ponto da medicao
    model.active_ruler_points.append((500000.0, 8000000.0))

    # Cursor em posicao 100m a Leste (+X) e 100m ao Norte (+Y)
    current_pos = (500100.0, 8000100.0)
    m = model.get_ruler_measurement(current_pos)

    assert m["has_measurement"]
    assert math.isclose(m["distance_m"], 100.0 * math.sqrt(2), abs_tol=1e-3)
    assert math.isclose(m["azimuth_deg"], 45.0, abs_tol=1e-3)
    assert "45°00'00" in m["azimuth_str"]
    assert math.isclose(m["delta_east_m"], 100.0)
    assert math.isclose(m["delta_north_m"], 100.0)

def test_ruler_area_measurement():
    """Valida calculo da regua de area e perimetro em tempo real."""
    model = CadViewportModel()
    model.active_tool = CadTool.RULER_AREA

    # Adiciona 2 vertices fixos de um retangulo
    model.active_ruler_points.append((0.0, 0.0))
    model.active_ruler_points.append((100.0, 0.0))

    # O cursor forma o terceiro e quarto vertices temporarios
    # Para 3 pontos: triangulo (0,0), (100,0), (100,50) -> Area = 2.500 m²
    m3 = model.get_ruler_measurement((100.0, 50.0))
    assert m3["has_measurement"]
    assert math.isclose(m3["area_m2"], 2500.0, abs_tol=1e-3)
    assert math.isclose(m3["area_ha"], 0.25, abs_tol=1e-5)

    # Adiciona o 3º fixo e avalia com o 4º
    model.active_ruler_points.append((100.0, 50.0))
    m4 = model.get_ruler_measurement((0.0, 50.0))
    # Retangulo 100m x 50m = 5.000 m²
    assert math.isclose(m4["area_m2"], 5000.0, abs_tol=1e-3)
    assert math.isclose(m4["perimeter_m"], 300.0, abs_tol=1e-3)

def test_add_entities_and_bounding_box():
    """Testa adicao de entidades e calculo do envelope global."""
    model = CadViewportModel()
    model.add_point_entity(10.0, 20.0)
    model.add_line_entity((50.0, 60.0), (100.0, 150.0))

    bbox = model.get_bounding_box()
    assert bbox is not None
    min_x, min_y, max_x, max_y = bbox
    assert min_x == 10.0
    assert min_y == 20.0
    assert max_x == 100.0
    assert max_y == 150.0

def test_export_png_via_viewport_model(tmp_path):
    """Integração TASK-19C: exporta o desenho do viewport model para PNG (headless, matplotlib)."""
    model = CadViewportModel()
    model.add_point_entity(10.0, 20.0)
    model.add_line_entity((50.0, 60.0), (100.0, 150.0))

    png_file = tmp_path / "view.png"
    model.export_png(png_file)

    assert png_file.exists()
    assert png_file.stat().st_size > 0
    assert png_file.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_canvas_line_command_preview_flow():
    """TASK-24: pontos do canvas alimentam o comando ativo e limpam o preview ao concluir."""
    model = CadViewportModel()
    cad_view = DearPyGuiCadViewport(model)

    cad_view._start_tool("LINE")
    assert model.engine.active_command is not None
    assert len(model.drawing_points) == 0

    # Primeiro ponto: entra no preview, comando continua ativo
    cad_view._feed_point_to_engine(0.0, 0.0)
    assert len(model.drawing_points) == 1
    assert model.engine.active_command is not None
    assert not model.engine.active_command.is_finished

    # Segundo ponto: conclui a linha e limpa o preview
    cad_view._feed_point_to_engine(30.0, 0.0)
    assert len(model.drawing_points) == 0
    assert model.engine.active_command is None
    assert len(model.entities) == 1


def test_canvas_start_tool_clears_previous_preview():
    """TASK-24: iniciar nova ferramenta limpa o preview de pontos anterior."""
    model = CadViewportModel()
    cad_view = DearPyGuiCadViewport(model)

    cad_view._start_tool("LINE")
    cad_view._feed_point_to_engine(5.0, 5.0)
    assert len(model.drawing_points) == 1

    cad_view._start_tool("POINT")
    assert len(model.drawing_points) == 0


def test_get_canvas_local_mouse_pos_subtraction():
    """TASK-24: coordenada local do mouse = posicao absoluta - canto do canvas (crosshair exato)."""

    class _FakeDpg:
        def __init__(self, rect_min, mouse_pos):
            self.rect_min = rect_min
            self.mouse_pos = mouse_pos

        def does_item_exist(self, tag):
            return True

        def get_mouse_pos(self):
            return list(self.mouse_pos)

        def get_item_rect_min(self, tag):
            return list(self.rect_min)

    model = CadViewportModel()
    cad_view = DearPyGuiCadViewport(model)

    fake = _FakeDpg((260.0, 120.0), (510.0, 320.0))
    local = cad_view._get_canvas_local_mouse_pos(fake)

    assert local is not None
    assert math.isclose(local[0], 250.0, abs_tol=1e-5)
    assert math.isclose(local[1], 200.0, abs_tol=1e-5)


def test_keyboard_input_during_active_line_command():
    """TASK-24: enquanto LINE esta ativo, digitar coordenadas no teclado alimenta o comando."""
    model = CadViewportModel()
    cad_view = DearPyGuiCadViewport(model)

    cad_view._start_tool("LINE")
    assert model.engine.active_command is not None
    assert len(model.entities) == 0

    # Primeiro ponto via teclado (coordenada absoluta)
    cad_view._on_command_enter(None, "10,20")
    assert len(model.entities) == 0  # apenas 1 ponto, ainda nao formou segmento
    assert model.engine.active_command is not None  # comando ainda ativo

    # Segundo ponto via teclado (coordenada relativa @dx,dy a partir do ultimo ponto)
    cad_view._on_command_enter(None, "@50,-30")
    assert len(model.entities) == 1
    seg = model.entities[0]
    from core.cad_model import LineEntity
    assert isinstance(seg, LineEntity)
    assert seg.start == (10.0, 20.0, 0.0)
    assert seg.end == (60.0, -10.0, 0.0)
    assert model.engine.active_command is None  # LINE concluiu apos o segundo ponto


def test_keyboard_input_distance_during_active_line_command():
    """TASK-24: digitar apenas uma distancia usa a direcao atual (default 0 graus = leste)."""
    model = CadViewportModel()
    cad_view = DearPyGuiCadViewport(model)

    cad_view._start_tool("LINE")
    cad_view._on_command_enter(None, "0,0")  # primeiro ponto
    assert model.engine.active_command is not None

    # Digitar apenas "100" -> distancia 100 na direcao default (0 rad = leste)
    cad_view._on_command_enter(None, "100")
    assert len(model.entities) == 1
    seg = model.entities[0]
    from core.cad_model import LineEntity
    assert isinstance(seg, LineEntity)
    assert seg.start == (0.0, 0.0, 0.0)
    assert math.isclose(seg.end[0], 100.0, abs_tol=1e-5)
    assert math.isclose(seg.end[1], 0.0, abs_tol=1e-5)


def test_focus_returns_to_command_input_after_canvas_click():
    """TASK-24: apos clicar no canvas, o foco volta para a linha de comando."""
    # Este teste verifica a logica de focus (nao pode testar dpg de verdade sem janela,
    # mas garante que o codigo nao levanta excecao quando chamado sem dpg inicializado).
    model = CadViewportModel()
    cad_view = DearPyGuiCadViewport(model)

    # Sem dpg inicializado, nao deve levantar excecao
    cad_view._feed_point_to_engine(10.0, 20.0)
    assert model.engine.active_command is None  # nenhum comando ativo, apenas limpa preview
