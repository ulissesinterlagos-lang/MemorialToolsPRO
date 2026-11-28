"""Testes unitarios para o modulo de parcelamento de solo (core/subdivision.py)."""

import math
import pytest
from shapely.geometry import Point, Polygon

from core.subdivision import (
    SubdivisionCutResult,
    merge_polygons,
    remove_collinear_vertices,
    subdivide_by_parallel_cut,
    subdivide_by_pivot_cut,
    subdivide_n_lots,
)


def test_subdivide_by_parallel_cut_rectangle():
    """Testa o desmembramento de um retangulo de 100m x 50m (area = 5.000 m²).

    Desmembra um lote com area exata de 2.000 m² paralelo ao lado de 50m.
    """
    rect_coords = [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (0.0, 50.0)]
    poly = Polygon(rect_coords)

    # Segmento de referencia: lado esquerdo de (0,0) a (0,50)
    ref_seg = ((0.0, 0.0), (0.0, 50.0))

    res = subdivide_by_parallel_cut(
        polygon=poly,
        target_area=2000.0,
        reference_direction=ref_seg,
        side="lower",
    )

    assert res.is_success
    assert math.isclose(res.lot_area, 2000.0, abs_tol=1e-3)
    assert math.isclose(res.remainder_area, 3000.0, abs_tol=1e-3)

    # O corte paralelo deve ser uma linha vertical em x = 40.0
    bounds_lot = res.lot.bounds  # (minx, miny, maxx, maxy)
    assert math.isclose(bounds_lot[0], 0.0, abs_tol=1e-3)
    assert math.isclose(bounds_lot[2], 40.0, abs_tol=1e-3)

    bounds_rem = res.remainder.bounds
    assert math.isclose(bounds_rem[0], 40.0, abs_tol=1e-3)
    assert math.isclose(bounds_rem[2], 100.0, abs_tol=1e-3)


def test_subdivide_by_parallel_cut_azimuth():
    """Testa o desmembramento usando azimute de referencia (0 graus = Norte, corte horizontal)."""
    square_coords = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    poly = Polygon(square_coords)

    # Azimute 0.0 = direcao Norte -> linha de corte paralela ao Norte (corte vertical)
    res = subdivide_by_parallel_cut(
        polygon=poly,
        target_area=3500.0,
        reference_direction=0.0,
        side="lower",
    )

    assert res.is_success
    assert math.isclose(res.lot_area, 3500.0, abs_tol=1e-3)
    assert math.isclose(res.remainder_area, 6500.0, abs_tol=1e-3)


def test_subdivide_by_pivot_cut():
    """Testa o desmembramento por raio pivotado a partir da origem (0,0).

    Quadrado de 100m x 100m (area = 10.000 m²).
    Desmembra 5.000 m² (metade). O corte partindo de (0,0) deve ter angulo proximo a 45 graus.
    """
    square_coords = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    poly = Polygon(square_coords)

    res = subdivide_by_pivot_cut(
        polygon=poly,
        target_area=5000.0,
        pivot_vertex=(0.0, 0.0),
        start_angle_deg=0.0,
        end_angle_deg=90.0,
    )

    assert res.is_success
    assert math.isclose(res.lot_area, 5000.0, abs_tol=1e-2)
    assert math.isclose(res.remainder_area, 5000.0, abs_tol=1e-2)


def test_subdivide_n_lots_equal():
    """Testa a divisao de um poligono em N=5 lotes iguais de 2.000 m² cada."""
    rect_coords = [(0.0, 0.0), (200.0, 0.0), (200.0, 50.0), (0.0, 50.0)]
    poly = Polygon(rect_coords)

    lots_res = subdivide_n_lots(
        polygon=poly,
        n_lots_or_areas=5,
        reference_direction=((0.0, 0.0), (0.0, 50.0)),
    )

    assert len(lots_res) == 5

    total_calc = 0.0
    for idx, lot_res in enumerate(lots_res):
        assert math.isclose(lot_res.lot_area, 2000.0, abs_tol=1e-2)
        total_calc += lot_res.lot_area

    assert math.isclose(total_calc, 10000.0, abs_tol=1e-2)


def test_subdivide_n_lots_specified_areas():
    """Testa a divisao em lotes com areas especificadas [2000, 3000, 5000]."""
    square_coords = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    poly = Polygon(square_coords)

    specified_areas = [2000.0, 3000.0, 5000.0]
    lots_res = subdivide_n_lots(
        polygon=poly,
        n_lots_or_areas=specified_areas,
        reference_direction=90.0,  # Azimute Leste -> linha de corte horizontal
    )

    assert len(lots_res) == 3
    assert math.isclose(lots_res[0].lot_area, 2000.0, abs_tol=1e-2)
    assert math.isclose(lots_res[1].lot_area, 3000.0, abs_tol=1e-2)
    assert math.isclose(lots_res[2].lot_area, 5000.0, abs_tol=1e-2)


def test_remove_collinear_vertices():
    """Testa a remocao de vertices colineares intermediarios redundantes."""
    # Quadrado de 100x100 com vertices redundantes no meio dos lados
    poly_with_collinear = Polygon([
        (0.0, 0.0),
        (50.0, 0.0),    # Colinear em y=0
        (100.0, 0.0),
        (100.0, 50.0),  # Colinear em x=100
        (100.0, 100.0),
        (0.0, 100.0),
    ])

    cleaned_poly = remove_collinear_vertices(poly_with_collinear, tolerance=1e-4)

    # O numero de vertices no anel exterior deve ser reduzido para 5 (4 vertices + fechamento)
    ext_coords = list(cleaned_poly.exterior.coords)
    assert len(ext_coords) == 5
    assert math.isclose(cleaned_poly.area, 10000.0)


def test_merge_polygons_adjacent():
    """Testa o remembramento (fusao) de dois lotes retangulares adjacentes."""
    lote1 = Polygon([(0.0, 0.0), (50.0, 0.0), (50.0, 100.0), (0.0, 100.0)])
    lote2 = Polygon([(50.0, 0.0), (100.0, 0.0), (100.0, 100.0), (50.0, 100.0)])

    merged = merge_polygons([lote1, lote2])

    assert isinstance(merged, Polygon)
    assert math.isclose(merged.area, 10000.0, abs_tol=1e-3)

    # Verifica se os vertices internos na divisa (50,0) e (50,100) foram removidos
    ext_coords = list(merged.exterior.coords)
    assert len(ext_coords) == 5  # 4 vertices + fechamento


def test_invalid_subdivision_inputs():
    poly = Polygon([(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)])

    # Area negativa
    with pytest.raises(ValueError, match="estritamente positiva"):
        subdivide_by_parallel_cut(poly, target_area=-500.0, reference_direction=0.0)

    # Area maior que a total
    with pytest.raises(ValueError, match="nao pode ser maior ou igual"):
        subdivide_by_parallel_cut(poly, target_area=15000.0, reference_direction=0.0)

    # Numero invalido de lotes
    with pytest.raises(ValueError, match="pelo menos 2"):
        subdivide_n_lots(poly, n_lots_or_areas=1)

    # Soma de areas diferente da total
    with pytest.raises(ValueError, match="difere da area total"):
        subdivide_n_lots(poly, n_lots_or_areas=[2000.0, 2000.0])
