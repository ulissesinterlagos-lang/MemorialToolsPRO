"""Testes unitarios para geracao, leitura e validacao de planilhas ODS SIGEF/INCRA (core/sigef_ods.py)."""

import math
from pathlib import Path
import pytest

from core.sigef_ods import (
    PRECISION_TOLERANCES,
    SigefProperty,
    SigefVertex,
    format_sigef_coordinate,
    parse_sigef_coordinate,
    read_sigef_ods,
    write_sigef_ods,
)


def test_coordinate_formatting_and_parsing():
    # Longitude Oeste e Latitude Sul
    lon_dec = -47.88251234
    lat_dec = -15.79425678

    lon_str = format_sigef_coordinate(lon_dec, is_latitude=False)
    lat_str = format_sigef_coordinate(lat_dec, is_latitude=True)

    assert "W" in lon_str
    assert "S" in lat_str
    assert "47°52'" in lon_str
    assert "15°47'" in lat_str

    # Parsing reverso
    lon_back = parse_sigef_coordinate(lon_str)
    lat_back = parse_sigef_coordinate(lat_str)

    assert math.isclose(lon_back, lon_dec, abs_tol=1e-5)
    assert math.isclose(lat_back, lat_dec, abs_tol=1e-5)

    # Parsing de string com numero decimal direto
    assert math.isclose(parse_sigef_coordinate("-45.12345"), -45.12345)
    assert math.isclose(parse_sigef_coordinate("-45,12345"), -45.12345)

    with pytest.raises(ValueError):
        parse_sigef_coordinate("invalido")


def test_sigef_vertex_validation():
    # Vertice valido do tipo Marco (M) com limite artificial LA1
    v_valid = SigefVertex(
        code="ABC-M-0001",
        longitude=-47.5000,
        latitude=-15.5000,
        altitude=1050.25,
        sigma_x=0.08,
        sigma_y=0.09,
        sigma_z=0.15,
        method="PG7",
        boundary_type="LA1",
        confrontant="Fazenda Primavera",
        cns="01.234-5",
        confrontant_mat="12345",
    )
    errors = v_valid.validate()
    assert len(errors) == 0
    assert v_valid.vertex_type == "M"
    assert v_valid.sigma_horizontal < PRECISION_TOLERANCES["ARTIFICIAL"]

    # Vertice invalido: Codigo com formato incorreto, metodo inexistente e precisao extrapolada
    v_invalid = SigefVertex(
        code="INVALID_CODE",
        longitude=10.0,  # Fora do Brasil
        latitude=-15.5,
        altitude=500.0,
        sigma_x=0.60,
        sigma_y=0.60,  # sigma_h = sqrt(0.72) ~= 0.85m > 0.50m (LA1)
        sigma_z=1.00,
        method="PG999",  # Metodo inexistente
        boundary_type="LA1",
    )
    errs = v_invalid.validate()
    assert len(errs) >= 4
    assert any("Codigo de vertice" in e for e in errs)
    assert any("Metodo de posicionamento" in e for e in errs)
    assert any("precisao horizontal" in e for e in errs)
    assert any("extensao territorial brasileira" in e for e in errs)


def test_sigef_natural_boundary_tolerance():
    # Vertice em limite natural (LN1) tolera ate 3.00m de sigma horizontal
    v_natural = SigefVertex(
        code="XYZ-P-0010",
        longitude=-48.0,
        latitude=-16.0,
        altitude=800.0,
        sigma_x=1.5,
        sigma_y=1.5,  # hypot = ~2.12m < 3.00m -> OK para LN1
        sigma_z=2.0,
        method="PG5",
        boundary_type="LN1",
    )
    assert len(v_natural.validate()) == 0

    # Se mudar para LA1 (artificial), deve falhar a precisao
    v_natural.boundary_type = "LA1"
    errs = v_natural.validate()
    assert any("precisao horizontal" in e for e in errs)


def test_write_and_read_sigef_ods_roundtrip(tmp_path: Path):
    ods_path = tmp_path / "planilha_sigef_teste.ods"

    # Preparar metadados
    prop = SigefProperty(
        nome_imovel="Fazenda Bela Vista",
        codigo_sncr="950.123.456.789-0",
        municipio="Cristalina",
        uf="GO",
        matricula="98765",
        natureza="Particular",
        situacao="Registrado",
        cns_cartorio="02.456-7",
        responsavel_nome="Eng. Topografo Silva",
        responsavel_codigo="ABCD",
        art_trt="ART-2025-00112233",
        datum="SIRGAS 2000",
    )

    # Preparar vertices
    vertices = [
        SigefVertex(
            code="ABCD-M-0001",
            longitude=-47.501234,
            latitude=-15.801234,
            altitude=980.50,
            sigma_x=0.04,
            sigma_y=0.05,
            sigma_z=0.08,
            method="PG7",
            boundary_type="LA1",
            confrontant="Estrada Municipal",
            cns="02.456-7",
            confrontant_mat="FAIXA DE DOMINIO",
        ),
        SigefVertex(
            code="ABCD-P-0002",
            longitude=-47.502000,
            latitude=-15.803000,
            altitude=982.10,
            sigma_x=0.06,
            sigma_y=0.07,
            sigma_z=0.10,
            method="PG5",
            boundary_type="LA1",
            confrontant="Sitio Boa Esperanca",
            cns="02.456-7",
            confrontant_mat="54321",
        ),
        SigefVertex(
            code="ABCD-V-0003",
            longitude=-47.504000,
            latitude=-15.802000,
            altitude=975.00,
            sigma_x=0.50,
            sigma_y=0.60,
            sigma_z=1.00,
            method="PG1",
            boundary_type="LN1",
            confrontant="Corrego da Cachoeira",
            cns="",
            confrontant_mat="",
        ),
    ]

    # 1. Exportar para ODS
    write_sigef_ods(prop, vertices, ods_path)
    assert ods_path.exists()
    assert ods_path.stat().st_size > 0

    # 2. Ler de volta
    prop_in, vertices_in = read_sigef_ods(ods_path)

    # Validar metadados importados
    assert prop_in.nome_imovel == "Fazenda Bela Vista"
    assert prop_in.codigo_sncr == "950.123.456.789-0"
    assert prop_in.municipio == "Cristalina"
    assert prop_in.uf == "GO"
    assert prop_in.matricula == "98765"
    assert prop_in.responsavel_codigo == "ABCD"
    assert prop_in.art_trt == "ART-2025-00112233"

    # Validar vertices importados
    assert len(vertices_in) == 3

    v1 = vertices_in[0]
    assert v1.code == "ABCD-M-0001"
    assert math.isclose(v1.longitude, -47.501234, abs_tol=1e-5)
    assert math.isclose(v1.latitude, -15.801234, abs_tol=1e-5)
    assert math.isclose(v1.altitude, 980.50, abs_tol=1e-2)
    assert math.isclose(v1.sigma_x, 0.04, abs_tol=1e-3)
    assert math.isclose(v1.sigma_y, 0.05, abs_tol=1e-3)
    assert v1.method == "PG7"
    assert v1.boundary_type == "LA1"
    assert v1.confrontant == "Estrada Municipal"

    v3 = vertices_in[2]
    assert v3.code == "ABCD-V-0003"
    assert v3.vertex_type == "V"
    assert v3.boundary_type == "LN1"
    assert math.isclose(v3.altitude, 975.00, abs_tol=1e-2)
