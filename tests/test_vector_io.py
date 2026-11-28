"""Testes unitarios para o modulo de importacao e exportacao vetorial GIS e CAD (core/vector_io.py)."""

import math
from pathlib import Path
import pytest
import geopandas as gpd
from shapely.geometry import Point, Polygon

from core.importers_points import TopoPoint
from core.memorial import MemorialVertex
from core.vector_io import (
    CadExportOptions,
    export_cad_dxf,
    export_gis_vector,
    export_kml,
    import_cad_dxf,
    import_gis_vector,
    import_kml,
)


@pytest.fixture
def sample_survey_vertices() -> list[MemorialVertex]:
    """Retorna poligono quadrado regular em UTM 23S (500000, 8000000)."""
    return [
        MemorialVertex(
            code="ABC-M-0001",
            easting=500000.0,
            northing=8000000.0,
            altitude=750.0,
            confrontant="Estância Bela Vista",
            boundary_type="LA1",
            boundary_desc="cerca de arame",
        ),
        MemorialVertex(
            code="ABC-M-0002",
            easting=500200.0,
            northing=8000000.0,
            altitude=752.0,
            confrontant="Estrada Municipal",
            boundary_type="LA4",
            boundary_desc="faixa de domínio",
        ),
        MemorialVertex(
            code="ABC-M-0003",
            easting=500200.0,
            northing=8000200.0,
            altitude=755.0,
            confrontant="Córrego Fundo",
            boundary_type="LN1",
            boundary_desc="talvegue natural",
        ),
        MemorialVertex(
            code="ABC-M-0004",
            easting=500000.0,
            northing=8000200.0,
            altitude=751.5,
            confrontant="Sítio das Flores",
            boundary_type="LA1",
            boundary_desc="muro de alvenaria",
        ),
    ]


def test_export_and_import_cad_dxf_layers(tmp_path: Path, sample_survey_vertices):
    dxf_file = tmp_path / "poligonal_obra.dxf"

    # Exportar para DXF
    options = CadExportOptions(
        dxf_version="R2010",
        include_grid=True,
        grid_spacing=100.0,
        use_bearings=False,
    )
    export_cad_dxf(sample_survey_vertices, dxf_file, options=options)

    assert dxf_file.exists()
    assert dxf_file.stat().st_size > 0

    # Importar e verificar camadas e entidades geradas
    res = import_cad_dxf(dxf_file)

    # Verifica se as camadas obrigatorias estao no arquivo
    expected_layers = {"PERIMETRO", "VERTICES", "TEXTOS_AZIMUTE_DISTANCIA", "CONFRONTANTES", "MALHA_UTM"}
    assert expected_layers.issubset(set(res.layers_found))

    # Verifica se o poligono perimetral foi reconhecido
    assert len(res.polygons) >= 1
    poly = res.polygons[0]
    assert len(poly) >= 4

    # Verifica se os pontos de vertices foram criados
    assert len(res.points) == 4

    # Verifica se textos de dimensao, vertice e confrontantes foram exportados
    all_texts = [t["text"] for t in res.texts]
    assert any("ABC-M-0001" in t for t in all_texts)
    assert any("Az:" in t or "200.00m" in t for t in all_texts)
    assert any("Estância Bela Vista" in t for t in all_texts)
    assert any("E=500.000" in t or "N=8.000.000" in t for t in all_texts)


def test_export_and_import_shapefile(tmp_path: Path, sample_survey_vertices):
    shp_file = tmp_path / "gleba_rural.shp"

    # Exportar Poligono para Shapefile em SIRGAS 2000 UTM 23S (EPSG:31983)
    export_gis_vector(
        vertices=sample_survey_vertices,
        filepath=shp_file,
        geometry_type="Polygon",
        epsg=31983,
        property_name="Fazenda Vale Verde",
        attributes={"propriet": "Joao da Silva", "matricula": "1234"},
    )

    assert shp_file.exists()
    assert (tmp_path / "gleba_rural.shx").exists()
    assert (tmp_path / "gleba_rural.dbf").exists()

    # Importar de volta
    gdf = import_gis_vector(shp_file)
    assert len(gdf) == 1
    assert gdf.crs.to_epsg() == 31983

    # Validar area (200m x 200m = 40.000 m2 = 4,0 ha)
    geom = gdf.geometry.iloc[0]
    assert isinstance(geom, Polygon)
    assert math.isclose(geom.area, 40000.0, abs_tol=1e-2)
    assert math.isclose(geom.length, 800.0, abs_tol=1e-2)

    # Validar atributos
    assert gdf.iloc[0]["imovel"] == "Fazenda Vale Verde"
    assert gdf.iloc[0]["propriet"] == "Joao da Silva"


def test_export_and_import_geopackage(tmp_path: Path, sample_survey_vertices):
    gpkg_file = tmp_path / "gleba_cadastro.gpkg"

    # Exportar pontos dos vertices para GeoPackage
    export_gis_vector(
        vertices=sample_survey_vertices,
        filepath=gpkg_file,
        geometry_type="Point",
        epsg=31983,
        property_name="Fazenda Vale Verde",
    )

    assert gpkg_file.exists()

    gdf_pts = import_gis_vector(gpkg_file)
    assert len(gdf_pts) == 4
    assert gdf_pts.crs.to_epsg() == 31983

    # Verifica o primeiro ponto
    p1 = gdf_pts.iloc[0]
    assert p1["codigo"] == "ABC-M-0001"
    assert math.isclose(p1.geometry.x, 500000.0, abs_tol=1e-2)
    assert math.isclose(p1.geometry.y, 8000000.0, abs_tol=1e-2)
    assert p1["confront"] == "Estância Bela Vista"


def test_export_and_import_geojson(tmp_path: Path, sample_survey_vertices):
    geojson_file = tmp_path / "perimetro.geojson"

    # Exportar Linha de Limite para GeoJSON
    export_gis_vector(
        vertices=sample_survey_vertices,
        filepath=geojson_file,
        geometry_type="LineString",
        epsg=31983,
        property_name="Fazenda Vale Verde",
    )

    assert geojson_file.exists()

    gdf = import_gis_vector(geojson_file)
    assert len(gdf) == 1
    assert gdf.crs.to_epsg() == 31983
    assert math.isclose(gdf.geometry.iloc[0].length, 800.0, abs_tol=1e-2)


def test_export_and_import_kml(tmp_path: Path, sample_survey_vertices):
    kml_file = tmp_path / "gleba_google_earth.kml"

    # Exportar para KML (deve reprojetar internamente para Geograficas SIRGAS 2000)
    export_gis_vector(
        vertices=sample_survey_vertices,
        filepath=kml_file,
        geometry_type="Polygon",
        epsg=31983,
        property_name="Gleba Demonstrativa",
        attributes={"proprietario": "Carlos Drummond", "area_declarada": "4.0 ha"},
    )

    assert kml_file.exists()
    content = kml_file.read_text(encoding="utf-8")
    assert "<kml" in content
    assert "Gleba Demonstrativa" in content
    assert "<Polygon>" in content
    assert "<coordinates>" in content

    # Importar KML de volta
    gdf_kml = import_gis_vector(kml_file)
    assert len(gdf_kml) >= 1
    # CRS em KML e geografico (EPSG:4674)
    assert gdf_kml.crs.to_epsg() == 4674

    # Reprojetar para UTM 23S e verificar que a area de 40.000m² se preservou
    gdf_utm = gdf_kml.to_crs(epsg=31983)
    poly = gdf_utm.geometry.iloc[0]
    assert math.isclose(poly.area, 40000.0, rel_tol=1e-3)


def test_reprojection_during_import(tmp_path: Path, sample_survey_vertices):
    gpkg_file = tmp_path / "reproj_test.gpkg"

    # Salva em UTM 23S
    export_gis_vector(
        vertices=sample_survey_vertices,
        filepath=gpkg_file,
        geometry_type="Polygon",
        epsg=31983,
    )

    # Importa solicitando conversao direta para Geograficas SIRGAS 2000 (EPSG:4674)
    gdf_geog = import_gis_vector(gpkg_file, target_epsg=4674)
    assert gdf_geog.crs.to_epsg() == 4674
    geom = gdf_geog.geometry.iloc[0]
    # Longitudes no Brasil sao negativas (-74 a -34)
    bounds = geom.bounds
    assert -74.0 <= bounds[0] <= -34.0
    assert -34.0 <= bounds[1] <= 6.0


def test_dxf_insufficient_vertices(tmp_path: Path):
    dxf_file = tmp_path / "erro.dxf"
    with pytest.raises(ValueError, match="pelo menos 3 vertices"):
        export_cad_dxf(
            [TopoPoint("P1", 100.0, 100.0), TopoPoint("P2", 200.0, 200.0)],
            dxf_file,
        )
