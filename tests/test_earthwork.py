"""Testes unitarios para o modulo de calculo de volumes e perfis topograficos (core/earthwork.py)."""

import math
from pathlib import Path
import numpy as np
import pytest

from core.dtm import DigitalTerrainModel
from core.earthwork import (
    CrossSection,
    LongitudinalProfile,
    VolumeResult,
    _prism_volume_single_triangle,
    calculate_volume_by_sections,
    calculate_volume_dtm_vs_dtm,
    calculate_volume_dtm_vs_plateau,
    export_cross_sections_dxf,
    export_profile_dxf,
    extract_cross_sections,
    extract_longitudinal_profile,
)


@pytest.fixture
def flat_dtm_100() -> DigitalTerrainModel:
    """DTM plano de 100m x 100m com cota constante Z = 100.0m."""
    pts = [
        (0.0, 0.0, 100.0),
        (100.0, 0.0, 100.0),
        (100.0, 100.0, 100.0),
        (0.0, 100.0, 100.0),
        (50.0, 50.0, 100.0),
    ]
    return DigitalTerrainModel(pts)


@pytest.fixture
def inclined_dtm() -> DigitalTerrainModel:
    """DTM inclinado 100m x 100m com Z variando linearmente de 90m (X=0) a 110m (X=100)."""
    pts = []
    for x in np.linspace(0, 100, 11):
        for y in np.linspace(0, 100, 11):
            z = 90.0 + 0.2 * x  # x=0 -> 90, x=100 -> 110
            pts.append((float(x), float(y), float(z)))
    return DigitalTerrainModel(pts)


def test_prism_volume_single_triangle_pure_cut():
    # Triangulo com area 50 m2 (base=10, altura=10)
    p1, p2, p3 = (0.0, 0.0), (10.0, 0.0), (0.0, 10.0)
    dz1, dz2, dz3 = 2.0, 4.0, 6.0  # Todos positivos (Corte)

    c_vol, f_vol, c_area, f_area = _prism_volume_single_triangle(p1, p2, p3, dz1, dz2, dz3)

    assert math.isclose(c_area, 50.0, abs_tol=1e-5)
    assert math.isclose(f_area, 0.0, abs_tol=1e-5)
    assert math.isclose(f_vol, 0.0, abs_tol=1e-5)
    # Volume = 50 * (2 + 4 + 6) / 3 = 50 * 4 = 200 m3
    assert math.isclose(c_vol, 200.0, abs_tol=1e-5)


def test_prism_volume_single_triangle_pure_fill():
    p1, p2, p3 = (0.0, 0.0), (10.0, 0.0), (0.0, 10.0)
    dz1, dz2, dz3 = -3.0, -3.0, -3.0  # Todos negativos (Aterro)

    c_vol, f_vol, c_area, f_area = _prism_volume_single_triangle(p1, p2, p3, dz1, dz2, dz3)

    assert math.isclose(c_area, 0.0, abs_tol=1e-5)
    assert math.isclose(f_area, 50.0, abs_tol=1e-5)
    assert math.isclose(c_vol, 0.0, abs_tol=1e-5)
    # Volume = 50 * |-3| = 150 m3
    assert math.isclose(f_vol, 150.0, abs_tol=1e-5)


def test_prism_volume_single_triangle_mixed_signs():
    p1, p2, p3 = (0.0, 0.0), (10.0, 0.0), (0.0, 10.0)
    dz1, dz2, dz3 = -2.0, -2.0, 4.0  # Misto: 2 vertices em aterro, 1 em corte

    c_vol, f_vol, c_area, f_area = _prism_volume_single_triangle(p1, p2, p3, dz1, dz2, dz3)

    assert c_vol > 0.0
    assert f_vol > 0.0
    assert math.isclose(c_area + f_area, 50.0, abs_tol=1e-4)


def test_calculate_volume_dtm_vs_plateau_cut(flat_dtm_100):
    # DTM plano Z=100m vs Plato Z=90m -> Corte puro de 10m de altura sobre 10.000m² = 100.000 m³
    res = calculate_volume_dtm_vs_plateau(flat_dtm_100, plateau_elevation=90.0)

    assert math.isclose(res.cut_volume_m3, 100000.0, abs_tol=1e-2)
    assert math.isclose(res.fill_volume_m3, 0.0, abs_tol=1e-2)
    assert math.isclose(res.net_volume_m3, 100000.0, abs_tol=1e-2)
    assert math.isclose(res.total_area_m2, 10000.0, abs_tol=1e-2)


def test_calculate_volume_dtm_vs_plateau_fill(flat_dtm_100):
    # DTM plano Z=100m vs Plato Z=110m -> Aterro puro de 10m de altura = 100.000 m³
    res = calculate_volume_dtm_vs_plateau(flat_dtm_100, plateau_elevation=110.0)

    assert math.isclose(res.cut_volume_m3, 0.0, abs_tol=1e-2)
    assert math.isclose(res.fill_volume_m3, 100000.0, abs_tol=1e-2)
    assert math.isclose(res.net_volume_m3, -100000.0, abs_tol=1e-2)


def test_calculate_volume_dtm_vs_plateau_inclined(inclined_dtm):
    # DTM inclinado Z de 90 a 110 vs Plato Z=100 -> Metade corte, metade aterro
    res = calculate_volume_dtm_vs_plateau(inclined_dtm, plateau_elevation=100.0)

    assert math.isclose(res.cut_volume_m3, res.fill_volume_m3, rel_tol=1e-2)
    assert math.isclose(res.net_volume_m3, 0.0, abs_tol=1e-1)
    assert math.isclose(res.cut_area_m2, 5000.0, rel_tol=1e-2)
    assert math.isclose(res.fill_area_m2, 5000.0, rel_tol=1e-2)


def test_calculate_volume_dtm_vs_plateau_with_boundary(flat_dtm_100):
    # Boundary retangular parcial 50m x 50m (area = 2.500 m²)
    boundary = [(0.0, 0.0), (50.0, 0.0), (50.0, 50.0), (0.0, 50.0)]
    res = calculate_volume_dtm_vs_plateau(
        flat_dtm_100,
        plateau_elevation=90.0,
        boundary_polygon=boundary,
    )

    # Volume de corte esperado = 2.500 m² * 10m = 25.000 m³
    assert math.isclose(res.cut_volume_m3, 25000.0, abs_tol=1.0)
    assert math.isclose(res.total_area_m2, 2500.0, abs_tol=1.0)


def test_calculate_volume_dtm_vs_dtm(flat_dtm_100):
    # Projeto plano Z=95m
    pts_proj = [
        (0.0, 0.0, 95.0),
        (100.0, 0.0, 95.0),
        (100.0, 100.0, 95.0),
        (0.0, 100.0, 95.0),
    ]
    dtm_proj = DigitalTerrainModel(pts_proj)

    res = calculate_volume_dtm_vs_dtm(dtm_primitive=flat_dtm_100, dtm_project=dtm_proj)

    # Volume de corte esperado = 10.000 m² * (100 - 95) = 50.000 m³
    assert math.isclose(res.cut_volume_m3, 50000.0, abs_tol=10.0)
    assert math.isclose(res.fill_volume_m3, 0.0, abs_tol=1e-1)


def test_extract_longitudinal_profile(inclined_dtm):
    # Eixo diagonal de (0,50) a (100,50) - comprimento 100m
    alignment = [(0.0, 50.0), (100.0, 50.0)]

    profile = extract_longitudinal_profile(
        alignment_points=alignment,
        dtm_primitive=inclined_dtm,
        station_interval=20.0,
        alignment_name="Eixo Principal Teste",
    )

    assert profile.alignment_name == "Eixo Principal Teste"
    assert math.isclose(profile.total_length, 100.0)
    assert len(profile.points) == 6  # Estacas 0, 20, 40, 60, 80, 100

    # Cotas devem ir de 90m ate 110m
    assert math.isclose(profile.points[0].z_primitive, 90.0, abs_tol=1e-3)
    assert math.isclose(profile.points[-1].z_primitive, 110.0, abs_tol=1e-3)
    assert math.isclose(profile.min_z, 90.0, abs_tol=1e-3)
    assert math.isclose(profile.max_z, 110.0, abs_tol=1e-3)


def test_extract_cross_sections_and_volume_by_sections(flat_dtm_100):
    alignment = [(0.0, 50.0), (100.0, 50.0)]

    pts_proj = [
        (0.0, 0.0, 90.0),
        (100.0, 0.0, 90.0),
        (100.0, 100.0, 90.0),
        (0.0, 100.0, 90.0),
    ]
    dtm_proj = DigitalTerrainModel(pts_proj)

    sections = extract_cross_sections(
        alignment_points=alignment,
        dtm_primitive=flat_dtm_100,
        dtm_project=dtm_proj,
        station_interval=20.0,
        left_width=10.0,
        right_width=10.0,
        sample_step=1.0,
    )

    assert len(sections) == 6
    for sec in sections:
        # Cada secao tem 20m de largura (left=10, right=10) e 10m de altura de corte (100 - 90)
        # Area de corte da secao = 20m * 10m = 200 m²
        assert math.isclose(sec.cut_area_m2, 200.0, abs_tol=1e-1)
        assert math.isclose(sec.fill_area_m2, 0.0, abs_tol=1e-1)

    res_sec = calculate_volume_by_sections(sections)
    # Volume total pelas secoes = 200 m² * 100m = 20.000 m³ (faixa de 20m ao longo dos 100m de eixo)
    assert math.isclose(res_sec.cut_volume_m3, 20000.0, abs_tol=10.0)


def test_export_profile_and_sections_dxf(tmp_path: Path, inclined_dtm):
    alignment = [(0.0, 50.0), (100.0, 50.0)]
    profile = extract_longitudinal_profile(
        alignment_points=alignment,
        dtm_primitive=inclined_dtm,
        station_interval=20.0,
    )

    prof_file = tmp_path / "perfil.dxf"
    export_profile_dxf(profile, prof_file)
    assert prof_file.exists()
    assert prof_file.stat().st_size > 0

    sections = extract_cross_sections(
        alignment_points=alignment,
        dtm_primitive=inclined_dtm,
        station_interval=20.0,
    )

    sec_file = tmp_path / "secoes.dxf"
    export_cross_sections_dxf(sections, sec_file)
    assert sec_file.exists()
    assert sec_file.stat().st_size > 0
