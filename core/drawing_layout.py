"""Modulo de geracao automatica de pranchas topograficas, quadro de coordenadas e carimbo ABNT em CAD DXF.

Implementa os padroes das normas tecnicas brasileiras:
- ABNT NBR 13133 (Execucao de Levantamento Topografico)
- ABNT NBR 10068 / NBR 6492 (Folha de Desenho, Formato, Layout e Carimbo / Selo)
- Norma Tecnica de Georreferenciamento de Imoveis Rurais (INCRA 3a Edicao)

Recursos:
1. Formatos padronizados ABNT (A0, A1, A2, A3, A4) em orientacao Paisagem ou Retrato.
2. Posicionamento automatico e calculo de escala de engenharia ideal (ex: 1:500, 1:1.000, 1:2.000, 1:2.500, 1:5.000, etc.).
3. Margem e moldura da prancha com margem esquerda de encadernacao (25mm) e margens perimetrais.
4. Malha de coordenadas UTM com cruzetas internas e anotacoes nas bordas.
5. Quadro analitico de vertices e lados (Vertice, Coordenada Norte, Coordenada Este, Cota Z, Azimute, Distancia, Confrontante).
6. Seta indicativa do Norte (Norte Geografico / Quadricula).
7. Escala grafica graduada e escala numerica de precisao.
8. Carimbo / Selo tecnico ABNT no canto inferior direito com preenchimento completo de metadados, ART/TRT e assinaturas.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Sequence

import ezdxf
from ezdxf.enums import TextEntityAlignment
import numpy as np

from core.geodesy import (
    calculate_azimuth,
    calculate_horizontal_distance,
    format_dms,
    polygon_area_and_perimeter,
)
from core.importers_points import TopoPoint
from core.memorial import MemorialMetadata, MemorialVertex, format_area_br, format_linear_br


class PaperSize(str, Enum):
    """Formatos padronizados de papel conforme norma ABNT NBR 10068 (dimensoes em mm)."""
    A0 = "A0"  # 1189 x 841 mm
    A1 = "A1"  # 841 x 594 mm
    A2 = "A2"  # 594 x 420 mm
    A3 = "A3"  # 420 x 297 mm
    A4 = "A4"  # 297 x 210 mm
    CUSTOM = "CUSTOM"


class SheetOrientation(str, Enum):
    """Orientacao da folha de desenho."""
    LANDSCAPE = "LANDSCAPE"
    PORTRAIT = "PORTRAIT"


# Dimensoes em milimetros (Largura x Altura no modo Paisagem)
PAPER_DIMENSIONS_MM: dict[PaperSize, tuple[float, float]] = {
    PaperSize.A0: (1189.0, 841.0),
    PaperSize.A1: (841.0, 594.0),
    PaperSize.A2: (594.0, 420.0),
    PaperSize.A3: (420.0, 297.0),
    PaperSize.A4: (297.0, 210.0),
}

# Margens padroes ABNT em milimetros (Esquerda, Direita, Superior, Inferior)
PAPER_MARGINS_MM: dict[PaperSize, tuple[float, float, float, float]] = {
    PaperSize.A0: (25.0, 10.0, 10.0, 10.0),
    PaperSize.A1: (25.0, 10.0, 10.0, 10.0),
    PaperSize.A2: (25.0, 10.0, 10.0, 10.0),
    PaperSize.A3: (25.0, 10.0, 10.0, 10.0),
    PaperSize.A4: (25.0, 10.0, 10.0, 10.0),
}

STANDARD_SCALES: list[int] = [
    100, 200, 250, 500, 750, 1000, 1250, 1500, 2000, 2500, 3000, 4000, 5000, 7500, 10000, 15000, 20000, 25000, 50000
]


@dataclass
class StampData:
    """Informacoes cadastrais e tecnicas para o carimbo / selo da prancha."""
    imovel_nome: str = "IMÓVEL TOPOGRÁFICO"
    proprietario: str = "PROPRIETÁRIO DECLARADO"
    cpf_cnpj: str = ""
    municipio: str = "MUNICÍPIO"
    uf: str = "UF"
    comarca: str = ""
    matricula: str = ""
    codigo_incra_sncr: str = ""
    codigo_car: str = ""
    responsavel_tecnico: str = "RESPONSÁVEL TÉCNICO"
    qualificacao_tecnica: str = "Engenheiro Agrimensor"
    registro_crea_cft: str = "CREA/CFT"
    art_trt: str = "ART/TRT Nº"
    data_levantamento: str = "MARÇO / 2025"
    escala: str = "1:1.000"
    folha: str = "01/01"
    area_m2: float = 0.0
    perimetro_m: float = 0.0
    datum: str = "SIRGAS 2000"
    zona_utm: int = 23
    meridiano_central: int = -45
    titulo_prancha: str = "PLANTA TOPOGRÁFICA PLANIMÉTRICA CADASTRAL"


@dataclass
class DrawingLayoutOptions:
    """Configuracoes de layout, estilo e montagem da prancha tecnica em DXF."""
    dxf_version: str = "R2010"
    paper_size: PaperSize = PaperSize.A3
    orientation: SheetOrientation = SheetOrientation.LANDSCAPE
    scale: int | None = None                # Divisor da escala (ex: 1000 para 1:1.000). Se None, calcula automaticamente.
    custom_paper_width_mm: float = 420.0
    custom_paper_height_mm: float = 297.0
    # Margens em mm no papel
    margin_left_mm: float = 25.0
    margin_right_mm: float = 10.0
    margin_top_mm: float = 10.0
    margin_bottom_mm: float = 10.0
    # Selo / Carimbo
    include_stamp: bool = True
    stamp_width_mm: float = 175.0           # Largura padrao ABNT NBR 10068 = 175mm
    stamp_height_mm: float = 65.0
    # Malha UTM
    include_utm_grid: bool = True
    grid_spacing_m: float | None = None     # Se None, calculado dinamicamente de acordo com a escala
    grid_cross_size_mm: float = 4.0         # Comprimento dos bracos da cruzeta da malha em mm no papel
    # Elementos adicionais
    include_coordinate_table: bool = True
    include_north_arrow: bool = True
    include_graphic_scale: bool = True
    # Alturas de texto em mm no papel
    text_size_title_mm: float = 3.5
    text_size_regular_mm: float = 2.2
    text_size_small_mm: float = 1.8
    text_size_grid_mm: float = 1.8
    # Cores CAD padronizadas (Index AutoCAD Color)
    color_border: int = 7                   # Branco / Preto
    color_grid: int = 8                     # Cinza escuro
    color_perimeter: int = 1                # Vermelho
    color_vertices: int = 3                 # Verde
    color_dimensions: int = 4               # Ciano
    color_table: int = 7                    # Branco
    color_stamp: int = 7                    # Branco


@dataclass
class NormalizedVertex:
    """Vertice unificado para montagem de prancha."""
    code: str
    x: float
    y: float
    z: float = 0.0
    confrontant: str = ""
    boundary_desc: str = ""


# =============================================================================
# HELPER DE ESCALA E CONVERSÃO MODEL SPACE
# =============================================================================

def choose_optimal_scale(
    bbox_width_m: float,
    bbox_height_m: float,
    available_width_mm: float,
    available_height_mm: float,
    margin_safety: float = 1.30,
) -> int:
    """Calcula a menor escala de engenharia padronizada que comporta a geometria com folga."""
    if available_width_mm <= 0 or available_height_mm <= 0:
        return 1000

    req_scale_x = (bbox_width_m * 1000.0 * margin_safety) / available_width_mm
    req_scale_y = (bbox_height_m * 1000.0 * margin_safety) / available_height_mm
    req_scale = max(req_scale_x, req_scale_y)

    for sc in STANDARD_SCALES:
        if sc >= req_scale:
            return sc

    # Se exceder a lista padrao, arredonda para o proximo multiplo de 10.000
    return int(math.ceil(req_scale / 10000.0) * 10000)


def choose_grid_spacing_for_scale(scale: int) -> float:
    """Determina o espacamento ideal da malha UTM em metros para a escala selecionada."""
    if scale <= 250:
        return 20.0
    elif scale <= 500:
        return 50.0
    elif scale <= 1000:
        return 100.0
    elif scale <= 2500:
        return 200.0
    elif scale <= 5000:
        return 500.0
    elif scale <= 10000:
        return 1000.0
    elif scale <= 25000:
        return 2500.0
    else:
        return 5000.0


# =============================================================================
# CLASSE PRINCIPAL DE GERAÇÃO DA PRANCHA TÉCNICA
# =============================================================================

class TopographicSheetLayout:
    """Gerador e montador de pranchas topograficas automatizadas em CAD DXF."""

    def __init__(
        self,
        vertices: Sequence[MemorialVertex | TopoPoint | tuple[float, float] | tuple[float, float, float] | dict[str, Any]],
        options: DrawingLayoutOptions | None = None,
        stamp_data: StampData | None = None,
    ):
        if len(vertices) < 3:
            raise ValueError("Uma prancha topografica requer no minimo 3 vertices perimetrais.")

        self.opts = options or DrawingLayoutOptions()
        self.stamp = stamp_data or StampData()

        # Normalizacao dos vertices
        self.vertices: list[NormalizedVertex] = self._normalize_vertices(vertices)

        # Calculo de area e perimetro da poligonal
        coords_2d = [(v.x, v.y) for v in self.vertices]
        self.area_m2, self.perimeter_m = polygon_area_and_perimeter(coords_2d)
        if self.stamp.area_m2 <= 0.0:
            self.stamp.area_m2 = self.area_m2
        if self.stamp.perimetro_m <= 0.0:
            self.stamp.perimetro_m = self.perimeter_m

        # Bounding box da poligonal
        xs = [v.x for v in self.vertices]
        ys = [v.y for v in self.vertices]
        self.min_x, self.max_x = min(xs), max(xs)
        self.min_y, self.max_y = min(ys), max(ys)
        self.bbox_width = max(10.0, self.max_x - self.min_x)
        self.bbox_height = max(10.0, self.max_y - self.min_y)
        self.centroid_x = (self.min_x + self.max_x) * 0.5
        self.centroid_y = (self.min_y + self.max_y) * 0.5

        # Dimensoes do papel em mm
        if self.opts.paper_size == PaperSize.CUSTOM:
            pw, ph = self.opts.custom_paper_width_mm, self.opts.custom_paper_height_mm
        else:
            pw, ph = PAPER_DIMENSIONS_MM.get(self.opts.paper_size, (420.0, 297.0))

        if self.opts.orientation == SheetOrientation.PORTRAIT:
            self.paper_w_mm = min(pw, ph)
            self.paper_h_mm = max(pw, ph)
        else:
            self.paper_w_mm = max(pw, ph)
            self.paper_h_mm = min(pw, ph)

        # Margens em mm
        self.m_left_mm = self.opts.margin_left_mm
        self.m_right_mm = self.opts.margin_right_mm
        self.m_top_mm = self.opts.margin_top_mm
        self.m_bottom_mm = self.opts.margin_bottom_mm

        # Area interna util da folha em mm
        self.inner_w_mm = self.paper_w_mm - (self.m_left_mm + self.m_right_mm)
        self.inner_h_mm = self.paper_h_mm - (self.m_top_mm + self.m_bottom_mm)

        # Area reservada no papel para a tabela tecnica lateral / carimbo
        reserved_right_mm = (self.opts.stamp_width_mm + 15.0) if self.opts.include_stamp else 0.0
        draw_zone_w_mm = max(50.0, self.inner_w_mm - reserved_right_mm)
        draw_zone_h_mm = self.inner_h_mm

        # Determinacao da escala
        if self.opts.scale is not None and self.opts.scale > 0:
            self.scale = self.opts.scale
        else:
            self.scale = choose_optimal_scale(
                bbox_width_m=self.bbox_width,
                bbox_height_m=self.bbox_height,
                available_width_mm=draw_zone_w_mm,
                available_height_mm=draw_zone_h_mm,
            )

        self.stamp.escala = f"1:{self.scale:,}".replace(",", ".")

        # Fator de conversao: 1 mm no papel = (scale / 1000.0) metros no modelo
        self.mm_to_m = self.scale / 1000.0

        # Posicionamento da folha no espaco do modelo em torno do centroide do terreno
        # Centra a zona de desenho util na coordenada media da gleba
        draw_zone_cx_m = (self.m_left_mm + draw_zone_w_mm * 0.5) * self.mm_to_m
        draw_zone_cy_m = (self.m_bottom_mm + draw_zone_h_mm * 0.5) * self.mm_to_m

        self.sheet_origin_x = self.centroid_x - draw_zone_cx_m
        self.sheet_origin_y = self.centroid_y - draw_zone_cy_m

    @staticmethod
    def _normalize_vertices(raw_verts: Sequence[Any]) -> list[NormalizedVertex]:
        normalized = []
        for idx, v in enumerate(raw_verts):
            if isinstance(v, NormalizedVertex):
                normalized.append(v)
            elif isinstance(v, MemorialVertex):
                normalized.append(
                    NormalizedVertex(
                        code=v.code,
                        x=v.easting,
                        y=v.northing,
                        z=v.altitude,
                        confrontant=v.confrontant,
                        boundary_desc=v.boundary_desc or v.boundary_type,
                    )
                )
            elif isinstance(v, TopoPoint):
                normalized.append(
                    NormalizedVertex(
                        code=v.name,
                        x=v.easting,
                        y=v.northing,
                        z=v.elevation,
                        confrontant=str(v.attributes.get("confrontant", "")),
                        boundary_desc=v.description,
                    )
                )
            elif isinstance(v, dict):
                normalized.append(
                    NormalizedVertex(
                        code=str(v.get("code") or v.get("name") or f"P{idx + 1}"),
                        x=float(v.get("easting", v.get("x", 0.0))),
                        y=float(v.get("northing", v.get("y", 0.0))),
                        z=float(v.get("altitude", v.get("z", 0.0))),
                        confrontant=str(v.get("confrontant", "")),
                        boundary_desc=str(v.get("boundary", "")),
                    )
                )
            elif isinstance(v, (tuple, list)):
                x = float(v[0])
                y = float(v[1])
                z = float(v[2]) if len(v) > 2 else 0.0
                normalized.append(NormalizedVertex(code=f"P{idx + 1}", x=x, y=y, z=z))
            else:
                raise TypeError(f"Tipo de vertice nao suportado: {type(v)}")
        return normalized

    def paper_to_model(self, x_mm: float, y_mm: float) -> tuple[float, float]:
        """Converte coordenadas em milimetros da folha de papel para coordenadas do Model Space."""
        return (
            self.sheet_origin_x + x_mm * self.mm_to_m,
            self.sheet_origin_y + y_mm * self.mm_to_m,
        )

    # -------------------------------------------------------------------------
    # MONTAGEM COMPLETA DA PRANCHA EM DXF
    # -------------------------------------------------------------------------
    def export_dxf(self, filepath: str | Path) -> None:
        """Gera e salva o arquivo CAD DXF contendo todos os elementos da prancha tecnica."""
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)

        doc = ezdxf.new(self.opts.dxf_version)
        msp = doc.modelspace()

        # Camadas tecnicas padronizadas - adicionadas somente se o elemento estiver ativo
        layers_spec: dict[str, int] = {
            "PRANCHA_MOLDURA": self.opts.color_border,
            "PRANCHA_PERIMETRO": self.opts.color_perimeter,
            "PRANCHA_VERTICES": self.opts.color_vertices,
            "PRANCHA_COTAS_TEXTOS": self.opts.color_dimensions,
        }

        if self.opts.include_utm_grid:
            layers_spec["PRANCHA_MALHA_UTM"] = self.opts.color_grid
        if self.opts.include_coordinate_table:
            layers_spec["PRANCHA_QUADRO_COORDENADAS"] = self.opts.color_table
        if self.opts.include_north_arrow or self.opts.include_graphic_scale:
            layers_spec["PRANCHA_NORTE_ESCALA"] = self.opts.color_border
        if self.opts.include_stamp:
            layers_spec["PRANCHA_SELO"] = self.opts.color_stamp

        for lay_name, color in layers_spec.items():
            if lay_name not in doc.layers:
                doc.layers.add(name=lay_name, color=color)

        # 1. Bordas externa e interna da folha (Moldura ABNT)
        self._draw_sheet_borders(msp)

        # 2. Desenho perimetral da gleba e vertices
        self._draw_property_perimeter(msp)

        # 3. Malha de coordenadas UTM com cruzetas e anotacoes nas bordas
        if self.opts.include_utm_grid:
            self._draw_utm_grid(msp)

        # 4. Quadro analitico de coordenadas e confrontacoes
        if self.opts.include_coordinate_table:
            self._draw_coordinate_table(msp)

        # 5. Seta indicativa de Norte e Escala Grafica
        if self.opts.include_north_arrow:
            self._draw_north_arrow(msp)

        if self.opts.include_graphic_scale:
            self._draw_graphic_scale(msp)

        # 6. Carimbo / Selo Tecnico ABNT no canto inferior direito
        if self.opts.include_stamp:
            self._draw_stamp(msp)

        doc.saveas(str(path))

    # -------------------------------------------------------------------------
    # 1. BORDAS E MOLDURA (ABNT NBR 10068)
    # -------------------------------------------------------------------------
    def _draw_sheet_borders(self, msp: Any) -> None:
        # Borda externa do papel
        p0 = self.paper_to_model(0.0, 0.0)
        p1 = self.paper_to_model(self.paper_w_mm, 0.0)
        p2 = self.paper_to_model(self.paper_w_mm, self.paper_h_mm)
        p3 = self.paper_to_model(0.0, self.paper_h_mm)

        msp.add_lwpolyline(
            [p0, p1, p2, p3],
            close=True,
            dxfattribs={"layer": "PRANCHA_MOLDURA"},
        )

        # Moldura interna com margem de 25mm na esquerda e 10mm nas demais
        ip0 = self.paper_to_model(self.m_left_mm, self.m_bottom_mm)
        ip1 = self.paper_to_model(self.paper_w_mm - self.m_right_mm, self.m_bottom_mm)
        ip2 = self.paper_to_model(self.paper_w_mm - self.m_right_mm, self.paper_h_mm - self.m_top_mm)
        ip3 = self.paper_to_model(self.m_left_mm, self.paper_h_mm - self.m_top_mm)

        msp.add_lwpolyline(
            [ip0, ip1, ip2, ip3],
            close=True,
            dxfattribs={"layer": "PRANCHA_MOLDURA"},
        )

    # -------------------------------------------------------------------------
    # 2. PERÍMETRO DA GLEBA, VÉRTICES E COTAS
    # -------------------------------------------------------------------------
    def _draw_property_perimeter(self, msp: Any) -> None:
        pts_2d = [(v.x, v.y) for v in self.vertices]
        msp.add_lwpolyline(pts_2d, close=True, dxfattribs={"layer": "PRANCHA_PERIMETRO"})

        txt_h_vert = self.opts.text_size_regular_mm * self.mm_to_m
        txt_h_dim = self.opts.text_size_small_mm * self.mm_to_m

        n_v = len(self.vertices)
        for idx in range(n_v):
            v_curr = self.vertices[idx]
            v_next = self.vertices[(idx + 1) % n_v]

            # Ponto do vertice e rotulo
            msp.add_point((v_curr.x, v_curr.y, v_curr.z), dxfattribs={"layer": "PRANCHA_VERTICES"})

            # Circulo pequeno no vertice
            msp.add_circle(
                (v_curr.x, v_curr.y),
                radius=1.0 * self.mm_to_m,
                dxfattribs={"layer": "PRANCHA_VERTICES"},
            )

            # Texto do codigo do vertice
            t_vert = msp.add_text(
                v_curr.code,
                dxfattribs={"layer": "PRANCHA_VERTICES", "height": txt_h_vert},
            )
            t_vert.set_placement(
                (v_curr.x + 1.5 * self.mm_to_m, v_curr.y + 1.5 * self.mm_to_m),
                align=TextEntityAlignment.BOTTOM_LEFT,
            )

            # Azimute e Distancia no segmento
            dist = calculate_horizontal_distance(v_curr.x, v_curr.y, v_next.x, v_next.y)
            if dist < 1e-4:
                continue

            az = calculate_azimuth(v_curr.x, v_curr.y, v_next.x, v_next.y)
            mid_x = (v_curr.x + v_next.x) * 0.5
            mid_y = (v_curr.y + v_next.y) * 0.5

            # Vetor normal
            dx = v_next.x - v_curr.x
            dy = v_next.y - v_curr.y
            ux, uy = dx / dist, dy / dist
            nx, ny = -uy, ux

            ang_deg = math.degrees(math.atan2(dy, dx)) % 360.0
            if 90.0 < ang_deg <= 270.0:
                ang_deg = (ang_deg + 180.0) % 360.0

            label = f"Az={format_dms(az, 0)}  D={dist:.2f}m"
            pos_x = mid_x + nx * (1.5 * self.mm_to_m)
            pos_y = mid_y + ny * (1.5 * self.mm_to_m)

            t_dim = msp.add_text(
                label,
                dxfattribs={
                    "layer": "PRANCHA_COTAS_TEXTOS",
                    "height": txt_h_dim,
                    "rotation": ang_deg,
                },
            )
            t_dim.set_placement((pos_x, pos_y), align=TextEntityAlignment.MIDDLE_CENTER)

    # -------------------------------------------------------------------------
    # 3. MALHA UTM COM CRUZETAS E ANOTAÇÕES
    # -------------------------------------------------------------------------
    def _draw_utm_grid(self, msp: Any) -> None:
        grid_sp = self.opts.grid_spacing_m or choose_grid_spacing_for_scale(self.scale)
        cross_half = (self.opts.grid_cross_size_mm * 0.5) * self.mm_to_m
        txt_h = self.opts.text_size_grid_mm * self.mm_to_m

        # Limites da area util da moldura interna
        min_draw_x, min_draw_y = self.paper_to_model(self.m_left_mm, self.m_bottom_mm)
        max_draw_x, max_draw_y = self.paper_to_model(
            self.paper_w_mm - self.m_right_mm,
            self.paper_h_mm - self.m_top_mm,
        )

        start_x = math.floor(min_draw_x / grid_sp) * grid_sp
        end_x = math.ceil(max_draw_x / grid_sp) * grid_sp
        start_y = math.floor(min_draw_y / grid_sp) * grid_sp
        end_y = math.ceil(max_draw_y / grid_sp) * grid_sp

        # Cruzetas nos cruzamentos internos da malha
        curr_x = start_x
        while curr_x <= end_x + 1e-4:
            curr_y = start_y
            while curr_y <= end_y + 1e-4:
                if (min_draw_x + 10.0 * self.mm_to_m < curr_x < max_draw_x - 10.0 * self.mm_to_m) and (
                    min_draw_y + 10.0 * self.mm_to_m < curr_y < max_draw_y - 10.0 * self.mm_to_m
                ):
                    # Desenha cruzeta '+'
                    msp.add_line(
                        (curr_x - cross_half, curr_y),
                        (curr_x + cross_half, curr_y),
                        dxfattribs={"layer": "PRANCHA_MALHA_UTM"},
                    )
                    msp.add_line(
                        (curr_x, curr_y - cross_half),
                        (curr_x, curr_y + cross_half),
                        dxfattribs={"layer": "PRANCHA_MALHA_UTM"},
                    )
                curr_y += grid_sp
            curr_x += grid_sp

        # Anotacoes das coordenadas UTM nas bordas da moldura interna
        # Bordas Superior e Inferior (Este - X)
        curr_x = start_x
        while curr_x <= end_x + 1e-4:
            if min_draw_x + 5.0 * self.mm_to_m <= curr_x <= max_draw_x - 5.0 * self.mm_to_m:
                lbl_e = f"{curr_x:,.0f} m E".replace(",", ".")
                # Borda inferior
                t_inf = msp.add_text(
                    lbl_e,
                    dxfattribs={"layer": "PRANCHA_MALHA_UTM", "height": txt_h, "rotation": 90.0},
                )
                t_inf.set_placement((curr_x, min_draw_y + 1.5 * self.mm_to_m), align=TextEntityAlignment.BOTTOM_LEFT)

                # Marca de borda (tick)
                msp.add_line((curr_x, min_draw_y), (curr_x, min_draw_y + 2.0 * self.mm_to_m), dxfattribs={"layer": "PRANCHA_MALHA_UTM"})
                msp.add_line((curr_x, max_draw_y), (curr_x, max_draw_y - 2.0 * self.mm_to_m), dxfattribs={"layer": "PRANCHA_MALHA_UTM"})
            curr_x += grid_sp

        # Bordas Esquerda e Direita (Norte - Y)
        curr_y = start_y
        while curr_y <= end_y + 1e-4:
            if min_draw_y + 5.0 * self.mm_to_m <= curr_y <= max_draw_y - 5.0 * self.mm_to_m:
                lbl_n = f"{curr_y:,.0f} m N".replace(",", ".")
                # Borda esquerda
                t_esq = msp.add_text(
                    lbl_n,
                    dxfattribs={"layer": "PRANCHA_MALHA_UTM", "height": txt_h, "rotation": 0.0},
                )
                t_esq.set_placement((min_draw_x + 1.5 * self.mm_to_m, curr_y), align=TextEntityAlignment.BOTTOM_LEFT)

                # Marca de borda (tick)
                msp.add_line((min_draw_x, curr_y), (min_draw_x + 2.0 * self.mm_to_m, curr_y), dxfattribs={"layer": "PRANCHA_MALHA_UTM"})
                msp.add_line((max_draw_x, curr_y), (max_draw_x - 2.0 * self.mm_to_m, curr_y), dxfattribs={"layer": "PRANCHA_MALHA_UTM"})
            curr_y += grid_sp

    # -------------------------------------------------------------------------
    # 4. QUADRO ANALÍTICO DE COORDENADAS E CONFRONTAÇÕES
    # -------------------------------------------------------------------------
    def _draw_coordinate_table(self, msp: Any) -> None:
        """Desenha a tabela tecnica de vertices na margem superior direita da prancha."""
        col_widths_mm = [22.0, 30.0, 28.0, 18.0, 24.0, 22.0, 36.0]
        total_tbl_w_mm = sum(col_widths_mm)
        row_h_mm = 5.0
        header_h_mm = 6.0
        title_h_mm = 7.0

        txt_title_h = self.opts.text_size_title_mm * self.mm_to_m
        txt_body_h = self.opts.text_size_small_mm * self.mm_to_m

        # Posicionamento no canto superior direito interno
        tbl_right_mm = self.paper_w_mm - self.m_right_mm
        tbl_top_mm = self.paper_h_mm - self.m_top_mm
        tbl_left_mm = tbl_right_mm - total_tbl_w_mm

        n_verts = len(self.vertices)
        total_rows = n_verts + 1  # Cabecalho + vertices
        total_tbl_h_mm = title_h_mm + header_h_mm + (n_verts * row_h_mm)

        p_tl = self.paper_to_model(tbl_left_mm, tbl_top_mm)
        p_tr = self.paper_to_model(tbl_right_mm, tbl_top_mm)
        p_br = self.paper_to_model(tbl_right_mm, tbl_top_mm - total_tbl_h_mm)
        p_bl = self.paper_to_model(tbl_left_mm, tbl_top_mm - total_tbl_h_mm)

        # Moldura externa da tabela
        msp.add_lwpolyline([p_tl, p_tr, p_br, p_bl], close=True, dxfattribs={"layer": "PRANCHA_QUADRO_COORDENADAS"})

        # Linha do Titulo
        y_title_div_mm = tbl_top_mm - title_h_mm
        p_t1 = self.paper_to_model(tbl_left_mm, y_title_div_mm)
        p_t2 = self.paper_to_model(tbl_right_mm, y_title_div_mm)
        msp.add_line(p_t1, p_t2, dxfattribs={"layer": "PRANCHA_QUADRO_COORDENADAS"})

        mid_title_x = (p_tl[0] + p_tr[0]) * 0.5
        mid_title_y = (p_tl[1] + p_t1[1]) * 0.5
        t_tit = msp.add_text("QUADRO ANALÍTICO DE COORDENADAS", dxfattribs={"layer": "PRANCHA_QUADRO_COORDENADAS", "height": txt_title_h})
        t_tit.set_placement((mid_title_x, mid_title_y), align=TextEntityAlignment.MIDDLE_CENTER)

        # Cabecalho das colunas
        headers = ["VÉRTICE", "NORTE (m)", "ESTE (m)", "COTA (m)", "AZIMUTE", "DIST. (m)", "CONFRONTANTE"]
        y_header_div_mm = y_title_div_mm - header_h_mm
        p_h1 = self.paper_to_model(tbl_left_mm, y_header_div_mm)
        p_h2 = self.paper_to_model(tbl_right_mm, y_header_div_mm)
        msp.add_line(p_h1, p_h2, dxfattribs={"layer": "PRANCHA_QUADRO_COORDENADAS"})

        # Linhas verticais e textos do cabecalho
        accum_x_mm = tbl_left_mm
        for c_idx, w_mm in enumerate(col_widths_mm):
            cx_mid_m = (accum_x_mm + w_mm * 0.5) * self.mm_to_m + self.sheet_origin_x
            cy_mid_m = (y_title_div_mm - header_h_mm * 0.5) * self.mm_to_m + self.sheet_origin_y
            th = msp.add_text(headers[c_idx], dxfattribs={"layer": "PRANCHA_QUADRO_COORDENADAS", "height": txt_body_h})
            th.set_placement((cx_mid_m, cy_mid_m), align=TextEntityAlignment.MIDDLE_CENTER)

            if c_idx > 0:
                p_v1 = self.paper_to_model(accum_x_mm, y_title_div_mm)
                p_v2 = self.paper_to_model(accum_x_mm, tbl_top_mm - total_tbl_h_mm)
                msp.add_line(p_v1, p_v2, dxfattribs={"layer": "PRANCHA_QUADRO_COORDENADAS"})

            accum_x_mm += w_mm

        # Preenchimento das linhas da tabela
        curr_y_mm = y_header_div_mm
        for i in range(n_verts):
            v_curr = self.vertices[i]
            v_next = self.vertices[(i + 1) % n_verts]

            az = calculate_azimuth(v_curr.x, v_curr.y, v_next.x, v_next.y)
            dist = calculate_horizontal_distance(v_curr.x, v_curr.y, v_next.x, v_next.y)

            row_data = [
                v_curr.code,
                f"{v_curr.y:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
                f"{v_curr.x:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."),
                f"{v_curr.z:.2f}".replace(".", ","),
                format_dms(az, 0),
                f"{dist:.2f}".replace(".", ","),
                v_curr.confrontant or "-",
            ]

            y_mid_row_m = (curr_y_mm - row_h_mm * 0.5) * self.mm_to_m + self.sheet_origin_y

            accum_x_mm = tbl_left_mm
            for c_idx, val in enumerate(row_data):
                w_mm = col_widths_mm[c_idx]
                x_mid_col_m = (accum_x_mm + w_mm * 0.5) * self.mm_to_m + self.sheet_origin_x
                t_cell = msp.add_text(str(val), dxfattribs={"layer": "PRANCHA_QUADRO_COORDENADAS", "height": txt_body_h})
                t_cell.set_placement((x_mid_col_m, y_mid_row_m), align=TextEntityAlignment.MIDDLE_CENTER)
                accum_x_mm += w_mm

            curr_y_mm -= row_h_mm
            # Linha horizontal divisoria
            p_rh1 = self.paper_to_model(tbl_left_mm, curr_y_mm)
            p_rh2 = self.paper_to_model(tbl_right_mm, curr_y_mm)
            msp.add_line(p_rh1, p_rh2, dxfattribs={"layer": "PRANCHA_QUADRO_COORDENADAS"})

    # -------------------------------------------------------------------------
    # 5. SETA DE NORTE E ESCALA GRÁFICA
    # -------------------------------------------------------------------------
    def _draw_north_arrow(self, msp: Any) -> None:
        """Desenha rosa-dos-ventos / seta de norte tecnico no canto superior esquerdo."""
        cx_mm = self.m_left_mm + 25.0
        cy_mm = self.paper_h_mm - self.m_top_mm - 30.0
        radius_mm = 14.0

        cx, cy = self.paper_to_model(cx_mm, cy_mm)
        r = radius_mm * self.mm_to_m

        # Circulo externo
        msp.add_circle((cx, cy), radius=r, dxfattribs={"layer": "PRANCHA_NORTE_ESCALA"})

        # Seta do Norte apontando para cima (+Y)
        p_top = (cx, cy + r * 1.3)
        p_left = (cx - r * 0.4, cy - r * 0.5)
        p_right = (cx + r * 0.4, cy - r * 0.5)
        p_center = (cx, cy)

        # Metade esquerda preenchida / hachurada simbolicamente
        msp.add_lwpolyline([p_top, p_left, p_center], close=True, dxfattribs={"layer": "PRANCHA_NORTE_ESCALA"})
        msp.add_lwpolyline([p_top, p_right, p_center], close=True, dxfattribs={"layer": "PRANCHA_NORTE_ESCALA"})

        # Letra 'N' acima da seta
        t_n = msp.add_text("N", dxfattribs={"layer": "PRANCHA_NORTE_ESCALA", "height": 4.5 * self.mm_to_m})
        t_n.set_placement((cx, cy + r * 1.5), align=TextEntityAlignment.BOTTOM_CENTER)

        # Rotulo de Norte Geografico
        t_sub = msp.add_text("Norte Quadrícula", dxfattribs={"layer": "PRANCHA_NORTE_ESCALA", "height": 1.8 * self.mm_to_m})
        t_sub.set_placement((cx, cy - r * 1.4), align=TextEntityAlignment.TOP_CENTER)

    def _draw_graphic_scale(self, msp: Any) -> None:
        """Desenha escala grafica com blocos alternados e escala numerica."""
        # Posicionada no canto inferior esquerdo interno
        bx_mm = self.m_left_mm + 15.0
        by_mm = self.m_bottom_mm + 15.0

        bar_len_mm = 50.0  # Comprimento da barra no papel (50mm = 5cm)
        bar_h_mm = 3.0
        real_meters = bar_len_mm * self.mm_to_m

        p_bl = self.paper_to_model(bx_mm, by_mm)
        p_br = self.paper_to_model(bx_mm + bar_len_mm, by_mm)
        p_tr = self.paper_to_model(bx_mm + bar_len_mm, by_mm + bar_h_mm)
        p_tl = self.paper_to_model(bx_mm, by_mm + bar_h_mm)

        msp.add_lwpolyline([p_bl, p_br, p_tr, p_tl], close=True, dxfattribs={"layer": "PRANCHA_NORTE_ESCALA"})

        # 4 divisoes na barra
        num_divs = 4
        div_w_mm = bar_len_mm / num_divs
        div_meters = real_meters / num_divs

        for d in range(num_divs + 1):
            tick_x_mm = bx_mm + d * div_w_mm
            pt_b = self.paper_to_model(tick_x_mm, by_mm)
            pt_t = self.paper_to_model(tick_x_mm, by_mm + bar_h_mm)
            msp.add_line(pt_b, pt_t, dxfattribs={"layer": "PRANCHA_NORTE_ESCALA"})

            # Anotacao numerica acima da barra
            val_m = d * div_meters
            lbl = f"{val_m:,.0f}m" if val_m.is_integer() else f"{val_m:,.1f}m"
            t = msp.add_text(lbl, dxfattribs={"layer": "PRANCHA_NORTE_ESCALA", "height": 2.0 * self.mm_to_m})
            t.set_placement((pt_t[0], pt_t[1] + 1.0 * self.mm_to_m), align=TextEntityAlignment.BOTTOM_CENTER)

        # Escala numerica logo abaixo da barra (ex: ESCALA 1:1.000)
        p_mid_x = (p_bl[0] + p_br[0]) * 0.5
        t_num = msp.add_text(
            f"ESCALA GRÁFICA  |  ESCALA NUMÉRICA {self.stamp.escala}",
            dxfattribs={"layer": "PRANCHA_NORTE_ESCALA", "height": 2.2 * self.mm_to_m},
        )
        t_num.set_placement((p_mid_x, p_bl[1] - 3.0 * self.mm_to_m), align=TextEntityAlignment.TOP_CENTER)

    # -------------------------------------------------------------------------
    # 6. CARIMBO / SELO TÉCNICO PADRÃO ABNT (NBR 10068)
    # -------------------------------------------------------------------------
    def _draw_stamp(self, msp: Any) -> None:
        """Monta o selo tecnico no canto inferior direito interno da folha."""
        sw_mm = self.opts.stamp_width_mm
        sh_mm = self.opts.stamp_height_mm

        x_right_mm = self.paper_w_mm - self.m_right_mm
        y_bot_mm = self.m_bottom_mm
        x_left_mm = x_right_mm - sw_mm
        y_top_mm = y_bot_mm + sh_mm

        p_bl = self.paper_to_model(x_left_mm, y_bot_mm)
        p_br = self.paper_to_model(x_right_mm, y_bot_mm)
        p_tr = self.paper_to_model(x_right_mm, y_top_mm)
        p_tl = self.paper_to_model(x_left_mm, y_top_mm)

        # Moldura externa do selo
        msp.add_lwpolyline([p_bl, p_br, p_tr, p_tl], close=True, dxfattribs={"layer": "PRANCHA_SELO"})

        # Divisoes horizontais do carimbo
        h_lines_mm = [
            y_top_mm - 12.0,  # Titulo da prancha
            y_top_mm - 26.0,  # Dados do imovel
            y_top_mm - 40.0,  # Dados tecnicos (Area, Perimetro, Sistema)
            y_top_mm - 53.0,  # Responsavel tecnico e ART
        ]
        for y_mm in h_lines_mm:
            p1 = self.paper_to_model(x_left_mm, y_mm)
            p2 = self.paper_to_model(x_right_mm, y_mm)
            msp.add_line(p1, p2, dxfattribs={"layer": "PRANCHA_SELO"})

        # Divisao vertical na area de assinaturas / datas
        div_x_mm = x_left_mm + 115.0
        p_v1 = self.paper_to_model(div_x_mm, y_bot_mm)
        p_v2 = self.paper_to_model(div_x_mm, h_lines_mm[1])
        msp.add_line(p_v1, p_v2, dxfattribs={"layer": "PRANCHA_SELO"})

        txt_t_h = self.opts.text_size_title_mm * self.mm_to_m
        txt_r_h = self.opts.text_size_regular_mm * self.mm_to_m
        txt_s_h = self.opts.text_size_small_mm * self.mm_to_m

        # 1. BLOCO TITULO
        p_mid_top_x = (p_tl[0] + p_tr[0]) * 0.5
        y_tit_m = (y_top_mm - 6.0) * self.mm_to_m + self.sheet_origin_y
        t_tit = msp.add_text(self.stamp.titulo_prancha, dxfattribs={"layer": "PRANCHA_SELO", "height": txt_t_h})
        t_tit.set_placement((p_mid_top_x, y_tit_m), align=TextEntityAlignment.MIDDLE_CENTER)

        # 2. BLOCO IMÓVEL E PROPRIETÁRIO
        x_pad_m = (x_left_mm + 3.0) * self.mm_to_m + self.sheet_origin_x
        y_imovel_m = (h_lines_mm[0] - 4.5) * self.mm_to_m + self.sheet_origin_y
        msp.add_text(
            f"IMÓVEL: {self.stamp.imovel_nome.upper()}   |   MUNICÍPIO/UF: {self.stamp.municipio.upper()} - {self.stamp.uf.upper()}",
            dxfattribs={"layer": "PRANCHA_SELO", "height": txt_r_h},
        ).set_placement((x_pad_m, y_imovel_m), align=TextEntityAlignment.BOTTOM_LEFT)

        y_prop_m = (h_lines_mm[0] - 9.5) * self.mm_to_m + self.sheet_origin_y
        prop_str = f"PROPRIETÁRIO: {self.stamp.proprietario.upper()}"
        if self.stamp.cpf_cnpj:
            prop_str += f" (CPF/CNPJ: {self.stamp.cpf_cnpj})"
        msp.add_text(prop_str, dxfattribs={"layer": "PRANCHA_SELO", "height": txt_s_h}).set_placement(
            (x_pad_m, y_prop_m), align=TextEntityAlignment.BOTTOM_LEFT
        )

        # 3. BLOCO ÁREA, PERÍMETRO E GEODÉSIA
        y_area_m = (h_lines_mm[1] - 4.5) * self.mm_to_m + self.sheet_origin_y
        area_txt = f"ÁREA: {format_area_br(self.stamp.area_m2)}   |   PERÍMETRO: {format_linear_br(self.stamp.perimetro_m)}"
        msp.add_text(area_txt, dxfattribs={"layer": "PRANCHA_SELO", "height": txt_r_h}).set_placement(
            (x_pad_m, y_area_m), align=TextEntityAlignment.BOTTOM_LEFT
        )

        y_geo_m = (h_lines_mm[1] - 9.5) * self.mm_to_m + self.sheet_origin_y
        geo_txt = f"DATUM: {self.stamp.datum}  |  PROJEÇÃO UTM FUSO {self.stamp.zona_utm}S (MC {self.stamp.meridiano_central}° WGr)"
        msp.add_text(geo_txt, dxfattribs={"layer": "PRANCHA_SELO", "height": txt_s_h}).set_placement(
            (x_pad_m, y_geo_m), align=TextEntityAlignment.BOTTOM_LEFT
        )

        # 4. BLOCO RESPONSÁVEL TÉCNICO
        y_resp_m = (h_lines_mm[2] - 4.5) * self.mm_to_m + self.sheet_origin_y
        msp.add_text(
            f"RESP. TÉCNICO: {self.stamp.responsavel_tecnico.upper()}",
            dxfattribs={"layer": "PRANCHA_SELO", "height": txt_r_h},
        ).set_placement((x_pad_m, y_resp_m), align=TextEntityAlignment.BOTTOM_LEFT)

        y_crea_m = (h_lines_mm[2] - 9.5) * self.mm_to_m + self.sheet_origin_y
        msp.add_text(
            f"{self.stamp.qualificacao_tecnica} - {self.stamp.registro_crea_cft}  |  ART/TRT: {self.stamp.art_trt}",
            dxfattribs={"layer": "PRANCHA_SELO", "height": txt_s_h},
        ).set_placement((x_pad_m, y_crea_m), align=TextEntityAlignment.BOTTOM_LEFT)

        # 5. BLOCO ESCALA, DATA E FOLHA (Coluna a direita)
        x_col2_m = (div_x_mm + 3.0) * self.mm_to_m + self.sheet_origin_x
        msp.add_text(f"ESCALA: {self.stamp.escala}", dxfattribs={"layer": "PRANCHA_SELO", "height": txt_r_h}).set_placement(
            (x_col2_m, y_area_m), align=TextEntityAlignment.BOTTOM_LEFT
        )
        msp.add_text(f"DATA: {self.stamp.data_levantamento}", dxfattribs={"layer": "PRANCHA_SELO", "height": txt_s_h}).set_placement(
            (x_col2_m, y_geo_m), align=TextEntityAlignment.BOTTOM_LEFT
        )
        msp.add_text(f"PRANCHA: {self.stamp.folha}", dxfattribs={"layer": "PRANCHA_SELO", "height": txt_s_h}).set_placement(
            (x_col2_m, y_crea_m), align=TextEntityAlignment.BOTTOM_LEFT
        )

        # 6. LINHAS DE ASSINATURA (Rodape do selo)
        y_sign_m = (y_bot_mm + 3.0) * self.mm_to_m + self.sheet_origin_y
        mid_sign1_m = (x_left_mm + 55.0) * self.mm_to_m + self.sheet_origin_x
        mid_sign2_m = (div_x_mm + 30.0) * self.mm_to_m + self.sheet_origin_x

        msp.add_text("_____________________________", dxfattribs={"layer": "PRANCHA_SELO", "height": txt_s_h}).set_placement(
            (mid_sign1_m, y_sign_m + 3.0 * self.mm_to_m), align=TextEntityAlignment.MIDDLE_CENTER
        )
        msp.add_text("Assinatura Resp. Técnico", dxfattribs={"layer": "PRANCHA_SELO", "height": txt_s_h * 0.9}).set_placement(
            (mid_sign1_m, y_sign_m), align=TextEntityAlignment.MIDDLE_CENTER
        )

        msp.add_text("_____________________________", dxfattribs={"layer": "PRANCHA_SELO", "height": txt_s_h}).set_placement(
            (mid_sign2_m, y_sign_m + 3.0 * self.mm_to_m), align=TextEntityAlignment.MIDDLE_CENTER
        )
        msp.add_text("Assinatura Proprietário", dxfattribs={"layer": "PRANCHA_SELO", "height": txt_s_h * 0.9}).set_placement(
            (mid_sign2_m, y_sign_m), align=TextEntityAlignment.MIDDLE_CENTER
        )


# =============================================================================
# FUNÇÃO CONVENIENTE DE ALTO NÍVEL
# =============================================================================

def generate_cad_sheet(
    vertices: Sequence[MemorialVertex | TopoPoint | tuple[float, float] | tuple[float, float, float] | dict[str, Any]],
    filepath: str | Path,
    options: DrawingLayoutOptions | None = None,
    stamp_data: StampData | None = None,
) -> TopographicSheetLayout:
    """Gera uma prancha topografica completa e salva em arquivo DXF.

    Retorna a instancia de TopographicSheetLayout calculada.
    """
    layout = TopographicSheetLayout(
        vertices=vertices,
        options=options,
        stamp_data=stamp_data,
    )
    layout.export_dxf(filepath)
    return layout
