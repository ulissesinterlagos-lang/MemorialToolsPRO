"""Testes unitarios para o modulo geodesico e topografico (core/geodesy.py)."""

import math
import numpy as np
import pytest

from core.geodesy import (
    PTLOrigin,
    LocalTopographicPlane,
    calculate_azimuth,
    calculate_bearing,
    calculate_horizontal_distance,
    calculate_slope_distance,
    decimal_to_dms,
    dms_to_decimal,
    format_bearing,
    format_dms,
    geodetic_to_utm,
    get_utm_epsg_for_longitude,
    polygon_area_and_perimeter,
    utm_to_geodetic,
)


def test_dms_conversions():
    # Teste 45° 30' 30"
    d, m, s = decimal_to_dms(45.50833333333333)
    assert d == 45
    assert m == 30
    assert math.isclose(s, 30.0, abs_tol=1e-3)

    back_dec = dms_to_decimal(d, m, s)
    assert math.isclose(back_dec, 45.50833333333333, abs_tol=1e-6)

    # Teste com valor negativo
    d_neg, m_neg, s_neg = decimal_to_dms(-23.55052)
    assert d_neg == -23
    assert m_neg == 33
    assert math.isclose(s_neg, 1.872, abs_tol=1e-2)

    # Formatacao
    formatted = format_dms(125.50416666666666, decimals=2)
    assert "125°30'15.00\"" in formatted


def test_calculate_azimuth():
    # Norte
    assert math.isclose(calculate_azimuth(100.0, 100.0, 100.0, 200.0), 0.0, abs_tol=1e-6)
    # Leste
    assert math.isclose(calculate_azimuth(100.0, 100.0, 200.0, 100.0), 90.0, abs_tol=1e-6)
    # Sul
    assert math.isclose(calculate_azimuth(100.0, 100.0, 100.0, 0.0), 180.0, abs_tol=1e-6)
    # Oeste
    assert math.isclose(calculate_azimuth(100.0, 100.0, 0.0, 100.0), 270.0, abs_tol=1e-6)
    # Diagonal 1º quadrante (45 deg)
    assert math.isclose(calculate_azimuth(0.0, 0.0, 10.0, 10.0), 45.0, abs_tol=1e-6)
    # Diagonal 4º quadrante (315 deg)
    assert math.isclose(calculate_azimuth(0.0, 0.0, -10.0, 10.0), 315.0, abs_tol=1e-6)


def test_calculate_bearing():
    # 1º quadrante (45° NE)
    rumo, quad = calculate_bearing(45.0)
    assert math.isclose(rumo, 45.0)
    assert quad == "NE"
    assert "45°00'00.00\" NE" in format_bearing(45.0)

    # 2º quadrante (135° -> 45° SE)
    rumo, quad = calculate_bearing(135.0)
    assert math.isclose(rumo, 45.0)
    assert quad == "SE"

    # 3º quadrante (225° -> 45° SW)
    rumo, quad = calculate_bearing(225.0)
    assert math.isclose(rumo, 45.0)
    assert quad == "SW"

    # 4º quadrante (315° -> 45° NW)
    rumo, quad = calculate_bearing(315.0)
    assert math.isclose(rumo, 45.0)
    assert quad == "NW"

    # Pontos Cardeais puros
    assert calculate_bearing(0.0) == (0.0, "N")
    assert calculate_bearing(90.0) == (90.0, "E")
    assert calculate_bearing(180.0) == (0.0, "S")
    assert calculate_bearing(270.0) == (90.0, "W")


def test_distances():
    h_dist = calculate_horizontal_distance(0.0, 0.0, 300.0, 400.0)
    assert math.isclose(h_dist, 500.0, abs_tol=1e-6)

    s_dist = calculate_slope_distance(0.0, 0.0, 0.0, 300.0, 400.0, 1200.0)
    assert math.isclose(s_dist, 1300.0, abs_tol=1e-6)


def test_polygon_area_and_perimeter():
    # Retangulo 100 x 50 = 5000 m2, perimetro 300 m
    poly = [
        (0.0, 0.0),
        (100.0, 0.0),
        (100.0, 50.0),
        (0.0, 50.0),
    ]
    area, perim = polygon_area_and_perimeter(poly)
    assert math.isclose(area, 5000.0, abs_tol=1e-6)
    assert math.isclose(perim, 300.0, abs_tol=1e-6)

    # Triangulo com coordenadas fechadas explicitamente
    tri = [
        (0.0, 0.0),
        (30.0, 0.0),
        (0.0, 40.0),
        (0.0, 0.0),
    ]
    area_tri, perim_tri = polygon_area_and_perimeter(tri)
    assert math.isclose(area_tri, 600.0, abs_tol=1e-6)
    assert math.isclose(perim_tri, 120.0, abs_tol=1e-6)

    with pytest.raises(ValueError):
        polygon_area_and_perimeter([(0.0, 0.0), (1.0, 1.0)])


def test_utm_epsg_lookup():
    # Longitude de Brasilia (~ -47.92) -> Zona 23S
    assert get_utm_epsg_for_longitude(-47.92) == 31983
    # Longitude de Cuiaba (~ -56.09) -> Zona 21S
    assert get_utm_epsg_for_longitude(-56.09) == 31981
    # Longitude de Curitiba (~ -49.27) -> Zona 22S
    assert get_utm_epsg_for_longitude(-49.27) == 31982

    with pytest.raises(ValueError):
        get_utm_epsg_for_longitude(10.0)  # Fora do Brasil UTM 18S-25S


def test_utm_geodetic_bidirectional_conversion():
    # Ponto de teste: Marco de referencia em Brasilia (DF)
    lon_real = -47.8825
    lat_real = -15.7942
    zone = 23

    # Converter para UTM 23S
    e, n = geodetic_to_utm(lon_real, lat_real, utm_zone=zone)
    assert isinstance(e[0], float)
    assert 100000 < e[0] < 900000
    assert 8000000 < n[0] < 9000000

    # Converter de volta para Geografica
    lon_back, lat_back = utm_to_geodetic(e, n, utm_zone=zone)
    assert math.isclose(lon_back[0], lon_real, abs_tol=1e-7)
    assert math.isclose(lat_back[0], lat_real, abs_tol=1e-7)


def test_local_topographic_plane_ptl_nbr14166():
    # Origem de um levantamento topografico conforme NBR 14166
    origin = PTLOrigin(
        latitude=-23.55052,
        longitude=-46.633308,
        altitude=760.0,
        x0=150000.0,
        y0=250000.0,
    )

    ptl = LocalTopographicPlane(origin)

    # 1. A propria origem deve resultar exatamente em (x0, y0, h0)
    x_ptl, y_ptl, z_ptl = ptl.geodetic_to_ptl(origin.longitude, origin.latitude, origin.altitude)
    assert math.isclose(x_ptl[0], 150000.0, abs_tol=1e-4)
    assert math.isclose(y_ptl[0], 250000.0, abs_tol=1e-4)
    assert math.isclose(z_ptl[0], 760.0, abs_tol=1e-4)

    # 2. Reversibilidade PTL -> Geodesica para a origem
    lon_orig, lat_orig, h_orig = ptl.ptl_to_geodetic(150000.0, 250000.0, 760.0)
    assert math.isclose(lon_orig[0], origin.longitude, abs_tol=1e-7)
    assert math.isclose(lat_orig[0], origin.latitude, abs_tol=1e-7)
    assert math.isclose(h_orig[0], origin.altitude, abs_tol=1e-3)

    # 3. Ponto deslocado no plano local a 1.000m a Leste e 500m ao Norte
    desloc_x = 150000.0 + 1000.0
    desloc_y = 250000.0 + 500.0
    desloc_z = 760.0 + 15.0

    lon_p, lat_p, h_p = ptl.ptl_to_geodetic(desloc_x, desloc_y, desloc_z)
    # Reprojeta de volta para o PTL
    x_calc, y_calc, z_calc = ptl.geodetic_to_ptl(lon_p, lat_p, h_p)
    assert math.isclose(x_calc[0], desloc_x, abs_tol=1e-4)
    assert math.isclose(y_calc[0], desloc_y, abs_tol=1e-4)
    assert math.isclose(z_calc[0], desloc_z, abs_tol=1e-4)

    # 4. Fator de escala Kh (altitude factor)
    kh = ptl.scale_factor_ptl_to_ellipsoid(origin.latitude, origin.altitude)
    assert kh > 1.0  # Para altitude positiva, Kh deve ser ligeiramente maior que 1
    assert math.isclose(kh, 1.000119, abs_tol=1e-4)


def test_vectorized_operations():
    # Teste de operacoes com arrays numpy
    lons = np.array([-47.0, -47.1, -47.2])
    lats = np.array([-22.0, -22.1, -22.2])
    e, n = geodetic_to_utm(lons, lats, utm_zone=23)
    assert len(e) == 3
    assert len(n) == 3

    lons_back, lats_back = utm_to_geodetic(e, n, utm_zone=23)
    np.testing.assert_allclose(lons_back, lons, atol=1e-7)
    np.testing.assert_allclose(lats_back, lats, atol=1e-7)
