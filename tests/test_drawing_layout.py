"""Testes unitarios para o modulo de geracao automatica de pranchas tecnicas topograficas em CAD DXF."""

import math
from pathlib import Path
import pytest

from core.drawing_layout import (
    DrawingLayoutOptions,
    PaperSize,
    SheetOrientation,
    StampData,
    STANDARD_SCALES,
    TopographicSheetLayout,
    choose_grid_spacing_for_scale,
    choose_optimal_scale,
    generate_cad_sheet,
)
from core.memorial import MemorialVertex
from core.vector_io import import_cad_dxf


@pytest.fixture
def sample_trapezoid_vertices() -> list[MemorialVertex]:
    """Retorna poligono trapezoidal de teste em coordenadas UTM (Zona 23S).

    Dimensoes aproximadas: 200m de base x 150m de altura (Area = ~25.000 m² = 2,5 ha).
    """
    return [
        MemorialVertex(
            code="ABC-M-0001",
            easting=500000.0,
            northing=8000000.0,
            altitude=750.0,
            confrontant="Estrada Municipal RM-101",
            boundary_type="LA4",
            boundary_desc="faixa de domínio",
        ),
        MemorialVertex(
            code="ABC-M-0002",
            easting=500200.0,
            northing=8000000.0,
            altitude=752.5,
            confrontant="Estância Boa Esperança",
            boundary_type="LA1",
            boundary_desc="cerca de arame liso",
        ),
        MemorialVertex(
            code="ABC-M-0003",
            easting=500150.0,
            northing=8000150.0,
            altitude=758.0,
            confrontant="Córrego das Pedras",
            boundary_type="LN1",
            boundary_desc="margem esquerda do córrego",
        ),
        MemorialVertex(
            code="ABC-M-0004",
            easting=500000.0,
            northing=8000150.0,
            altitude=754.0,
            confrontant="Sítio Primavera",
            boundary_type="LA1",
            boundary_desc="muro de alvenaria",
        ),
    ]


@pytest.fixture
def sample_stamp() -> StampData:
    return StampData(
        imovel_nome="Fazenda Santa Bárbara",
        proprietario="Antônio Carlos de Albuquerque",
        cpf_cnpj="111.222.333-44",
        municipio="Rio Verde",
        uf="GO",
        comarca="Rio Verde",
        matricula="54.321",
        codigo_incra_sncr="950.123.456.789-0",
        responsavel_tecnico="Eng. Agrimensor João Silva",
        qualificacao_tecnica="Engenheiro Agrimensor",
        registro_crea_cft="CREA-GO 98765/D",
        art_trt="ART-2025-009988",
        data_levantamento="Março / 2025",
        datum="SIRGAS 2000",
        zona_utm=22,
        meridiano_central=-51,
        titulo_prancha="PLANTA TOPOGRÁFICA PLANIMÉTRICA CADASTRAL",
    )


def test_choose_optimal_scale():
    # Uma gleba de 200m x 150m numa area util de desenho de 200mm x 200mm
    # req_scale = max(200*1000*1.3/200, 150*1000*1.3/200) = 1300 -> proxima escala padrao = 1500
    scale = choose_optimal_scale(200.0, 150.0, 200.0, 200.0, margin_safety=1.3)
    assert scale in (1500, 2000)

    # Gleba pequena (30m x 20m) em folha A3 -> escala 1:200 ou 1:250
    scale_small = choose_optimal_scale(30.0, 20.0, 250.0, 200.0, margin_safety=1.2)
    assert scale_small <= 250

    # Gleba muito extensa (5000m x 4000m) -> escala grande 1:25000 ou maior
    scale_huge = choose_optimal_scale(5000.0, 4000.0, 300.0, 200.0, margin_safety=1.2)
    assert scale_huge >= 25000


def test_choose_grid_spacing_for_scale():
    assert choose_grid_spacing_for_scale(250) == 20.0
    assert choose_grid_spacing_for_scale(500) == 50.0
    assert choose_grid_spacing_for_scale(1000) == 100.0
    assert choose_grid_spacing_for_scale(2500) == 200.0
    assert choose_grid_spacing_for_scale(5000) == 500.0
    assert choose_grid_spacing_for_scale(10000) == 1000.0


def test_sheet_layout_initialization(sample_trapezoid_vertices, sample_stamp):
    opts = DrawingLayoutOptions(
        paper_size=PaperSize.A3,
        orientation=SheetOrientation.LANDSCAPE,
        scale=1000,
    )
    layout = TopographicSheetLayout(
        vertices=sample_trapezoid_vertices,
        options=opts,
        stamp_data=sample_stamp,
    )

    assert layout.scale == 1000
    assert math.isclose(layout.paper_w_mm, 420.0)
    assert math.isclose(layout.paper_h_mm, 297.0)
    assert math.isclose(layout.mm_to_m, 1.0)  # 1:1000 -> 1mm no papel = 1.0m no terreno

    # Verificacao de calculo da area do trapezio: (200 + 150)/2 * 150 = 26.250 m²
    assert math.isclose(layout.area_m2, 26250.0, abs_tol=1e-2)
    assert layout.perimeter_m > 600.0


def test_generate_and_export_cad_sheet_a3(tmp_path: Path, sample_trapezoid_vertices, sample_stamp):
    dxf_file = tmp_path / "prancha_a3_completa.dxf"

    opts = DrawingLayoutOptions(
        paper_size=PaperSize.A3,
        orientation=SheetOrientation.LANDSCAPE,
        scale=1000,
        include_utm_grid=True,
        include_coordinate_table=True,
        include_north_arrow=True,
        include_graphic_scale=True,
        include_stamp=True,
    )

    layout = generate_cad_sheet(
        vertices=sample_trapezoid_vertices,
        filepath=dxf_file,
        options=opts,
        stamp_data=sample_stamp,
    )

    assert dxf_file.exists()
    assert dxf_file.stat().st_size > 0

    # Importa o DXF gerado e verifica entidades e camadas
    dxf_data = import_cad_dxf(dxf_file)

    # 1. Verifica camadas geradas
    expected_layers = {
        "PRANCHA_MOLDURA",
        "PRANCHA_PERIMETRO",
        "PRANCHA_VERTICES",
        "PRANCHA_COTAS_TEXTOS",
        "PRANCHA_MALHA_UTM",
        "PRANCHA_QUADRO_COORDENADAS",
        "PRANCHA_NORTE_ESCALA",
        "PRANCHA_SELO",
    }
    assert expected_layers.issubset(set(dxf_data.layers_found))

    # 2. Verifica se ha poligonos desenhados (borda do papel, moldura interna e perimetro da gleba)
    assert len(dxf_data.polygons) >= 3

    # 3. Verifica pontos de vertices
    assert len(dxf_data.points) >= 4

    # 4. Verifica textos do selo e tabela
    all_texts = [t["text"] for t in dxf_data.texts]

    # Verifica titulos e dados cadastrais no selo
    assert any("FAZENDA SANTA BÁRBARA" in t for t in all_texts)
    assert any("ANTÔNIO CARLOS DE ALBUQUERQUE" in t for t in all_texts)
    assert any("CREA-GO 98765/D" in t for t in all_texts)
    assert any("ART-2025-009988" in t for t in all_texts)
    assert any("ESCALA: 1:1.000" in t for t in all_texts)
    assert any("SIRGAS 2000" in t for t in all_texts)

    # Verifica presenca da tabela analitica de coordenadas
    assert any("QUADRO ANALÍTICO DE COORDENADAS" in t for t in all_texts)
    assert any("ABC-M-0001" in t for t in all_texts)
    assert any("ABC-M-0002" in t for t in all_texts)
    assert any("ABC-M-0003" in t for t in all_texts)
    assert any("ABC-M-0004" in t for t in all_texts)

    # Verifica presenca da seta de Norte e Escala Grafica
    assert any(t == "N" for t in all_texts)
    assert any("ESCALA GRÁFICA" in t for t in all_texts)


def test_generate_cad_sheet_a1_automatic_scale(tmp_path: Path, sample_trapezoid_vertices, sample_stamp):
    dxf_file = tmp_path / "prancha_a1_auto.dxf"

    # Deixar scale=None para testar a determinacao automatica da escala
    opts = DrawingLayoutOptions(
        paper_size=PaperSize.A1,
        orientation=SheetOrientation.LANDSCAPE,
        scale=None,
    )

    layout = generate_cad_sheet(
        vertices=sample_trapezoid_vertices,
        filepath=dxf_file,
        options=opts,
        stamp_data=sample_stamp,
    )

    assert dxf_file.exists()
    assert layout.scale in STANDARD_SCALES
    assert layout.scale > 0

    # Na folha A1 (841 x 594 mm), a gleba de 200m cabe perfeitamente em escala 1:500 ou 1:1000
    assert layout.scale in (500, 750, 1000)


def test_portrait_orientation(tmp_path: Path, sample_trapezoid_vertices, sample_stamp):
    dxf_file = tmp_path / "prancha_retrato.dxf"

    opts = DrawingLayoutOptions(
        paper_size=PaperSize.A3,
        orientation=SheetOrientation.PORTRAIT,
        scale=1250,
    )

    layout = generate_cad_sheet(
        vertices=sample_trapezoid_vertices,
        filepath=dxf_file,
        options=opts,
        stamp_data=sample_stamp,
    )

    assert dxf_file.exists()
    assert layout.paper_w_mm < layout.paper_h_mm
    assert math.isclose(layout.paper_w_mm, 297.0)
    assert math.isclose(layout.paper_h_mm, 420.0)


def test_drawing_without_optional_elements(tmp_path: Path, sample_trapezoid_vertices):
    dxf_file = tmp_path / "prancha_limpa.dxf"

    # Desativa tabela, carimbo, malha e seta
    opts = DrawingLayoutOptions(
        paper_size=PaperSize.A4,
        scale=2000,
        include_utm_grid=False,
        include_coordinate_table=False,
        include_north_arrow=False,
        include_graphic_scale=False,
        include_stamp=False,
    )

    layout = generate_cad_sheet(
        vertices=sample_trapezoid_vertices,
        filepath=dxf_file,
        options=opts,
    )

    assert dxf_file.exists()
    res = import_cad_dxf(dxf_file)
    # Nao deve conter camadas de tabela ou selo
    assert "PRANCHA_SELO" not in res.layers_found
    assert "PRANCHA_QUADRO_COORDENADAS" not in res.layers_found


def test_insufficient_vertices_error(tmp_path: Path):
    dxf_file = tmp_path / "erro.dxf"
    with pytest.raises(ValueError, match="no minimo 3 vertices"):
        generate_cad_sheet(
            [(0.0, 0.0), (100.0, 100.0)],
            filepath=dxf_file,
        )
