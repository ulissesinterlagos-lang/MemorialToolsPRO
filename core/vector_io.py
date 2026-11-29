"""Modulo de importacao e exportacao de vetores GIS e arquivos CAD.

Suporta:
1. Arquivos CAD (.dxf) via ezdxf:
   - Organizacao automatica em camadas tecnicas padronizadas:
     - PERIMETRO (polilinhas 2D/3D dos limites da gleba)
     - VERTICES (pontos/blocos e identificadores de vertices M/P/V)
     - TEXTOS_AZIMUTE_DISTANCIA (textos alinhados paralelamente a cada segmento com leitura técnica)
     - CONFRONTANTES (textos descritivos das confrontacoes externas)
     - MALHA_UTM (grade de coordenadas em cruzetas ou linhas com anotacao nas bordas)
   - Leitura de polilinhas, pontos e textos de arquivos DXF.
2. Arquivos GIS vetoriais via geopandas, pyogrio e shapely:
   - Shapefile (.shp)
   - GeoPackage (.gpkg)
   - GeoJSON (.geojson)
   - KML (.kml) com suporte completo a Placemarks, Poligonos, Linhas e Pontos
   - Preservacao rigorosa do Sistema Geodesico SIRGAS 2000 (Geograficas EPSG:4674 ou Zonas UTM EPSG:31978 a 31985).
"""

from __future__ import annotations

import math
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

import ezdxf
from ezdxf.enums import TextEntityAlignment
import geopandas as gpd
import numpy as np
import pyproj
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, mapping, shape

from core.geodesy import (
    EPSG_SIRGAS2000_GEOG,
    UTM_ZONES_SIRGAS2000,
    calculate_azimuth,
    calculate_bearing,
    calculate_horizontal_distance,
    format_bearing,
    format_dms,
    geodetic_to_utm,
    utm_to_geodetic,
)
from core.importers_points import TopoPoint
from core.memorial import MemorialVertex


CAD_LAYERS = {
    "PERIMETRO": {"color": 1},                 # 1 = Vermelho
    "VERTICES": {"color": 3},                  # 3 = Verde
    "TEXTOS_AZIMUTE_DISTANCIA": {"color": 4},  # 4 = Ciano
    "CONFRONTANTES": {"color": 6},             # 6 = Magenta
    "MALHA_UTM": {"color": 8},                 # 8 = Cinza escuro
}


@dataclass
class CadExportOptions:
    """Opcoes de estilizacao e configuracao para geracao de arquivos DXF."""
    dxf_version: str = "R2010"
    text_height_vertex: float = 1.8
    text_height_dimensions: float = 1.5
    text_height_confrontant: float = 2.0
    text_height_grid: float = 1.5
    include_grid: bool = True
    grid_spacing: float | None = None  # Se None, calculado dinamicamente
    use_bearings: bool = False         # True para rumo (ex: 45°12'30" NE), False para azimute


@dataclass
class DxfImportResult:
    """Resultado da extracao de entidades de um arquivo DXF."""
    polygons: list[list[tuple[float, float, float]]] = field(default_factory=list)
    linestrings: list[list[tuple[float, float, float]]] = field(default_factory=list)
    points: list[TopoPoint] = field(default_factory=list)
    texts: list[dict[str, Any]] = field(default_factory=list)
    layers_found: list[str] = field(default_factory=list)


# =============================================================================
# 1. MOTOR DE EXPORTACAO E IMPORTACAO CAD (.DXF)
# =============================================================================

def _compute_grid_spacing(extent_x: float, extent_y: float) -> float:
    """Determina espaçamento inteligente e estético para a malha UTM."""
    max_extent = max(extent_x, extent_y)
    if max_extent <= 150:
        return 20.0
    elif max_extent <= 350:
        return 50.0
    elif max_extent <= 800:
        return 100.0
    elif max_extent <= 2500:
        return 250.0
    elif max_extent <= 6000:
        return 500.0
    elif max_extent <= 15000:
        return 1000.0
    elif max_extent <= 30000:
        return 2500.0
    else:
        return 5000.0


def _normalize_text_angle(angle_deg: float) -> float:
    """Ajusta o ângulo do texto técnico para garantir legibilidade da esquerda para a direita.

    Em desenho técnico topográfico/CAD, textos não devem ficar invertidos de cabeça para baixo.
    """
    ang = angle_deg % 360.0
    if 90.0 < ang <= 270.0:
        ang = (ang + 180.0) % 360.0
    return ang


def export_cad_dxf(
    vertices: Sequence[MemorialVertex | TopoPoint | tuple[float, float] | tuple[float, float, float]],
    filepath: str | Path,
    options: CadExportOptions | None = None,
    property_name: str = "",
) -> None:
    """Exporta a poligonal topografica para arquivo DXF com separacao em camadas normatizadas."""
    opts = options or CadExportOptions()
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    if len(vertices) < 3:
        raise ValueError("Sao necessarios pelo menos 3 vertices para exportacao perimetral no CAD.")

    # Converte vertices para lista homogenea de registros
    norm_verts: list[dict[str, Any]] = []
    for idx, v in enumerate(vertices):
        if isinstance(v, MemorialVertex):
            norm_verts.append({
                "code": v.code,
                "x": v.easting,
                "y": v.northing,
                "z": v.altitude,
                "confrontant": v.confrontant,
                "boundary": v.boundary_desc or v.boundary_type,
            })
        elif isinstance(v, TopoPoint):
            norm_verts.append({
                "code": v.name,
                "x": v.easting,
                "y": v.northing,
                "z": v.elevation,
                "confrontant": str(v.attributes.get("confrontant", "")),
                "boundary": str(v.attributes.get("boundary", "")),
            })
        elif isinstance(v, (tuple, list)):
            x = float(v[0])
            y = float(v[1])
            z = float(v[2]) if len(v) > 2 else 0.0
            norm_verts.append({
                "code": f"P{idx + 1}",
                "x": x,
                "y": y,
                "z": z,
                "confrontant": "",
                "boundary": "",
            })

    doc = ezdxf.new(opts.dxf_version)
    msp = doc.modelspace()

    # Cria as camadas tecnicas padronizadas
    for layer_name, props in CAD_LAYERS.items():
        if layer_name not in doc.layers:
            doc.layers.add(name=layer_name, color=props["color"])

    # 1. CAMADA PERIMETRO (LWPOLYLINE fechada)
    poly_points_2d = [(v["x"], v["y"]) for v in norm_verts]
    msp.add_lwpolyline(
        poly_points_2d,
        close=True,
        dxfattribs={"layer": "PERIMETRO"},
    )

    # 2. CAMADA VERTICES (Pontos e identificadores textuais)
    for v in norm_verts:
        msp.add_point((v["x"], v["y"], v["z"]), dxfattribs={"layer": "VERTICES"})

        # Texto do vertice com offset diagonal estético
        t_vx = v["x"] + opts.text_height_vertex * 0.6
        t_vy = v["y"] + opts.text_height_vertex * 0.6
        txt_v = msp.add_text(
            v["code"],
            dxfattribs={
                "layer": "VERTICES",
                "height": opts.text_height_vertex,
            },
        )
        txt_v.set_placement((t_vx, t_vy), align=TextEntityAlignment.BOTTOM_LEFT)

    # 3. CAMADAS TEXTOS_AZIMUTE_DISTANCIA E CONFRONTANTES
    n_v = len(norm_verts)
    coords_x = [v["x"] for v in norm_verts]
    coords_y = [v["y"] for v in norm_verts]

    # Determina o centroide simples para direcionar o offset dos confrontantes para o lado externo
    cent_x = sum(coords_x) / n_v
    cent_y = sum(coords_y) / n_v

    for i in range(n_v):
        v1 = norm_verts[i]
        v2 = norm_verts[(i + 1) % n_v]

        dx = v2["x"] - v1["x"]
        dy = v2["y"] - v1["y"]
        dist = math.hypot(dx, dy)
        if dist < 1e-4:
            continue

        mid_x = (v1["x"] + v2["x"]) * 0.5
        mid_y = (v1["y"] + v2["y"]) * 0.5

        az = calculate_azimuth(v1["x"], v1["y"], v2["x"], v2["y"])

        # Vetor unitario tangencial e perpendicular
        ux = dx / dist
        uy = dy / dist
        # Normal perpendicular (esquerda da linha)
        nx = -uy
        ny = ux

        # Determina orientacao de leitura para nao ficar de cabeca para baixo
        angle_rad = math.atan2(dy, dx)
        angle_deg = math.degrees(angle_rad) % 360.0
        text_angle = _normalize_text_angle(angle_deg)

        # Rotulo de dimensao (Azimute ou Rumo + Distancia)
        if opts.use_bearings:
            dim_label = f"R: {format_bearing(az, 1)} - D: {dist:.2f}m"
        else:
            dim_label = f"Az: {format_dms(az, 0)} - D: {dist:.2f}m"

        # Offset para a cota de dimensao (rente a linha)
        offset_dist = opts.text_height_dimensions * 0.8
        # Posiciona levemente deslocado na normal
        pos_dim_x = mid_x + nx * offset_dist
        pos_dim_y = mid_y + ny * offset_dist

        txt_dim = msp.add_text(
            dim_label,
            dxfattribs={
                "layer": "TEXTOS_AZIMUTE_DISTANCIA",
                "height": opts.text_height_dimensions,
                "rotation": text_angle,
            },
        )
        txt_dim.set_placement((pos_dim_x, pos_dim_y), align=TextEntityAlignment.MIDDLE_CENTER)

        # Texto do Confrontante (posicionado no lado externo)
        confront = v1["confrontant"].strip()
        if confront:
            # Testa qual direcao normal aponta para fora do poligono (longe do centroide)
            dist_plus = math.hypot((mid_x + nx * 5.0) - cent_x, (mid_y + ny * 5.0) - cent_y)
            dist_minus = math.hypot((mid_x - nx * 5.0) - cent_x, (mid_y - ny * 5.0) - cent_y)
            out_nx, out_ny = (nx, ny) if dist_plus >= dist_minus else (-nx, -ny)

            offset_confront = opts.text_height_confrontant * 2.2
            pos_conf_x = mid_x + out_nx * offset_confront
            pos_conf_y = mid_y + out_ny * offset_confront

            txt_conf = msp.add_text(
                confront,
                dxfattribs={
                    "layer": "CONFRONTANTES",
                    "height": opts.text_height_confrontant,
                    "rotation": text_angle,
                },
            )
            txt_conf.set_placement((pos_conf_x, pos_conf_y), align=TextEntityAlignment.MIDDLE_CENTER)

    # 4. CAMADA MALHA_UTM (Grade técnica de amarraçao de coordenadas)
    if opts.include_grid:
        min_x, max_x = min(coords_x), max(coords_x)
        min_y, max_y = min(coords_y), max(coords_y)

        span_x = max_x - min_x
        span_y = max_y - min_y

        spacing = opts.grid_spacing or _compute_grid_spacing(span_x, span_y)

        # Margem de expansao para estetica do desenho
        pad_x = spacing * 0.5
        pad_y = spacing * 0.5

        start_x = math.floor((min_x - pad_x) / spacing) * spacing
        end_x = math.ceil((max_x + pad_x) / spacing) * spacing
        start_y = math.floor((min_y - pad_y) / spacing) * spacing
        end_y = math.ceil((max_y + pad_y) / spacing) * spacing

        # Linhas verticais (Este)
        curr_x = start_x
        while curr_x <= end_x + 1e-4:
            msp.add_line(
                (curr_x, start_y),
                (curr_x, end_y),
                dxfattribs={"layer": "MALHA_UTM"},
            )
            # Anota coordenada Este nas bordas inferior e superior
            lbl_e = f"E={curr_x:,.0f}".replace(",", ".")
            t_inf = msp.add_text(
                lbl_e,
                dxfattribs={"layer": "MALHA_UTM", "height": opts.text_height_grid, "rotation": 90.0},
            )
            t_inf.set_placement((curr_x, start_y - opts.text_height_grid * 1.5), align=TextEntityAlignment.MIDDLE_RIGHT)

            curr_x += spacing

        # Linhas horizontais (Norte)
        curr_y = start_y
        while curr_y <= end_y + 1e-4:
            msp.add_line(
                (start_x, curr_y),
                (end_x, curr_y),
                dxfattribs={"layer": "MALHA_UTM"},
            )
            # Anota coordenada Norte nas bordas esquerda e direita
            lbl_n = f"N={curr_y:,.0f}".replace(",", ".")
            t_esq = msp.add_text(
                lbl_n,
                dxfattribs={"layer": "MALHA_UTM", "height": opts.text_height_grid, "rotation": 0.0},
            )
            t_esq.set_placement((start_x - opts.text_height_grid * 1.5, curr_y), align=TextEntityAlignment.MIDDLE_RIGHT)

            curr_y += spacing

    doc.saveas(str(filepath))


def import_cad_dxf(filepath: str | Path) -> DxfImportResult:
    """Le arquivo CAD DXF e extrai entidades organizadas por camada e geometria."""
    filepath = Path(filepath)
    if not filepath.exists():
        raise FileNotFoundError(f"Arquivo DXF nao encontrado: {filepath}")

    doc = ezdxf.readfile(str(filepath))
    msp = doc.modelspace()
    result = DxfImportResult()

    result.layers_found = [layer.dxf.name for layer in doc.layers]

    # Extrai LWPOLYLINE
    for lw in msp.query("LWPOLYLINE"):
        pts_2d = lw.get_points(format="xy")
        is_closed = lw.closed
        pts_3d = [(float(x), float(y), 0.0) for x, y in pts_2d]
        if is_closed and len(pts_3d) >= 3:
            result.polygons.append(pts_3d)
        else:
            result.linestrings.append(pts_3d)

    # Extrai POLYLINE clássica (2D e 3D)
    for poly in msp.query("POLYLINE"):
        pts = [(float(v.dxf.location.x), float(v.dxf.location.y), float(v.dxf.location.z)) for v in poly.vertices]
        if poly.is_closed and len(pts) >= 3:
            result.polygons.append(pts)
        else:
            result.linestrings.append(pts)

    # Extrai LINE individuais
    lines = list(msp.query("LINE"))
    if lines:
        for l in lines:
            p_start = (float(l.dxf.start.x), float(l.dxf.start.y), float(l.dxf.start.z))
            p_end = (float(l.dxf.end.x), float(l.dxf.end.y), float(l.dxf.end.z))
            result.linestrings.append([p_start, p_end])

    # Extrai POINT
    for pt in msp.query("POINT"):
        x = float(pt.dxf.location.x)
        y = float(pt.dxf.location.y)
        z = float(pt.dxf.location.z)
        layer = pt.dxf.layer
        result.points.append(
            TopoPoint(
                name=f"PT_{len(result.points) + 1}",
                easting=x,
                northing=y,
                elevation=z,
                description=f"DXF Layer {layer}",
                source="DXF",
            )
        )

    # Extrai TEXT e MTEXT
    for txt in msp.query("TEXT MTEXT"):
        content = txt.dxf.text if txt.dxftype() == "TEXT" else txt.text
        pos = txt.dxf.insert
        layer = txt.dxf.layer
        result.texts.append({
            "text": content.strip(),
            "x": float(pos.x),
            "y": float(pos.y),
            "z": float(pos.z) if hasattr(pos, "z") else 0.0,
            "layer": layer,
        })

    return result


# =============================================================================
# 2. MOTOR DE IMPORTACAO E EXPORTACAO VETORIAL GIS (SHP, GPKG, GEOJSON, KML)
# =============================================================================

def _build_geodataframe_from_vertices(
    vertices: Sequence[MemorialVertex | TopoPoint | dict[str, Any]],
    geometry_type: str = "Polygon",  # "Polygon", "LineString", "Point"
    epsg: int = 31983,
    property_name: str = "Gleba",
    attributes: dict[str, Any] | None = None,
) -> gpd.GeoDataFrame:
    """Cria um GeoDataFrame com geometrias e atributos completos a partir dos vertices."""
    coords_list: list[tuple[float, float, float]] = []
    points_records: list[dict[str, Any]] = []

    for idx, v in enumerate(vertices):
        if isinstance(v, MemorialVertex):
            c_name = v.code
            cx = v.easting
            cy = v.northing
            cz = v.altitude
            confront = v.confrontant
            b_desc = v.boundary_desc or v.boundary_type
            role = v.segment_role
        elif isinstance(v, TopoPoint):
            c_name = v.name
            cx = v.easting
            cy = v.northing
            cz = v.elevation
            confront = str(v.attributes.get("confrontant", ""))
            b_desc = v.description
            role = str(v.attributes.get("role", ""))
        elif isinstance(v, dict):
            c_name = str(v.get("code") or v.get("name") or f"P{idx + 1}")
            cx = float(v.get("easting", v.get("x", 0.0)))
            cy = float(v.get("northing", v.get("y", 0.0)))
            cz = float(v.get("altitude", v.get("z", 0.0)))
            confront = str(v.get("confrontant", ""))
            b_desc = str(v.get("boundary", ""))
            role = str(v.get("role", ""))
        else:
            raise TypeError(f"Tipo de vertice nao suportado: {type(v)}")

        coords_list.append((cx, cy, cz))
        points_records.append({
            "codigo": c_name,
            "este_x": cx,
            "norte_y": cy,
            "cota_z": cz,
            "confront": confront,
            "limite": b_desc,
            "papel": role,
            "imovel": property_name,
        })

    crs = pyproj.CRS.from_epsg(epsg)

    if geometry_type.lower() == "point":
        geoms = [Point(c[0], c[1], c[2]) for c in coords_list]
        gdf = gpd.GeoDataFrame(points_records, geometry=geoms, crs=crs)
        return gdf

    elif geometry_type.lower() == "linestring":
        pts_2d = [(c[0], c[1]) for c in coords_list]
        if pts_2d[0] != pts_2d[-1]:
            pts_2d.append(pts_2d[0])
        line_geom = LineString(pts_2d)
        rec = {
            "imovel": property_name,
            "extensao_m": line_geom.length,
            "num_vert": len(coords_list),
        }
        if attributes:
            rec.update(attributes)
        gdf = gpd.GeoDataFrame([rec], geometry=[line_geom], crs=crs)
        return gdf

    else:  # Polygon (padrao)
        pts_2d = [(c[0], c[1]) for c in coords_list]
        if pts_2d[0] != pts_2d[-1]:
            pts_2d.append(pts_2d[0])
        poly_geom = Polygon(pts_2d)
        rec = {
            "imovel": property_name,
            "area_m2": poly_geom.area,
            "area_ha": poly_geom.area / 10000.0,
            "perimetro": poly_geom.length,
            "num_vert": len(coords_list),
        }
        if attributes:
            rec.update(attributes)
        gdf = gpd.GeoDataFrame([rec], geometry=[poly_geom], crs=crs)
        return gdf


def export_gis_vector(
    vertices: Sequence[MemorialVertex | TopoPoint | dict[str, Any]],
    filepath: str | Path,
    geometry_type: str = "Polygon",
    epsg: int = 31983,
    property_name: str = "Imóvel Topográfico",
    attributes: dict[str, Any] | None = None,
) -> None:
    """Exporta geometrias e atributos para Shapefile (.shp), GeoPackage (.gpkg), GeoJSON (.geojson) ou KML (.kml)."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    ext = path.suffix.lower()

    gdf = _build_geodataframe_from_vertices(
        vertices=vertices,
        geometry_type=geometry_type,
        epsg=epsg,
        property_name=property_name,
        attributes=attributes,
    )

    if ext == ".kml":
        export_kml(
            gdf=gdf,
            filepath=path,
            property_name=property_name,
            source_epsg=epsg,
        )
    elif ext == ".gpkg":
        gdf.to_file(str(path), driver="GPKG", engine="pyogrio")
    elif ext == ".shp":
        gdf.to_file(str(path), driver="ESRI Shapefile", engine="pyogrio")
    elif ext in (".geojson", ".json"):
        gdf.to_file(str(path), driver="GeoJSON", engine="pyogrio")
    else:
        raise ValueError(f"Extensao de arquivo nao suportada: '{ext}'. Use .shp, .gpkg, .geojson ou .kml.")


def import_gis_vector(
    filepath: str | Path,
    target_epsg: int | None = None,
) -> gpd.GeoDataFrame:
    """Importa arquivo GIS vetorial (SHP, GPKG, GeoJSON, KML) para GeoDataFrame com reprojecao opcional."""
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Arquivo vetorial nao encontrado: {path}")

    ext = path.suffix.lower()

    if ext == ".kml":
        gdf = import_kml(path)
    else:
        try:
            gdf = gpd.read_file(str(path), engine="pyogrio")
        except Exception:
            gdf = gpd.read_file(str(path))

    # Se o CRS nao estiver definido, define como SIRGAS 2000 geografico ou projeta
    if gdf.crs is None:
        gdf = gdf.set_crs(epsg=EPSG_SIRGAS2000_GEOG)

    if target_epsg is not None:
        try:
            current_epsg = gdf.crs.to_epsg() if gdf.crs else None
        except Exception:
            current_epsg = None

        if current_epsg is None or current_epsg != target_epsg:
            gdf = gdf.to_crs(epsg=target_epsg)

    return gdf


# =============================================================================
# 3. PARSER E GERADOR ROBUSTO DE KML (KEYHOLE MARKUP LANGUAGE 2.2)
# =============================================================================

def export_kml(
    gdf: gpd.GeoDataFrame,
    filepath: str | Path,
    property_name: str = "Levantamento Topografico",
    source_epsg: int = 31983,
) -> None:
    """Gera arquivo KML 2.2 padronizado com geometrias reprojetadas para SIRGAS 2000 Geograficas (WGS84/EPSG:4674)."""
    path = Path(filepath)

    # KML exige coordenadas geograficas (Longitude, Latitude)
    if gdf.crs is None:
        gdf_wgs = gdf.set_crs(epsg=source_epsg).to_crs(epsg=EPSG_SIRGAS2000_GEOG)
    else:
        gdf_wgs = gdf.to_crs(epsg=EPSG_SIRGAS2000_GEOG)

    kml = ET.Element("kml", xmlns="http://www.opengis.net/kml/2.2")
    doc = ET.SubElement(kml, "Document")
    doc_name = ET.SubElement(doc, "name")
    doc_name.text = property_name

    # Estilo de Linha / Poligono com transparencia estetica
    style = ET.SubElement(doc, "Style", id="topoPolyStyle")
    line_style = ET.SubElement(style, "LineStyle")
    ET.SubElement(line_style, "color").text = "ff0000ff"  # Vermelho opaco (aabbggrr)
    ET.SubElement(line_style, "width").text = "2.5"
    poly_style = ET.SubElement(style, "PolyStyle")
    ET.SubElement(poly_style, "color").text = "7f00ff00"  # Verde semi-transparente
    ET.SubElement(poly_style, "outline").text = "1"

    for idx, row in gdf_wgs.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue

        placemark = ET.SubElement(doc, "Placemark")
        p_name = ET.SubElement(placemark, "name")
        p_name.text = str(row.get("imovel") or row.get("codigo") or f"Elemento_{idx + 1}")

        # Tabela descritiva de atributos em HTML
        desc_lines = ["<table border='1' cellspacing='0' cellpadding='3'>"]
        for col in gdf_wgs.columns:
            if col != "geometry":
                val = row[col]
                desc_lines.append(f"<tr><td><b>{col}</b></td><td>{val}</td></tr>")
        desc_lines.append("</table>")
        ET.SubElement(placemark, "description").text = "".join(desc_lines)
        ET.SubElement(placemark, "styleUrl").text = "#topoPolyStyle"

        # ExtendedData para campos estruturados
        ext_data = ET.SubElement(placemark, "ExtendedData")
        for col in gdf_wgs.columns:
            if col != "geometry":
                data_el = ET.SubElement(ext_data, "Data", name=str(col))
                ET.SubElement(data_el, "value").text = str(row[col])

        # Serializacao de geometria
        if geom.geom_type == "Point":
            pt_el = ET.SubElement(placemark, "Point")
            coords_el = ET.SubElement(pt_el, "coordinates")
            z = geom.z if geom.has_z else 0.0
            coords_el.text = f"{geom.x:.8f},{geom.y:.8f},{z:.2f}"

        elif geom.geom_type in ("LineString", "LinearRing"):
            line_el = ET.SubElement(placemark, "LineString")
            ET.SubElement(line_el, "tessellate").text = "1"
            coords_el = ET.SubElement(line_el, "coordinates")
            coord_str = " ".join([f"{x:.8f},{y:.8f},0.0" for x, y in geom.coords])
            coords_el.text = coord_str

        elif geom.geom_type == "MultiLineString":
            mg_el = ET.SubElement(placemark, "MultiGeometry")
            for line in geom.geoms:
                line_el = ET.SubElement(mg_el, "LineString")
                ET.SubElement(line_el, "tessellate").text = "1"
                coords_el = ET.SubElement(line_el, "coordinates")
                coord_str = " ".join([f"{x:.8f},{y:.8f},0.0" for x, y in line.coords])
                coords_el.text = coord_str

        elif geom.geom_type == "Polygon":
            poly_el = ET.SubElement(placemark, "Polygon")
            ET.SubElement(poly_el, "tessellate").text = "1"
            outer_el = ET.SubElement(poly_el, "outerBoundaryIs")
            ring_el = ET.SubElement(outer_el, "LinearRing")
            coords_el = ET.SubElement(ring_el, "coordinates")
            coord_str = " ".join([f"{x:.8f},{y:.8f},0.0" for x, y in geom.exterior.coords])
            coords_el.text = coord_str
            for interior in geom.interiors:
                inner_el = ET.SubElement(poly_el, "innerBoundaryIs")
                ring_in = ET.SubElement(inner_el, "LinearRing")
                coords_in = ET.SubElement(ring_in, "coordinates")
                coords_in.text = " ".join([f"{x:.8f},{y:.8f},0.0" for x, y in interior.coords])

        elif geom.geom_type == "MultiPolygon":
            mg_el = ET.SubElement(placemark, "MultiGeometry")
            for poly in geom.geoms:
                poly_el = ET.SubElement(mg_el, "Polygon")
                ET.SubElement(poly_el, "tessellate").text = "1"
                outer_el = ET.SubElement(poly_el, "outerBoundaryIs")
                ring_el = ET.SubElement(outer_el, "LinearRing")
                coords_el = ET.SubElement(ring_el, "coordinates")
                coord_str = " ".join([f"{x:.8f},{y:.8f},0.0" for x, y in poly.exterior.coords])
                coords_el.text = coord_str
                for interior in poly.interiors:
                    inner_el = ET.SubElement(poly_el, "innerBoundaryIs")
                    ring_in = ET.SubElement(inner_el, "LinearRing")
                    coords_in = ET.SubElement(ring_in, "coordinates")
                    coords_in.text = " ".join([f"{x:.8f},{y:.8f},0.0" for x, y in interior.coords])

    tree = ET.ElementTree(kml)
    ET.indent(tree, space="  ", level=0)
    tree.write(str(path), encoding="utf-8", xml_declaration=True)


def import_kml(filepath: str | Path) -> gpd.GeoDataFrame:
    """Interpreta arquivo KML extraindo geometrias e tabela de dados estendidos."""
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Arquivo KML nao encontrado: {path}")

    tree = ET.parse(str(path))
    root = tree.getroot()

    def _find_all(element, tag_name: str):
        # Busca flexivel por tag com ou sem namespace
        results = []
        for elem in element.iter():
            if elem.tag.endswith(tag_name):
                results.append(elem)
        return results

    placemarks = _find_all(root, "Placemark")
    records: list[dict[str, Any]] = []
    geometries: list[Any] = []

    for idx, pm in enumerate(placemarks):
        rec: dict[str, Any] = {}

        # Nome
        name_nodes = [el for el in pm if el.tag.endswith("name")]
        rec["name"] = name_nodes[0].text if name_nodes and name_nodes[0].text else f"Feature_{idx + 1}"

        # Descricao
        desc_nodes = [el for el in pm if el.tag.endswith("description")]
        if desc_nodes and desc_nodes[0].text:
            rec["description"] = desc_nodes[0].text

        # ExtendedData / Data
        for data_node in _find_all(pm, "Data"):
            attr_name = data_node.attrib.get("name")
            val_nodes = [el for el in data_node if el.tag.endswith("value")]
            if attr_name and val_nodes:
                rec[attr_name] = val_nodes[0].text

        # Geometria
        geom = None

        # Point
        pt_nodes = _find_all(pm, "Point")
        if pt_nodes:
            coord_nodes = _find_all(pt_nodes[0], "coordinates")
            if coord_nodes and coord_nodes[0].text:
                parts = [p.strip() for p in coord_nodes[0].text.strip().split(",")]
                if len(parts) >= 2:
                    lon, lat = float(parts[0]), float(parts[1])
                    alt = float(parts[2]) if len(parts) > 2 else 0.0
                    geom = Point(lon, lat, alt)

        # LineString
        if geom is None:
            ls_nodes = _find_all(pm, "LineString")
            if ls_nodes:
                lines = []
                for l_node in ls_nodes:
                    coord_nodes = _find_all(l_node, "coordinates")
                    if coord_nodes and coord_nodes[0].text:
                        coord_tuples = []
                        for token in coord_nodes[0].text.strip().split():
                            p_parts = token.split(",")
                            if len(p_parts) >= 2:
                                coord_tuples.append((float(p_parts[0]), float(p_parts[1])))
                        if len(coord_tuples) >= 2:
                            lines.append(LineString(coord_tuples))
                if len(lines) == 1:
                    geom = lines[0]
                elif len(lines) > 1:
                    geom = MultiLineString(lines)

        # Polygon
        if geom is None:
            poly_nodes = _find_all(pm, "Polygon")
            if poly_nodes:
                polys = []
                for p_node in poly_nodes:
                    outer_nodes = _find_all(p_node, "outerBoundaryIs")
                    ring_nodes = _find_all(outer_nodes[0], "LinearRing") if outer_nodes else _find_all(p_node, "LinearRing")
                    if ring_nodes:
                        coord_nodes = _find_all(ring_nodes[0], "coordinates")
                        if coord_nodes and coord_nodes[0].text:
                            ext_tuples = []
                            for token in coord_nodes[0].text.strip().split():
                                p_parts = token.split(",")
                                if len(p_parts) >= 2:
                                    ext_tuples.append((float(p_parts[0]), float(p_parts[1])))
                            if len(ext_tuples) >= 3:
                                holes = []
                                inner_nodes = _find_all(p_node, "innerBoundaryIs")
                                for in_node in inner_nodes:
                                    in_rings = _find_all(in_node, "LinearRing")
                                    if in_rings:
                                        in_coords = _find_all(in_rings[0], "coordinates")
                                        if in_coords and in_coords[0].text:
                                            hole_tuples = []
                                            for token in in_coords[0].text.strip().split():
                                                p_parts = token.split(",")
                                                if len(p_parts) >= 2:
                                                    hole_tuples.append((float(p_parts[0]), float(p_parts[1])))
                                            if len(hole_tuples) >= 3:
                                                holes.append(hole_tuples)
                                polys.append(Polygon(shell=ext_tuples, holes=holes if holes else None))
                if len(polys) == 1:
                    geom = polys[0]
                elif len(polys) > 1:
                    geom = MultiPolygon(polys)

        if geom is not None:
            records.append(rec)
            geometries.append(geom)

    crs = pyproj.CRS.from_epsg(EPSG_SIRGAS2000_GEOG)
    return gpd.GeoDataFrame(records, geometry=geometries, crs=crs)
