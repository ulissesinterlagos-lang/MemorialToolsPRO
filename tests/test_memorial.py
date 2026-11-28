"""Testes unitarios para o gerador de memoriais descritivos multi-padrao (core/memorial.py)."""

import math
from pathlib import Path
import pytest
import docx

from core.memorial import (
    MemorialGenerator,
    MemorialMetadata,
    MemorialStandard,
    MemorialVertex,
    format_area_br,
    format_linear_br,
)


@pytest.fixture
def sample_metadata() -> MemorialMetadata:
    return MemorialMetadata(
        imovel_nome="Fazenda Santa Maria",
        proprietario_ou_requerente="Sebastião Pereira de Souza",
        cpf_cnpj="123.456.789-00",
        municipio="Rio Verde",
        uf="GO",
        comarca="Rio Verde",
        circunscricao_cartorio="1º Ofício de Registro de Imóveis",
        matricula_ou_transcricao="12.345",
        cns_cartorio="02.123-4",
        codigo_sncr="950.045.678.901-2",
        codigo_car="GO-5218805-A1B2C3D4E5",
        responsavel_tecnico="Eng. Cartógrafo João da Silva",
        qualificacao_tecnica="Engenheiro Cartógrafo e Agrimensor",
        registro_profissional="CREA-GO 12345/D",
        art_trt="ART-GO-2025-998877",
        data_levantamento="15 de Março de 2025",
        datum="SIRGAS 2000",
        zona_utm=22,
        meridiano_central=-51,
        lote="15",
        quadra="08",
        loteamento="Jardim das Palmeiras",
        bairro="Parque Industrial",
        tempo_posse="mais de 20 (vinte) anos",
        tipo_posse="mansa, pacífica, contínua e ininterrupta, sem qualquer oposição",
        origem_posse="ocupação originária e construção de benfeitorias",
    )


@pytest.fixture
def sample_polygon_vertices() -> list[MemorialVertex]:
    """Retorna poligono quadrado regular de 100m x 100m (area = 10.000m² = 1,0000 ha)."""
    return [
        MemorialVertex(
            code="ABC-M-0001",
            easting=500000.0,
            northing=8000000.0,
            altitude=750.0,
            confrontant="Estância Boa Vista (Matrícula 4.567)",
            confrontant_mat="4567",
            boundary_type="LA1",
            boundary_desc="cerca de arame liso de 5 fios",
            segment_role="frente",
        ),
        MemorialVertex(
            code="ABC-M-0002",
            easting=500100.0,
            northing=8000000.0,
            altitude=751.2,
            confrontant="Estrada Municipal RM-101",
            boundary_type="LA4",
            boundary_desc="faixa de domínio da estrada",
            segment_role="lateral_direita",
        ),
        MemorialVertex(
            code="ABC-M-0003",
            easting=500100.0,
            northing=8000100.0,
            altitude=753.0,
            confrontant="Córrego dos Macacos",
            boundary_type="LN1",
            boundary_desc="margem esquerda do curso d'água",
            segment_role="fundos",
        ),
        MemorialVertex(
            code="ABC-M-0004",
            easting=500000.0,
            northing=8000100.0,
            altitude=752.1,
            confrontant="Sítio Primavera (Matrícula 8.910)",
            confrontant_mat="8910",
            boundary_type="LA1",
            boundary_desc="cerca de arame farpado",
            segment_role="lateral_esquerda",
        ),
    ]


def test_format_helpers():
    area_str = format_area_br(10000.0)
    assert "10.000,00 m²" in area_str
    assert "1,0000 ha" in area_str

    dist_str = format_linear_br(125.456, decimals=2)
    assert dist_str == "125,46 m"


def test_generator_area_and_perimeter_calc(sample_metadata, sample_polygon_vertices):
    gen = MemorialGenerator(sample_metadata, sample_polygon_vertices)
    assert math.isclose(gen.area_m2, 10000.0, abs_tol=1e-4)
    assert math.isclose(gen.perimeter_m, 400.0, abs_tol=1e-4)


def test_insufficient_vertices(sample_metadata):
    with pytest.raises(ValueError):
        MemorialGenerator(sample_metadata, [
            MemorialVertex("M-01", 100.0, 100.0),
            MemorialVertex("M-02", 200.0, 200.0),
        ])


def test_generate_incra_sigef_text(sample_metadata, sample_polygon_vertices):
    gen = MemorialGenerator(sample_metadata, sample_polygon_vertices)
    text = gen.generate_text(MemorialStandard.INCRA_SIGEF)

    assert "PADRÃO INCRA / SIGEF" in text
    assert "FAZENDA SANTA MARIA" in text
    assert "10.000,00 m² (1,0000 ha)" in text
    assert "400,00 m" in text
    assert "ABC-M-0001" in text
    assert "ABC-M-0002" in text
    assert "ABC-M-0003" in text
    assert "ABC-M-0004" in text
    # Azimute de (500000, 8000000) para (500100, 8000000) e 90 graus
    assert "90°00'00" in text
    # Fechamento no vertice inicial
    assert "fechando a poligonal e encerrando a área" in text
    assert "CREA-GO 12345/D" in text
    assert "ART-GO-2025-998877" in text


def test_generate_cartorio_text(sample_metadata, sample_polygon_vertices):
    gen = MemorialGenerator(sample_metadata, sample_polygon_vertices)
    text = gen.generate_text(MemorialStandard.CARTORIO_REGISTRO)

    assert "LEI FEDERAL Nº 6.015/1973" in text
    assert "Sebastião Pereira de Souza" in text
    assert "12.345" in text
    assert "rumo 90°00'00" in text or "rumo" in text
    assert "Estância Boa Vista" in text
    assert "retornando ao vértice inicial ABC-M-0001" in text


def test_generate_prefeitura_loteamento_text(sample_metadata, sample_polygon_vertices):
    gen = MemorialGenerator(sample_metadata, sample_polygon_vertices)
    text = gen.generate_text(MemorialStandard.PREFEITURA_LOTEAMENTO)

    assert "LEI FEDERAL Nº 6.766/1979" in text
    assert "LOTE: 15 | QUADRA: 08" in text
    assert "Jardim das Palmeiras" in text
    assert "FRENTE" in text
    assert "LATERAL DIREITA" in text
    assert "LATERAL ESQUERDA" in text
    assert "FUNDOS" in text
    assert "100,00 m" in text


def test_generate_usucapiao_text(sample_metadata, sample_polygon_vertices):
    gen = MemorialGenerator(sample_metadata, sample_polygon_vertices)
    text = gen.generate_text(MemorialStandard.USUCAPIAO)

    assert "PROVIMENTO CNJ Nº 65/2017" in text
    assert "mais de 20 (vinte) anos" in text
    assert "mansa, pacífica, contínua e ininterrupta" in text
    assert "ROL DOS CONFRONTANTES PARA FINS DE NOTIFICAÇÃO" in text
    assert "Estância Boa Vista" in text
    assert "Córrego dos Macacos" in text
    assert "DECLARAÇÃO DO RESPONSÁVEL TÉCNICO" in text
    assert "sem qualquer sobreposição a imóveis públicos" in text


def test_save_txt_and_docx(tmp_path: Path, sample_metadata, sample_polygon_vertices):
    gen = MemorialGenerator(sample_metadata, sample_polygon_vertices)

    # 1. Salvar em .txt
    txt_path = tmp_path / "memorial_teste.txt"
    gen.save_txt(MemorialStandard.INCRA_SIGEF, txt_path)
    assert txt_path.exists()
    content = txt_path.read_text(encoding="utf-8")
    assert len(content) > 100
    assert "PADRÃO INCRA / SIGEF" in content

    # 2. Salvar em .docx
    docx_path = tmp_path / "memorial_teste.docx"
    gen.save_docx(MemorialStandard.USUCAPIAO, docx_path)
    assert docx_path.exists()
    assert docx_path.stat().st_size > 0

    # 3. Ler o .docx gerado e verificar se possui paragrafos esperados
    doc = docx.Document(str(docx_path))
    doc_text = " ".join([p.text for p in doc.paragraphs])
    assert "MEMORIAL DESCRITIVO" in doc_text
    assert "PROCESSO DE USUCAPIÃO" in doc_text
    assert "Fazenda Santa Maria" in doc_text or "FAZENDA SANTA MARIA" in doc_text
    assert "ABC-M-0001" in doc_text
