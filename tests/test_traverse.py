"""Testes unitarios para calculo e ajustamento de poligonais topograficas (core/traverse.py)."""

import math
import pytest

from core.importers_points import RawObservation
from core.traverse import (
    AdjustmentMethod,
    AngleType,
    StationObservation,
    TraversePrecisionClass,
    TraverseResult,
    TraverseSetup,
    TraverseType,
    calculate_traverse,
    get_angular_tolerance_sec,
    get_linear_tolerance_ratio,
    normalize_angle_180,
    normalize_angle_360,
)


def test_angle_normalization():
    assert normalize_angle_360(370.0) == 10.0
    assert normalize_angle_360(-30.0) == 330.0
    assert normalize_angle_180(190.0) == -170.0
    assert normalize_angle_180(-190.0) == 170.0


def test_tolerance_calculations():
    # Classe 1: a = 15", K = 10000
    tol_ang_c1 = get_angular_tolerance_sec(num_stations=4, precision_class=TraversePrecisionClass.CLASSE_1_ALTA)
    assert math.isclose(tol_ang_c1, 30.0)  # 15 * sqrt(4) = 30"
    assert get_linear_tolerance_ratio(TraversePrecisionClass.CLASSE_1_ALTA) == 10000.0

    # Classe 2: a = 30", K = 5000
    tol_ang_c2 = get_angular_tolerance_sec(num_stations=9, precision_class=TraversePrecisionClass.CLASSE_2_MEDIA)
    assert math.isclose(tol_ang_c2, 90.0)  # 30 * sqrt(9) = 90"
    assert get_linear_tolerance_ratio(TraversePrecisionClass.CLASSE_2_MEDIA) == 5000.0

    # Custom
    tol_custom = get_angular_tolerance_sec(
        num_stations=4,
        precision_class=TraversePrecisionClass.CUSTOM,
        custom_sec=20.0,
    )
    assert math.isclose(tol_custom, 40.0)
    assert get_linear_tolerance_ratio(TraversePrecisionClass.CUSTOM, custom_ratio=8000.0) == 8000.0


def test_perfect_square_closed_traverse():
    """Testa uma poligonal fechada perfeita (quadrado de 100m x 100m).

    Estacoes: E1(1000, 2000), E2(1100, 2000), E3(1100, 2100), E4(1000, 2100).
    Perimetro = 400m. Angulos internos = 90 graus cada.
    """
    obs = [
        StationObservation(station_name="E1", obs_angle_deg=90.0, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
        StationObservation(station_name="E2", obs_angle_deg=90.0, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
        StationObservation(station_name="E3", obs_angle_deg=90.0, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
        StationObservation(station_name="E4", obs_angle_deg=90.0, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
    ]

    setup = TraverseSetup(
        traverse_type=TraverseType.CLOSED,
        start_station_name="E1",
        start_easting=1000.0,
        start_northing=2000.0,
        start_elevation=100.0,
        initial_azimuth=90.0,  # Azimute E1 -> E2 (Leste)
        observations=obs,
        precision_class=TraversePrecisionClass.CLASSE_2_MEDIA,
        is_clockwise_traversal=False,  # Percurso anti-horario
    )

    res = calculate_traverse(setup, adjustment_method=AdjustmentMethod.BOWDITCH)

    assert res.num_stations == 4
    assert math.isclose(res.perimeter, 400.0)
    assert math.isclose(res.sum_observed_angles_deg, 360.0)
    assert math.isclose(res.sum_theoretical_angles_deg, 360.0)
    assert math.isclose(res.angular_misclosure_sec, 0.0, abs_tol=1e-4)
    assert res.is_angular_acceptable
    assert math.isclose(res.linear_misclosure_total, 0.0, abs_tol=1e-4)
    assert res.is_linear_acceptable

    # Verificar coordenadas ajustadas das estacoes
    coords = [(st.easting, st.northing) for st in res.adjusted_stations]
    assert math.isclose(coords[0][0], 1000.0, abs_tol=1e-3)
    assert math.isclose(coords[0][1], 2000.0, abs_tol=1e-3)

    assert math.isclose(coords[1][0], 1100.0, abs_tol=1e-3)
    assert math.isclose(coords[1][1], 2000.0, abs_tol=1e-3)

    assert math.isclose(coords[2][0], 1100.0, abs_tol=1e-3)
    assert math.isclose(coords[2][1], 2100.0, abs_tol=1e-3)

    assert math.isclose(coords[3][0], 1000.0, abs_tol=1e-3)
    assert math.isclose(coords[3][1], 2100.0, abs_tol=1e-3)


def test_closed_traverse_with_angular_and_linear_errors():
    """Testa compensacao de erro angular e linear (Bowditch e Transit)."""
    # Poligonal de 4 lados com pequeno erro angular (10" por estacao)
    # Soma observada = 360° 00' 40"
    obs = [
        StationObservation(station_name="E1", obs_angle_deg=90.00277778, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
        StationObservation(station_name="E2", obs_angle_deg=90.00277778, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
        StationObservation(station_name="E3", obs_angle_deg=90.00277778, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
        StationObservation(station_name="E4", obs_angle_deg=90.00277778, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
    ]

    setup = TraverseSetup(
        traverse_type=TraverseType.CLOSED,
        start_station_name="E1",
        start_easting=500000.0,
        start_northing=8000000.0,
        initial_azimuth=90.0,
        observations=obs,
        precision_class=TraversePrecisionClass.CLASSE_2_MEDIA,
        is_clockwise_traversal=False,
    )

    # 1. Ajustamento por Bowditch
    res_bowditch = calculate_traverse(setup, adjustment_method=AdjustmentMethod.BOWDITCH)
    assert math.isclose(res_bowditch.angular_misclosure_sec, 40.0, abs_tol=1e-1)
    assert res_bowditch.is_angular_acceptable  # 40" < 30" * sqrt(4) = 60"
    assert res_bowditch.adjustment_method == AdjustmentMethod.BOWDITCH

    # Primeira e ultima estacao ajustada fecham perfeitamente em E1
    first_st = res_bowditch.adjusted_stations[0]
    last_seg = res_bowditch.segments[-1]
    calc_e_end = res_bowditch.adjusted_stations[-1].easting + last_seg.delta_e_adj
    calc_n_end = res_bowditch.adjusted_stations[-1].northing + last_seg.delta_n_adj

    assert math.isclose(calc_e_end, first_st.easting, abs_tol=1e-4)
    assert math.isclose(calc_n_end, first_st.northing, abs_tol=1e-4)

    # 2. Ajustamento por Transito
    res_transit = calculate_traverse(setup, adjustment_method=AdjustmentMethod.TRANSIT)
    assert res_transit.adjustment_method == AdjustmentMethod.TRANSIT
    assert res_transit.is_linear_acceptable


def test_framed_traverse():
    """Testa uma poligonal enquadrada partindo de E1 e chegando em E4."""
    obs = [
        StationObservation(station_name="E1", obs_angle_deg=90.0, horizontal_distance=100.0, angle_type=AngleType.AZIMUTH),
        StationObservation(station_name="E2", obs_angle_deg=0.0, horizontal_distance=100.0, angle_type=AngleType.AZIMUTH),
        StationObservation(station_name="E3", obs_angle_deg=270.0, horizontal_distance=100.0, angle_type=AngleType.AZIMUTH),
    ]

    setup = TraverseSetup(
        traverse_type=TraverseType.FRAMED,
        start_station_name="E1",
        start_easting=100.0,
        start_northing=100.0,
        end_station_name="E4",
        end_easting=100.0,
        end_northing=200.0,
        initial_azimuth=90.0,
        final_azimuth=270.0,
        observations=obs,
        precision_class=TraversePrecisionClass.CLASSE_2_MEDIA,
    )

    res = calculate_traverse(setup, adjustment_method=AdjustmentMethod.BOWDITCH)

    assert res.traverse_type == TraverseType.FRAMED
    assert len(res.adjusted_stations) == 4
    # Estacao final calculada deve ser exatamente a estacao de enquadramento (100, 200)
    e_end = res.adjusted_stations[-1].easting
    n_end = res.adjusted_stations[-1].northing
    assert math.isclose(e_end, 100.0, abs_tol=1e-3)
    assert math.isclose(n_end, 200.0, abs_tol=1e-3)


def test_open_traverse_and_radiations():
    """Testa poligonal aberta e calculo de irradiacoes acopladas."""
    obs_rad = RawObservation(target_name="RAD_01", hz_deg=45.0, vz_deg=90.0, slope_dist=50.0, hr=0.0)

    obs = [
        StationObservation(
            station_name="E1",
            obs_angle_deg=45.0,
            horizontal_distance=100.0,
            angle_type=AngleType.AZIMUTH,
            radiations=[obs_rad],
        ),
        StationObservation(
            station_name="E2",
            obs_angle_deg=45.0,
            horizontal_distance=100.0,
            angle_type=AngleType.AZIMUTH,
        ),
    ]

    setup = TraverseSetup(
        traverse_type=TraverseType.OPEN,
        start_station_name="E1",
        start_easting=0.0,
        start_northing=0.0,
        initial_azimuth=45.0,
        observations=obs,
    )

    res = calculate_traverse(setup, adjustment_method=AdjustmentMethod.NONE)

    assert res.traverse_type == TraverseType.OPEN
    assert len(res.adjusted_stations) == 3
    assert len(res.adjusted_radiations) == 1

    # Ponto irradiado a partir de E1 (0,0) com Az 45 e dist 50m
    rad_pt = res.adjusted_radiations[0]
    assert rad_pt.name == "RAD_01"
    assert math.isclose(rad_pt.easting, 50.0 * math.sin(math.radians(45.0)), abs_tol=1e-3)
    assert math.isclose(rad_pt.northing, 50.0 * math.cos(math.radians(45.0)), abs_tol=1e-3)


def test_traverse_unacceptable_angular_error():
    """Testa aviso quando o erro angular excede a tolerancia normativa."""
    # 4 estacoes com erro grotesco de 5 graus
    obs = [
        StationObservation(station_name="E1", obs_angle_deg=91.25, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
        StationObservation(station_name="E2", obs_angle_deg=91.25, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
        StationObservation(station_name="E3", obs_angle_deg=91.25, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
        StationObservation(station_name="E4", obs_angle_deg=91.25, horizontal_distance=100.0, angle_type=AngleType.INTERNAL),
    ]

    setup = TraverseSetup(
        traverse_type=TraverseType.CLOSED,
        start_station_name="E1",
        start_easting=0.0,
        start_northing=0.0,
        initial_azimuth=90.0,
        observations=obs,
        precision_class=TraversePrecisionClass.CLASSE_1_ALTA,  # Tol max: 15 * 2 = 30"
    )

    res = calculate_traverse(setup)
    assert not res.is_angular_acceptable
    assert len(res.warnings) > 0
    assert "excede a tolerancia normativa" in res.warnings[0]


def test_invalid_traverse_inputs():
    with pytest.raises(ValueError, match="pelo menos uma observacao"):
        calculate_traverse(TraverseSetup(traverse_type=TraverseType.OPEN, start_station_name="E1", start_easting=0, start_northing=0, observations=[]))

    with pytest.raises(ValueError, match="no minimo 3 estacoes"):
        calculate_traverse(
            TraverseSetup(
                traverse_type=TraverseType.CLOSED,
                start_station_name="E1",
                start_easting=0,
                start_northing=0,
                observations=[
                    StationObservation("E1", 90.0, 100.0),
                    StationObservation("E2", 90.0, 100.0),
                ],
            )
        )
