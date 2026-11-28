"""Testes unitarios para o modulo de MDT / TIN e Curvas de Nivel (core/dtm.py)."""

import math
from pathlib import Path
import numpy as np
import pytest

from core.dtm import (
    ContourLine,
    DigitalTerrainModel,
    DtmDxfExportOptions,
    TerrainStatistics,
)
from core.importers_points import TopoPoint
from core.vector_io import import_cad_dxf


@pytest.fixture
def inclined_plane_points() -> list[tuple[float, float, float]]:
    """Gera nuvem de pontos em um plano inclinado Z = 100 + 0.1*X + 0.2*Y.

    Dimensoes: X de 0 a 100, Y de 0 a 100.
    """
    pts = []
    for x in np.linspace(0, 100, 11):
        for y in np.linspace(0, 100, 11):
            z = 100.0 + 0.1 * x + 0.2 * y
            pts.append((float(x), float(y), float(z)))
    return pts


@pytest.fixture
def cone_hill_points() -> list[tuple[float, float, float]]:
    """Gera terreno em formato de morro conico centralizado em (50, 50).

    Cota do topo = 150m, base em Z = 100m. Raio = 40m.
    """
    pts = []
    cx, cy = 50.0, 50.0
    r_max = 40.0

    for x in np.linspace(0, 100, 21):
        for y in np.linspace(0, 100, 21):
            dist = math.hypot(x - cx, y - cy)
            if dist <= r_max:
                z = 100.0 + (50.0 * (1.0 - (dist / r_max)))
            else:
                z = 100.0
            pts.append((float(x), float(y), float(z)))
    return pts


def test_dtm_creation_and_triangulation(inclined_plane_points):
    dtm = DigitalTerrainModel(inclined_plane_points)

    assert dtm.num_vertices == 121  # 11 x 11
    assert dtm.num_triangles > 100
    assert dtm.delaunay is not None


def test_dtm_with_topopoints():
    points = [
        TopoPoint("P1", 0.0, 0.0, 10.0),
        TopoPoint("P2", 100.0, 0.0, 20.0),
        TopoPoint("P3", 100.0, 100.0, 30.0),
        TopoPoint("P4", 0.0, 100.0, 20.0),
    ]
    dtm = DigitalTerrainModel(points)
    assert dtm.num_vertices == 4
    assert dtm.num_triangles == 2


def test_dtm_interpolation_exact_inclined_plane(inclined_plane_points):
    """Testa a precisao da interpolacao baricentrica sobre plano inclinado matematico."""
    dtm = DigitalTerrainModel(inclined_plane_points)

    # Pontos de teste arbitrarios no interior do retangulo
    test_queries = [
        (25.0, 35.0),
        (50.0, 50.0),
        (12.34, 87.65),
        (75.5, 20.2),
    ]

    for qx, qy in test_queries:
        expected_z = 100.0 + 0.1 * qx + 0.2 * qy
        calc_z = dtm.interpolate_elevation(qx, qy)
        assert calc_z is not None
        assert math.isclose(calc_z, expected_z, abs_tol=1e-3)


def test_dtm_interpolation_outside_bounds(inclined_plane_points):
    dtm = DigitalTerrainModel(inclined_plane_points)

    # Ponto fora do dominio do MDT deve retornar None
    assert dtm.interpolate_elevation(-10.0, 50.0) is None
    assert dtm.interpolate_elevation(150.0, 50.0) is None


def test_dtm_interpolate_grid(inclined_plane_points):
    dtm = DigitalTerrainModel(inclined_plane_points)

    gx = np.array([[20.0, 40.0], [60.0, 80.0]])
    gy = np.array([[20.0, 20.0], [60.0, 60.0]])

    gz = dtm.interpolate_grid(gx, gy)
    assert gz.shape == (2, 2)
    assert not np.isnan(gz).any()

    expected_00 = 100.0 + 0.1 * 20.0 + 0.2 * 20.0
    assert math.isclose(gz[0, 0], expected_00, abs_tol=1e-3)


def test_dtm_with_breaklines():
    # Quadrado base com crista elevada cortando no meio
    base_points = [
        (0.0, 0.0, 100.0),
        (100.0, 0.0, 100.0),
        (100.0, 100.0, 100.0),
        (0.0, 100.0, 100.0),
    ]
    # Breakline de crista elevada
    ridge_breakline = [
        (0.0, 50.0, 120.0),
        (50.0, 50.0, 125.0),
        (100.0, 50.0, 120.0),
    ]

    dtm = DigitalTerrainModel(
        points=base_points,
        breaklines=[ridge_breakline],
        breakline_densify_interval=10.0,
    )

    assert dtm.num_vertices > 7

    # Interpolacao exatamente sobre a crista deve refletir cota alta (~125m)
    z_ridge = dtm.interpolate_elevation(50.0, 50.0)
    assert z_ridge is not None
    assert math.isclose(z_ridge, 125.0, abs_tol=1e-1)


def test_dtm_max_edge_length_filtering():
    # Pontos concentrados e um outlier muito distante
    pts = [
        (0.0, 0.0, 10.0),
        (10.0, 0.0, 10.0),
        (10.0, 10.0, 10.0),
        (0.0, 10.0, 10.0),
        (500.0, 500.0, 10.0),  # Muito distante
    ]
    dtm_filtered = DigitalTerrainModel(pts, max_edge_length=50.0)
    # O triangulo ligado ao ponto distante deve ter sido descartado
    for tri in dtm_filtered.triangles:
        coords = dtm_filtered.vertices_xyz[tri]
        for i in range(3):
            p_a = coords[i][:2]
            p_b = coords[(i + 1) % 3][:2]
            assert math.hypot(p_b[0] - p_a[0], p_b[1] - p_a[1]) <= 50.0


def test_dtm_statistics(inclined_plane_points):
    dtm = DigitalTerrainModel(inclined_plane_points)
    stats = dtm.compute_statistics()

    assert math.isclose(stats.min_elevation, 100.0, abs_tol=1e-2)
    assert math.isclose(stats.max_elevation, 130.0, abs_tol=1e-2)  # 100 + 0.1*100 + 0.2*100 = 130
    assert math.isclose(stats.area_2d_m2, 10000.0, abs_tol=1.0)
    # Area 3D deve ser estritamente maior que a 2D por causa da inclinacao
    assert stats.area_3d_m2 > stats.area_2d_m2
    # Declividade calculada deve ser proxima a arctan(hypot(0.1, 0.2)) = arctan(0.2236) ~= 12.6°
    expected_slope = math.degrees(math.atan(math.hypot(0.1, 0.2)))
    assert math.isclose(stats.mean_slope_degrees, expected_slope, abs_tol=1.0)


def test_contour_generation_inclined_plane(inclined_plane_points):
    dtm = DigitalTerrainModel(inclined_plane_points)

    # Curvas a cada 2m com mestras a cada 10m
    contours = dtm.generate_contours(interval=2.0, index_interval=10.0, smooth=False)

    assert len(contours) > 0

    elevations = [c.elevation for c in contours]
    # Cotas devem variar de 100 a 130
    assert min(elevations) >= 100.0
    assert max(elevations) <= 130.0

    # Verifica classificacao correta de mestras
    for c in contours:
        if math.isclose(c.elevation % 10.0, 0.0, abs_tol=1e-4) or math.isclose(c.elevation % 10.0, 10.0, abs_tol=1e-4):
            assert c.is_index
        else:
            assert not c.is_index


def test_contour_generation_cone_hill(cone_hill_points):
    """Testa curvas de nivel em terreno conico (devem gerar aneis fechados concentricos)."""
    dtm = DigitalTerrainModel(cone_hill_points)

    contours = dtm.generate_contours(interval=5.0, index_interval=20.0, smooth=True)

    assert len(contours) > 0

    # Pelo menos algumas curvas devem ser fechadas (aneis ao redor do morro)
    closed_contours = [c for c in contours if c.is_closed]
    assert len(closed_contours) > 0

    for c in closed_contours:
        # Primeiro e ultimo ponto devem coincidir
        assert math.isclose(c.points[0][0], c.points[-1][0], abs_tol=1e-2)
        assert math.isclose(c.points[0][1], c.points[-1][1], abs_tol=1e-2)


def test_contour_smoothing_chaikin():
    # Triangulo fechado simples
    raw_poly = [(0.0, 0.0, 10.0), (10.0, 0.0, 10.0), (5.0, 10.0, 10.0), (0.0, 0.0, 10.0)]
    smoothed = DigitalTerrainModel._smooth_chaikin(raw_poly, iterations=2, is_closed=True)

    # Suavizacao deve gerar mais vertices que o original
    assert len(smoothed) > len(raw_poly)
    # Todos os pontos preservam a cota Z = 10.0
    for pt in smoothed:
        assert math.isclose(pt[2], 10.0)


def test_dxf_export_and_layer_verification(tmp_path: Path, cone_hill_points):
    dtm = DigitalTerrainModel(cone_hill_points)
    contours = dtm.generate_contours(interval=5.0, index_interval=10.0)

    dxf_file = tmp_path / "terreno_mdt.dxf"

    dtm.export_dxf(
        filepath=dxf_file,
        contours=contours,
        options=DtmDxfExportOptions(
            export_triangles=True,
            export_index_contours=True,
            export_intermediate_contours=True,
            export_contour_labels=True,
        ),
    )

    assert dxf_file.exists()
    assert dxf_file.stat().st_size > 0

    # Importa o DXF gerado e verifica camadas tecnicas
    res = import_cad_dxf(dxf_file)
    expected_layers = {"MDT_TRIANGULOS", "CURVAS_MESTRAS", "CURVAS_INTERMEDIARIAS", "CURVAS_TEXTOS"}
    assert expected_layers.issubset(set(res.layers_found))

    # Verifica se os rotulos de cota foram inseridos
    assert len(res.texts) > 0
    cota_texts = [t["text"] for t in res.texts if t["layer"] == "CURVAS_TEXTOS"]
    assert len(cota_texts) > 0


def test_insufficient_points_error():
    with pytest.raises(ValueError, match="no minimo 3 pontos"):
        DigitalTerrainModel([(0.0, 0.0, 10.0), (10.0, 10.0, 10.0)])
