"""Testes unitarios para o modulo importador universal de pontos e dados brutos (core/importers_points.py)."""

import math
from pathlib import Path
import pytest

from core.importers_points import (
    AsciiFormat,
    RawObservation,
    RinexHeaderInfo,
    StationOccupation,
    TopoPoint,
    detect_delimiter,
    extract_point_from_rinex,
    load_ascii_file,
    parse_ascii_points,
    parse_leica_gsi,
    parse_nikon_raw,
    parse_rinex_header,
    parse_sokkia_sdr,
    parse_topcon_gts,
    reduce_tacheometry,
)


def test_detect_delimiter():
    csv_comma = ["Ponto,Norte,Este,Z,Desc", "1,8000000,500000,750,Marco"]
    assert detect_delimiter(csv_comma) == ","

    csv_semi = ["Ponto;Norte;Este;Z;Desc", "1;8000000;500000;750;Marco"]
    assert detect_delimiter(csv_semi) == ";"

    csv_tab = ["Ponto\tNorte\tEste\tZ\tDesc", "1\t8000000\t500000\t750\tMarco"]
    assert detect_delimiter(csv_tab) == "\t"

    csv_space = ["1 8000000.000 500000.000 750.000 Marco", "2 8000100.000 500100.000 752.000 Cerca"]
    assert detect_delimiter(csv_space) == " "


def test_parse_ascii_pnezd():
    data = """
    Ponto,Norte,Este,Cota,Descricao
    M-01,8000123.456,500456.789,750.12,Cerca de Arame
    M-02,8000223.456,500556.789,752.34,Muro Concreto
    """
    pts = parse_ascii_points(data, fmt=AsciiFormat.PNEZD)
    assert len(pts) == 2

    assert pts[0].name == "M-01"
    assert math.isclose(pts[0].northing, 8000123.456)
    assert math.isclose(pts[0].easting, 500456.789)
    assert math.isclose(pts[0].elevation, 750.12)
    assert pts[0].description == "Cerca de Arame"

    assert pts[1].name == "M-02"


def test_parse_ascii_penzd_with_comma_decimal():
    data = """
    Ponto;Este;Norte;Z;Desc
    P01;500100,50;8000200,80;1050,45;Eixo de Pista
    P02;500150,00;8000250,00;1051,00;Bordo Asfalto
    """
    pts = parse_ascii_points(data, fmt=AsciiFormat.PENZD, delimiter=";")
    assert len(pts) == 2
    assert math.isclose(pts[0].easting, 500100.50)
    assert math.isclose(pts[0].northing, 8000200.80)
    assert math.isclose(pts[0].elevation, 1050.45)
    assert pts[0].description == "Eixo de Pista"


def test_parse_ascii_custom_mapping():
    data = """
    Arame,780.0,8000500.0,500500.0,V01
    Muro,782.5,8000600.0,500600.0,V02
    """
    mapping = {"desc": 0, "elevation": 1, "north": 2, "east": 3, "name": 4}
    pts = parse_ascii_points(data, fmt=AsciiFormat.CUSTOM, delimiter=",", has_header=False, column_mapping=mapping)
    assert len(pts) == 2
    assert pts[0].name == "V01"
    assert pts[0].description == "Arame"
    assert math.isclose(pts[0].northing, 8000500.0)
    assert math.isclose(pts[0].easting, 500500.0)
    assert math.isclose(pts[0].elevation, 780.0)


def test_load_ascii_file_roundtrip(tmp_path: Path):
    file_path = tmp_path / "levantamento.txt"
    file_path.write_text(
        "P1 100.0 200.0 50.0 Poste\n"
        "P2 110.0 210.0 51.5 Arvore\n",
        encoding="utf-8"
    )

    pts = load_ascii_file(file_path, fmt=AsciiFormat.PENZD, delimiter=" ", has_header=False)
    assert len(pts) == 2
    assert pts[0].name == "P1"
    assert pts[0].easting == 100.0
    assert pts[0].northing == 200.0
    assert pts[0].elevation == 50.0
    assert pts[0].description == "Poste"


def test_reduce_tacheometry_horizontal_and_vertical():
    station = StationOccupation(
        station_name="E0",
        easting=1000.0,
        northing=2000.0,
        elevation=100.0,
        hi=1.50,
        backsight_name="RE",
        backsight_azimuth=0.0,
        backsight_circle=0.0,
    )

    obs_east = RawObservation(
        target_name="P_EAST",
        hz_deg=90.0,
        vz_deg=90.0,
        slope_dist=100.0,
        hr=1.50,
        description="Marco Leste",
    )
    pt_e = reduce_tacheometry(station, obs_east)
    assert math.isclose(pt_e.easting, 1100.0, abs_tol=1e-4)
    assert math.isclose(pt_e.northing, 2000.0, abs_tol=1e-4)
    assert math.isclose(pt_e.elevation, 100.0, abs_tol=1e-4)

    obs_north_up = RawObservation(
        target_name="P_NORTH_UP",
        hz_deg=0.0,
        vz_deg=45.0,
        slope_dist=100.0 * math.sqrt(2),
        hr=1.50,
    )
    pt_n = reduce_tacheometry(station, obs_north_up)
    assert math.isclose(pt_n.easting, 1000.0, abs_tol=1e-3)
    assert math.isclose(pt_n.northing, 2100.0, abs_tol=1e-3)
    assert math.isclose(pt_n.elevation, 200.0, abs_tol=1e-3)


def test_parse_nikon_raw():
    nikon_data = """
    CO,Nikon RAW Format
    MP,E01,,2000.000,1000.000,150.000,ESTACAO INICIAL
    STN,E01,,1.550,BS,RE01,,AZ0.0000,0.0000
    SS,101,1.500,100.000,90.0000,90.0000,12:00:00,CERCA
    SS,102,1.500,100.000,180.0000,90.0000,12:05:00,BORDO
    """
    stations, points = parse_nikon_raw(nikon_data)
    assert len(stations) == 1
    assert stations[0].station_name == "E01"
    assert math.isclose(stations[0].hi, 1.550)

    assert len(points) == 3

    p101 = [p for p in points if p.name == "101"][0]
    assert math.isclose(p101.easting, 1100.0, abs_tol=1e-3)
    assert math.isclose(p101.northing, 2000.0, abs_tol=1e-3)

    p102 = [p for p in points if p.name == "102"][0]
    assert math.isclose(p102.easting, 1000.0, abs_tol=1e-3)
    assert math.isclose(p102.northing, 1900.0, abs_tol=1e-3)


def test_parse_topcon_gts():
    topcon_data = """
    STN,ST1,1.600,OBRA
    XYZ,150000.000,250000.000,500.000
    BS,RE,0.0000,0.0000
    SS,1,1.600,90.0000,90.0000,50.000,POSTE
    SS,2,1.600,0.0000,90.0000,100.000,MEIO-FIO
    """
    stations, points = parse_topcon_gts(topcon_data)
    assert len(stations) == 1
    assert len(points) == 2

    pt1 = points[0]
    assert pt1.name == "1"
    assert math.isclose(pt1.easting, 150050.0, abs_tol=1e-3)
    assert math.isclose(pt1.northing, 250000.0, abs_tol=1e-3)

    pt2 = points[1]
    assert pt2.name == "2"
    assert math.isclose(pt2.easting, 150000.0, abs_tol=1e-3)
    assert math.isclose(pt2.northing, 250100.0, abs_tol=1e-3)


def test_parse_sokkia_sdr():
    sdr_data = """
00NMSDR33  V04-04
08KI            EST1    2000.000        1000.000         100.000MARCO INICIAL   
02SC            EST1           1.500
03NM            RE01           0.000
09MC            EST1            PT01          50.000          90.000          90.000CERCA           
"""
    stations, points = parse_sokkia_sdr(sdr_data)
    assert len(stations) == 1
    assert len(points) == 2

    irr = [p for p in points if p.name == "PT01"][0]
    assert math.isclose(irr.easting, 1050.0, abs_tol=1e-2)
    assert math.isclose(irr.northing, 2000.0, abs_tol=1e-2)


def test_parse_leica_gsi():
    gsi_coords = """
*110001+0000M001 81..10+00500123 82..10+08000456 83..10+00750100
*110002+0000M002 81..10+00500223 82..10+08000556 83..10+00752300
"""
    pts = parse_leica_gsi(gsi_coords)
    assert len(pts) == 2
    assert pts[0].name == "M001"
    assert math.isclose(pts[0].easting, 500.123, abs_tol=1e-3)
    assert math.isclose(pts[0].northing, 8000.456, abs_tol=1e-3)
    assert math.isclose(pts[0].elevation, 750.10, abs_tol=1e-3)


def test_parse_rinex_header_and_point():
    rinex_sample = """     2.11           OBSERVATION DATA    G (GPS)             RINEX VERSION / TYPE
Topcon Positioning System                           PGM / RUN BY / DATE 
SAT-01                                              MARKER NAME         
9901                                                MARKER NUMBER       
JOAO DA SILVA       TOPOGRAFIA LTDA                 OBSERVER / AGENCY   
12345               TPS HIPER_V         1.2         REC # / TYPE / VERS 
67890               TPSHIPER_V          NONE        ANT # / TYPE        
  3687980.1234 -4621500.5678 -2503200.9012                  APPROX POSITION XYZ 
        1.8500        0.0000        0.0000                  ANTENNA: DELTA H/E/N
  2025     3    15    10    0    0.0000000     GPS      TIME OF FIRST OBS   
                                                            END OF HEADER       
"""
    header = parse_rinex_header(rinex_sample)
    assert header.version == 2.11
    assert header.file_type == "O"
    assert header.marker_name == "SAT-01"
    assert header.marker_number == "9901"
    assert header.observer == "JOAO DA SILVA"
    assert math.isclose(header.approx_x, 3687980.1234)
    assert math.isclose(header.approx_y, -4621500.5678)
    assert math.isclose(header.approx_z, -2503200.9012)
    assert math.isclose(header.antenna_delta_h, 1.85)

    pt = extract_point_from_rinex(rinex_sample)
    assert pt.name == "SAT-01"
    assert pt.source == "RINEX"
    assert "approx_geodetic" in pt.attributes
    lon, lat, h = pt.attributes["approx_geodetic"]
    assert -90.0 < lat < 0.0
    assert -180.0 < lon < 0.0
