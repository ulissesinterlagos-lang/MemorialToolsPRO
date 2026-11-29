"""Testes de auditoria completa, integridade de modulos e otimizacao de performance."""

import importlib
import math
import sys
import time
import pytest

from ui.cad_viewport import CadEntity, CadViewportModel, DearPyGuiCadViewport, ViewportCamera, is_dpg_initialized


def test_no_circular_imports():
    """Garante que todos os modulos em core/ e ui/ possam ser importados sem dependencia circular."""
    modules_to_test = [
        "core.geodesy",
        "core.importers_points",
        "core.sigef_ods",
        "core.memorial",
        "core.vector_io",
        "core.subdivision",
        "core.traverse",
        "core.dtm",
        "core.earthwork",
        "core.drawing_layout",
        "ui.cad_viewport",
        "ui.dialogs",
        "main",
    ]

    for mod_name in modules_to_test:
        mod = importlib.import_module(mod_name)
        assert mod is not None


def test_frustum_culling_performance():
    """Testa se o calculo do envelope visivel (frustum) descarta corretamente entidades fora da tela."""
    model = CadViewportModel(width=1000.0, height=800.0)
    # Camera centrada em (500000, 8000000) com escala de 1 px/m -> Tela cobre 1000m x 800m
    model.camera.center_x = 500000.0
    model.camera.center_y = 8000000.0
    model.camera.scale = 1.0

    w_min_x, w_min_y, w_max_x, w_max_y = model.camera.get_visible_world_bounds()

    # Ponto no centro -> DEVE estar dentro
    assert w_min_x <= 500000.0 <= w_max_x
    assert w_min_y <= 8000000.0 <= w_max_y

    # Ponto a 10 km de distancia -> DEVE estar fora
    outside_x = 510000.0
    outside_y = 8010000.0
    assert outside_x > w_max_x
    assert outside_y > w_max_y


def test_snap_speed_with_large_point_cloud():
    """Garante que o calculo de snap seja executado rapidamente mesmo com 5.000 pontos."""
    model = CadViewportModel(width=800.0, height=600.0)
    model.camera.center_x = 1000.0
    model.camera.center_y = 1000.0
    model.camera.scale = 2.0

    # Adiciona 5.000 pontos em grade
    for i in range(5000):
        gx = 1000.0 + (i % 100) * 10.0
        gy = 1000.0 + (i // 100) * 10.0
        model.add_point_entity(gx, gy, 100.0, layer_name="VERTICES")

    # Coordenada de tela no centro (400, 300) que corresponde a (1000, 1000)
    t0 = time.perf_counter()
    snap = model.compute_snap(400.0, 300.0)
    elapsed = time.perf_counter() - t0

    assert snap.active
    assert math.isclose(snap.world_pos[0], 1000.0, abs_tol=1e-3)
    assert math.isclose(snap.world_pos[1], 1000.0, abs_tol=1e-3)
    assert elapsed < 1.0  # Limiar seguro para ambientes CI virtualizados


def test_dearpygui_viewport_integration_attributes():
    """Garante que DearPyGuiCadViewport possua todas as tags e componentes necessarios para a UI."""
    model = CadViewportModel(width=800.0, height=600.0)
    cad_view = DearPyGuiCadViewport(model)

    assert hasattr(cad_view, "tag_drawlist")
    assert hasattr(cad_view, "tag_status_coords")
    assert hasattr(cad_view, "tag_status_measure")
    assert hasattr(cad_view, "tag_status_snap")
    assert cad_view.tag_status_coords == "cad_status_coords"
    assert cad_view.tag_status_measure == "cad_status_measure"
    assert cad_view.tag_status_snap == "cad_status_snap"
