"""Modulo de Calculo de Volumes (Corte e Aterro), Perfis Topograficos e Secoes Transversais.

Atende as especificacoes normativas e praticas da topografia brasileira (NBR 13133/14166).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import ezdxf
from ezdxf.enums import TextEntityAlignment
import numpy as np
from scipy.spatial import Delaunay
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import triangulate

from core.dtm import DigitalTerrainModel


@dataclass
class VolumeResult:
    """Resultado de calculo de volume de corte e aterro."""

    cut_volume_m3: float
    fill_volume_m3: float
    net_volume_m3: float       # Cut - Fill
    cut_area_m2: float
    fill_area_m2: float
    total_area_m2: float
    num_prisms: int = 0
    calculation_method: str = "Triangular Prisms"


@dataclass
class ProfilePoint:
    """Ponto de perfil longitudinal ao longo de um eixo."""

    station: float             # Distancia acumulada (estacamento) em metros
    x: float
    y: float
    z_primitive: float | None = None
    z_project: float | None = None

    @property
    def delta_z(self) -> float | None:
        """Diferenca de cota (Z_primitive - Z_project). Positive = Cut, Negative = Fill."""
        if self.z_primitive is not None and self.z_project is not None:
            return self.z_primitive - self.z_project
        return None


@dataclass
class LongitudinalProfile:
    """Perfil longitudinal completo ao longo de um alinhamento."""

    alignment_name: str
    points: list[ProfilePoint]
    total_length: float
    min_z: float
    max_z: float


@dataclass
class CrossSectionPoint:
    """Ponto pertencente a uma secao transversal."""

    offset: float              # Distancia em relacao ao eixo (negativo = esquerda, positivo = direita)
    x: float
    y: float
    z_primitive: float | None = None
    z_project: float | None = None


@dataclass
class CrossSection:
    """Secao transversal em uma estaca especifica do eixo."""

    station: float             # Estaca / distancia acumulada do eixo em metros
    center_x: float
    center_y: float
    points: list[CrossSectionPoint]
    cut_area_m2: float = 0.0
    fill_area_m2: float = 0.0

    @property
    def net_area_m2(self) -> float:
        return self.cut_area_m2 - self.fill_area_m2


# =============================================================================
# 1. FUNÇÕES AUXILIARES DE DECOMPOSIÇÃO ANALÍTICA DE PRISMAS TRIANGULARES
# =============================================================================

def _triangle_area_2d(p1: tuple[float, float], p2: tuple[float, float], p3: tuple[float, float]) -> float:
    """Calcula a area 2D de um triangulo no plano XY."""
    return 0.5 * abs(
        p1[0] * (p2[1] - p3[1]) +
        p2[0] * (p3[1] - p1[1]) +
        p3[0] * (p1[1] - p2[1])
    )


def _prism_volume_single_triangle(
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    dz1: float,
    dz2: float,
    dz3: float,
) -> tuple[float, float, float, float]:
    """Calcula analiticamente o volume e area de corte e aterro em um unico triangulo 2D.

    dz = Z_primitivo - Z_projeto.
    dz > 0 => Corte; dz < 0 => Aterro.

    Retorna: (cut_volume, fill_volume, cut_area, fill_area)
    """
    total_area = _triangle_area_2d(p1, p2, p3)
    if total_area < 1e-12:
        return 0.0, 0.0, 0.0, 0.0

    # Ordena os 3 vertices por dz ascendente
    verts = [(p1, dz1), (p2, dz2), (p3, dz3)]
    verts.sort(key=lambda item: item[1])

    (pt1, z1), (pt2, z2), (pt3, z3) = verts

    # Caso 1: Todos os dz sao nulos ou positivos (Corte puro)
    if z1 >= -1e-9:
        v_cut = total_area * (z1 + z2 + z3) / 3.0
        return max(0.0, v_cut), 0.0, total_area, 0.0

    # Caso 2: Todos os dz sao nulos ou negativos (Aterro puro)
    if z3 <= 1e-9:
        v_fill = total_area * abs(z1 + z2 + z3) / 3.0
        return 0.0, max(0.0, v_fill), 0.0, total_area

    # Caso 3: Sinais mistos (a linha de cota zero cruza o triangulo)
    # Subcaso 3a: 2 vertices em aterro (z1 <= z2 <= 0) e 1 em corte (z3 > 0)
    if z2 <= 0.0:
        # P13 no segmento pt1-pt3 onde dz=0
        t13 = -z1 / (z3 - z1)
        p13 = (pt1[0] + t13 * (pt3[0] - pt1[0]), pt1[1] + t13 * (pt3[1] - pt1[1]))

        # P23 no segmento pt2-pt3 onde dz=0
        t23 = -z2 / (z3 - z2)
        p23 = (pt2[0] + t23 * (pt3[0] - pt2[0]), pt2[1] + t23 * (pt3[1] - pt2[1]))

        # Regiao de Corte: triangulo (p13, p23, pt3) com dz = (0, 0, z3)
        cut_area = _triangle_area_2d(p13, p23, pt3)
        cut_vol = cut_area * (z3 / 3.0)

        # Regiao de Aterro: quad (pt1, pt2, p23, p13)
        fill_area = max(0.0, total_area - cut_area)

        # Decompoe o quad em 2 sub-triangulos para volume de aterro exato
        # Sub-triangulo 1: (pt1, pt2, p23) com dz = (z1, z2, 0)
        a_f1 = _triangle_area_2d(pt1, pt2, p23)
        v_f1 = a_f1 * abs(z1 + z2) / 3.0

        # Sub-triangulo 2: (pt1, p23, p13) com dz = (z1, 0, 0)
        a_f2 = _triangle_area_2d(pt1, p23, p13)
        v_f2 = a_f2 * abs(z1) / 3.0

        fill_vol = v_f1 + v_f2

        return max(0.0, cut_vol), max(0.0, fill_vol), max(0.0, cut_area), max(0.0, fill_area)

    # Subcaso 3b: 1 vertice em aterro (z1 < 0) e 2 em corte (z2, z3 >= 0)
    else:
        # P12 no segmento pt1-pt2 onde dz=0
        t12 = -z1 / (z2 - z1)
        p12 = (pt1[0] + t12 * (pt2[0] - pt1[0]), pt1[1] + t12 * (pt2[1] - pt1[1]))

        # P13 no segmento pt1-pt3 onde dz=0
        t13 = -z1 / (z3 - z1)
        p13 = (pt1[0] + t13 * (pt3[0] - pt1[0]), pt1[1] + t13 * (pt3[1] - pt1[1]))

        # Regiao de Aterro: triangulo (pt1, p12, p13) com dz = (z1, 0, 0)
        fill_area = _triangle_area_2d(pt1, p12, p13)
        fill_vol = fill_area * abs(z1) / 3.0

        # Regiao de Corte: quad (p12, pt2, pt3, p13)
        cut_area = max(0.0, total_area - fill_area)

        # Sub-triangulo 1: (p12, pt2, pt3) com dz = (0, z2, z3)
        a_c1 = _triangle_area_2d(p12, pt2, pt3)
        v_c1 = a_c1 * (z2 + z3) / 3.0

        # Sub-triangulo 2: (p12, pt3, p13) com dz = (0, z3, 0)
        a_c2 = _triangle_area_2d(p12, pt3, p13)
        v_c2 = a_c2 * (z3) / 3.0

        cut_vol = v_c1 + v_c2

        return max(0.0, cut_vol), max(0.0, fill_vol), max(0.0, cut_area), max(0.0, fill_area)


def _clip_and_process_triangle(
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    dz1: float,
    dz2: float,
    dz3: float,
    boundary: Polygon | None = None,
) -> tuple[float, float, float, float]:
    """Processa um triangulo aplicando recorte espacial opcional por poligono de limite."""
    if boundary is None:
        return _prism_volume_single_triangle(p1, p2, p3, dz1, dz2, dz3)

    tri_poly = Polygon([p1, p2, p3])
    if not tri_poly.intersects(boundary):
        return 0.0, 0.0, 0.0, 0.0

    clipped = tri_poly.intersection(boundary)
    if clipped.is_empty:
        return 0.0, 0.0, 0.0, 0.0

    # Coeficientes do plano dz(x,y) = a*x + b*y + c
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    denom = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)

    if abs(denom) < 1e-12:
        return 0.0, 0.0, 0.0, 0.0

    def _eval_dz(x: float, y: float) -> float:
        w1 = ((y2 - y3) * (x - x3) + (x3 - x2) * (y - y3)) / denom
        w2 = ((y3 - y1) * (x - x3) + (x1 - x3) * (y - y3)) / denom
        w3 = 1.0 - w1 - w2
        return w1 * dz1 + w2 * dz2 + w3 * dz3

    # Decompoe a geometria recortada em triangulos simples
    sub_polys: list[Polygon] = []
    if isinstance(clipped, Polygon):
        sub_polys.append(clipped)
    elif isinstance(clipped, MultiPolygon):
        sub_polys.extend(clipped.geoms)

    tot_cv, tot_fv, tot_ca, tot_fa = 0.0, 0.0, 0.0, 0.0

    for sp in sub_polys:
        if sp.area < 1e-9:
            continue
        # Triangulacao da geometria plana
        tris = triangulate(sp)
        for t in tris:
            t_clipped = t.intersection(sp)
            if t_clipped.is_empty or t_clipped.area < 1e-9:
                continue
            coords = list(t_clipped.exterior.coords)[:3]
            if len(coords) < 3:
                continue
            tp1, tp2, tp3 = (coords[0][0], coords[0][1]), (coords[1][0], coords[1][1]), (coords[2][0], coords[2][1])
            tdz1 = _eval_dz(tp1[0], tp1[1])
            tdz2 = _eval_dz(tp2[0], tp2[1])
            tdz3 = _eval_dz(tp3[0], tp3[1])

            cv, fv, ca, fa = _prism_volume_single_triangle(tp1, tp2, tp3, tdz1, tdz2, tdz3)
            tot_cv += cv
            tot_fv += fv
            tot_ca += ca
            tot_fa += fa

    return tot_cv, tot_fv, tot_ca, tot_fa


# =============================================================================
# 2. CÁLCULO DE VOLUMES (PRISMAS TRIANGULARES)
# =============================================================================

def calculate_volume_dtm_vs_plateau(
    dtm: DigitalTerrainModel,
    plateau_elevation: float,
    boundary_polygon: Polygon | Sequence[tuple[float, float]] | Sequence[tuple[float, float, float]] | None = None,
) -> VolumeResult:
    """Calcula o volume de corte e aterro entre um MDT primitivo e uma cota de plato fixa.

    Utiliza o metodo rigoroso dos prismas triangulares.

    Parameters:
        dtm: Modelo Digital de Terreno primitivo.
        plateau_elevation: Cota do projeto / plato em metros.
        boundary_polygon: Poligono opcional que delimita a area de intervencao.

    Returns:
        VolumeResult com os volumes e areas de corte, aterro e saldo.
    """
    if len(dtm.triangles) == 0:
        return VolumeResult(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, "Triangular Prisms (Plateau)")

    b_poly: Polygon | None = None
    if boundary_polygon is not None:
        if isinstance(boundary_polygon, Polygon):
            b_poly = boundary_polygon
        else:
            coords = [(float(p[0]), float(p[1])) for p in boundary_polygon]
            if coords[0] != coords[-1]:
                coords.append(coords[0])
            b_poly = Polygon(coords)

    total_cut_vol = 0.0
    total_fill_vol = 0.0
    total_cut_area = 0.0
    total_fill_area = 0.0
    num_prisms = 0

    for tri in dtm.triangles:
        p0 = dtm.vertices_xyz[tri[0]]
        p1 = dtm.vertices_xyz[tri[1]]
        p2 = dtm.vertices_xyz[tri[2]]

        pt0 = (p0[0], p0[1])
        pt1 = (p1[0], p1[1])
        pt2 = (p2[0], p2[1])

        dz0 = p0[2] - plateau_elevation
        dz1 = p1[2] - plateau_elevation
        dz2 = p2[2] - plateau_elevation

        cv, fv, ca, fa = _clip_and_process_triangle(pt0, pt1, pt2, dz0, dz1, dz2, b_poly)

        if ca > 0 or fa > 0:
            total_cut_vol += cv
            total_fill_vol += fv
            total_cut_area += ca
            total_fill_area += fa
            num_prisms += 1

    net_vol = total_cut_vol - total_fill_vol
    tot_area = total_cut_area + total_fill_area

    return VolumeResult(
        cut_volume_m3=total_cut_vol,
        fill_volume_m3=total_fill_vol,
        net_volume_m3=net_vol,
        cut_area_m2=total_cut_area,
        fill_area_m2=total_fill_area,
        total_area_m2=tot_area,
        num_prisms=num_prisms,
        calculation_method="Triangular Prisms (Plateau)",
    )


def calculate_volume_dtm_vs_dtm(
    dtm_primitive: DigitalTerrainModel,
    dtm_project: DigitalTerrainModel,
    boundary_polygon: Polygon | Sequence[tuple[float, float]] | Sequence[tuple[float, float, float]] | None = None,
) -> VolumeResult:
    """Calcula o volume de corte e aterro entre dois MDTs (Terreno Primitivo vs Terreno Projeto).

    Constroi a triangulacao conjunta das duas superficies para garantir interpolacao exata.

    Parameters:
        dtm_primitive: MDT do terreno natural primitivo.
        dtm_project: MDT do terreno terraplenado / projeto.
        boundary_polygon: Poligono opcional de contorno / limite de corte.

    Returns:
        VolumeResult estruturado com metricas completas.
    """
    if len(dtm_primitive.triangles) == 0 or len(dtm_project.triangles) == 0:
        return VolumeResult(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, "Triangular Prisms (DTM vs DTM)")

    b_poly: Polygon | None = None
    if boundary_polygon is not None:
        if isinstance(boundary_polygon, Polygon):
            b_poly = boundary_polygon
        else:
            coords = [(float(p[0]), float(p[1])) for p in boundary_polygon]
            if coords[0] != coords[-1]:
                coords.append(coords[0])
            b_poly = Polygon(coords)

    # 1. Combina todos os vertices 2D dos dois MDTs para formar a malha conjunta
    pts_prim = dtm_primitive.vertices_xyz[:, :2]
    pts_proj = dtm_project.vertices_xyz[:, :2]
    combined_xy = np.vstack([pts_prim, pts_proj])

    # Elimina duplicatas de coordenadas 2D
    rounded_xy = np.round(combined_xy, decimals=3)
    _, unique_indices = np.unique(rounded_xy, axis=0, return_index=True)
    joint_vertices = combined_xy[np.sort(unique_indices)]

    if len(joint_vertices) < 3:
        return VolumeResult(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, "Triangular Prisms (DTM vs DTM)")

    joint_delaunay = Delaunay(joint_vertices)

    total_cut_vol = 0.0
    total_fill_vol = 0.0
    total_cut_area = 0.0
    total_fill_area = 0.0
    num_prisms = 0

    # 2. Avalia a diferenca de cota (dz = Z_prim - Z_proj) sobre a malha conjunta
    for tri in joint_delaunay.simplices:
        p0 = joint_vertices[tri[0]]
        p1 = joint_vertices[tri[1]]
        p2 = joint_vertices[tri[2]]

        # Interpola Z no primitivo e no projeto
        z_prim0 = dtm_primitive.interpolate_elevation(p0[0], p0[1])
        z_prim1 = dtm_primitive.interpolate_elevation(p1[0], p1[1])
        z_prim2 = dtm_primitive.interpolate_elevation(p2[0], p2[1])

        z_proj0 = dtm_project.interpolate_elevation(p0[0], p0[1])
        z_proj1 = dtm_project.interpolate_elevation(p1[0], p1[1])
        z_proj2 = dtm_project.interpolate_elevation(p2[0], p2[1])

        # Se algum vertice do triangulo estiver fora da cobertura de um dos MDTs, pula
        if None in (z_prim0, z_prim1, z_prim2, z_proj0, z_proj1, z_proj2):
            continue

        pt0 = (float(p0[0]), float(p0[1]))
        pt1 = (float(p1[0]), float(p1[1]))
        pt2 = (float(p2[0]), float(p2[1]))

        dz0 = float(z_prim0 - z_proj0)
        dz1 = float(z_prim1 - z_proj1)
        dz2 = float(z_prim2 - z_proj2)

        cv, fv, ca, fa = _clip_and_process_triangle(pt0, pt1, pt2, dz0, dz1, dz2, b_poly)

        if ca > 0 or fa > 0:
            total_cut_vol += cv
            total_fill_vol += fv
            total_cut_area += ca
            total_fill_area += fa
            num_prisms += 1

    net_vol = total_cut_vol - total_fill_vol
    tot_area = total_cut_area + total_fill_area

    return VolumeResult(
        cut_volume_m3=total_cut_vol,
        fill_volume_m3=total_fill_vol,
        net_volume_m3=net_vol,
        cut_area_m2=total_cut_area,
        fill_area_m2=total_fill_area,
        total_area_m2=tot_area,
        num_prisms=num_prisms,
        calculation_method="Triangular Prisms (DTM vs DTM)",
    )


# =============================================================================
# 3. PERFIL LONGITUDINAL E SEÇÕES TRANSVERSAIS
# =============================================================================

def _build_alignment_stations(
    alignment_points: Sequence[tuple[float, float] | tuple[float, float, float]],
    station_interval: float = 20.0,
    include_geometry_vertices: bool = True,
) -> tuple[LineString, list[float]]:
    """Gera o alinhamento Shapely e a lista ordenada de estacas ao longo do eixo."""
    pts_2d = [(float(p[0]), float(p[1])) for p in alignment_points]
    if len(pts_2d) < 2:
        raise ValueError("O alinhamento/eixo requer no minimo 2 pontos.")

    line = LineString(pts_2d)
    total_len = line.length

    stations_set = set()
    stations_set.add(0.0)
    stations_set.add(total_len)

    # Estacas em intervalo regular
    if station_interval > 0.0:
        curr_s = station_interval
        while curr_s < total_len:
            stations_set.add(round(curr_s, 3))
            curr_s += station_interval

    # Vertices do alinhamento
    if include_geometry_vertices:
        accum = 0.0
        for i in range(len(pts_2d) - 1):
            d = math.hypot(pts_2d[i + 1][0] - pts_2d[i][0], pts_2d[i + 1][1] - pts_2d[i][1])
            accum += d
            stations_set.add(round(accum, 3))

    sorted_stations = sorted(list(stations_set))
    return line, sorted_stations


def extract_longitudinal_profile(
    alignment_points: Sequence[tuple[float, float] | tuple[float, float, float]],
    dtm_primitive: DigitalTerrainModel,
    dtm_project: DigitalTerrainModel | None = None,
    station_interval: float = 20.0,
    include_geometry_vertices: bool = True,
    alignment_name: str = "Eixo Principal",
) -> LongitudinalProfile:
    """Extrai o perfil longitudinal ao longo de um eixo sobre os MDTs.

    Parameters:
        alignment_points: Pontos 2D/3D que definem o alinhamento.
        dtm_primitive: MDT do terreno natural.
        dtm_project: MDT opcional da cota de projeto / terraplenagem.
        station_interval: Intervalo regular de amostragem das estacas (m).
        include_geometry_vertices: Se True, inclui os PI/vertices do eixo.
        alignment_name: Nome do alinhamento.

    Returns:
        LongitudinalProfile com os pontos amostrados ao longo do eixo.
    """
    line, stations = _build_alignment_stations(
        alignment_points=alignment_points,
        station_interval=station_interval,
        include_geometry_vertices=include_geometry_vertices,
    )

    profile_pts: list[ProfilePoint] = []
    z_vals: list[float] = []

    for s in stations:
        pt_on_line = line.interpolate(s)
        x, y = pt_on_line.x, pt_on_line.y

        z_prim = dtm_primitive.interpolate_elevation(x, y)
        z_proj = dtm_project.interpolate_elevation(x, y) if dtm_project is not None else None

        if z_prim is not None:
            z_vals.append(z_prim)
        if z_proj is not None:
            z_vals.append(z_proj)

        profile_pts.append(
            ProfilePoint(
                station=s,
                x=x,
                y=y,
                z_primitive=z_prim,
                z_project=z_proj,
            )
        )

    min_z = min(z_vals) if z_vals else 0.0
    max_z = max(z_vals) if z_vals else 0.0

    return LongitudinalProfile(
        alignment_name=alignment_name,
        points=profile_pts,
        total_length=line.length,
        min_z=min_z,
        max_z=max_z,
    )


def extract_cross_sections(
    alignment_points: Sequence[tuple[float, float] | tuple[float, float, float]],
    dtm_primitive: DigitalTerrainModel,
    dtm_project: DigitalTerrainModel | None = None,
    station_interval: float = 20.0,
    left_width: float = 15.0,
    right_width: float = 15.0,
    sample_step: float = 1.0,
    include_geometry_vertices: bool = True,
) -> list[CrossSection]:
    """Gera secoes transversais perpendiculares ao eixo com amostragem de cotas.

    Parameters:
        alignment_points: Vertices do eixo.
        dtm_primitive: MDT natural.
        dtm_project: MDT projeto.
        station_interval: Espacamento entre estacas (m).
        left_width: Largura de amostragem a esquerda do eixo (m).
        right_width: Largura de amostragem a direita do eixo (m).
        sample_step: Passo de amostragem ao longo da secao (m).
        include_geometry_vertices: Se True, inclui vertices do eixo.

    Returns:
        Lista de CrossSection com pontos e areas de corte e aterro por secao.
    """
    line, stations = _build_alignment_stations(
        alignment_points=alignment_points,
        station_interval=station_interval,
        include_geometry_vertices=include_geometry_vertices,
    )

    cross_sections: list[CrossSection] = []

    for s in stations:
        center_pt = line.interpolate(s)
        cx, cy = center_pt.x, center_pt.y

        # Calcula o vetor tangente local ao eixo na estaca s
        delta_s = 0.1
        s_prev = max(0.0, s - delta_s)
        s_next = min(line.length, s + delta_s)

        pt_prev = line.interpolate(s_prev)
        pt_next = line.interpolate(s_next)

        dx = pt_next.x - pt_prev.x
        dy = pt_next.y - pt_prev.y
        length = math.hypot(dx, dy)

        if length < 1e-9:
            ux, uy = 1.0, 0.0
        else:
            ux, uy = dx / length, dy / length

        # Vetor normal a direita (uy, -ux) e a esquerda (-uy, ux)
        nx_right, ny_right = uy, -ux

        # Offsets do lado esquerdo (-left_width) ao lado direito (+right_width)
        offsets = list(np.arange(-left_width, right_width + 1e-4, sample_step))
        if 0.0 not in offsets:
            offsets.append(0.0)
            offsets.sort()

        section_pts: list[CrossSectionPoint] = []

        for off in offsets:
            # Ponto no plano XY para o offset fornecido
            px = cx + off * nx_right
            py = cy + off * ny_right

            z_prim = dtm_primitive.interpolate_elevation(px, py)
            z_proj = dtm_project.interpolate_elevation(px, py) if dtm_project is not None else None

            section_pts.append(
                CrossSectionPoint(
                    offset=off,
                    x=px,
                    y=py,
                    z_primitive=z_prim,
                    z_project=z_proj,
                )
            )

        # Calculo de area de corte e aterro da secao transversal por integracao trapezoidal
        cut_area, fill_area = 0.0, 0.0
        if dtm_project is not None and len(section_pts) >= 2:
            for i in range(len(section_pts) - 1):
                p_a = section_pts[i]
                p_b = section_pts[i + 1]

                if p_a.z_primitive is not None and p_a.z_project is not None and \
                   p_b.z_primitive is not None and p_b.z_project is not None:
                    
                    dz_a = p_a.z_primitive - p_a.z_project
                    dz_b = p_b.z_primitive - p_b.z_project
                    dx_off = p_b.offset - p_a.offset

                    if dz_a >= 0 and dz_b >= 0:
                        cut_area += 0.5 * (dz_a + dz_b) * dx_off
                    elif dz_a <= 0 and dz_b <= 0:
                        fill_area += 0.5 * (abs(dz_a) + abs(dz_b)) * dx_off
                    else:
                        # Cruzamento de cota zero no segmento da secao
                        t = abs(dz_a) / (abs(dz_a) + abs(dz_b))
                        w1 = dx_off * t
                        w2 = dx_off * (1.0 - t)
                        if dz_a > 0:
                            cut_area += 0.5 * dz_a * w1
                            fill_area += 0.5 * abs(dz_b) * w2
                        else:
                            fill_area += 0.5 * abs(dz_a) * w1
                            cut_area += 0.5 * dz_b * w2

        cross_sections.append(
            CrossSection(
                station=s,
                center_x=cx,
                center_y=cy,
                points=section_pts,
                cut_area_m2=cut_area,
                fill_area_m2=fill_area,
            )
        )

    return cross_sections


def calculate_volume_by_sections(cross_sections: Sequence[CrossSection]) -> VolumeResult:
    """Calcula o volume pelo metodo das secoes transversais / areas medias.

    Formula: V = sum( (Area_A + Area_B)/2 * dist )
    """
    if len(cross_sections) < 2:
        return VolumeResult(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, "Average End Area (Sections)")

    tot_cut_vol = 0.0
    tot_fill_vol = 0.0
    tot_cut_area = 0.0
    tot_fill_area = 0.0

    for i in range(len(cross_sections) - 1):
        sec_a = cross_sections[i]
        sec_b = cross_sections[i + 1]

        dist = sec_b.station - sec_a.station
        if dist <= 0.0:
            continue

        v_cut = 0.5 * (sec_a.cut_area_m2 + sec_b.cut_area_m2) * dist
        v_fill = 0.5 * (sec_a.fill_area_m2 + sec_b.fill_area_m2) * dist

        tot_cut_vol += v_cut
        tot_fill_vol += v_fill

        tot_cut_area += sec_a.cut_area_m2
        tot_fill_area += sec_b.fill_area_m2

    # Area media ocupada
    avg_cut_area = tot_cut_area / len(cross_sections)
    avg_fill_area = tot_fill_area / len(cross_sections)

    return VolumeResult(
        cut_volume_m3=tot_cut_vol,
        fill_volume_m3=tot_fill_vol,
        net_volume_m3=tot_cut_vol - tot_fill_vol,
        cut_area_m2=avg_cut_area,
        fill_area_m2=avg_fill_area,
        total_area_m2=avg_cut_area + avg_fill_area,
        num_prisms=len(cross_sections) - 1,
        calculation_method="Average End Area (Sections)",
    )


# =============================================================================
# 4. EXPORTAÇÃO CAD (PERFIL E SEÇÕES TRANSVERSAIS)
# =============================================================================

def export_profile_dxf(
    profile: LongitudinalProfile,
    filepath: str | Path,
    scale_horizontal: float = 1.0 / 1000.0,
    scale_vertical: float = 1.0 / 100.0,
    dxf_version: str = "R2010",
) -> None:
    """Exporta o perfil longitudinal para um desenho técnico CAD DXF."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.new(dxf_version)
    msp = doc.modelspace()

    # Camadas tecnicas
    layers = {
        "PERFIL_TERRENO": 3,   # Verde
        "PERFIL_PROJETO": 1,   # Vermelho
        "PERFIL_GRADE": 8,     # Cinza
        "PERFIL_TEXTOS": 7,    # Branco
    }
    for name, color in layers.items():
        if name not in doc.layers:
            doc.layers.add(name=name, color=color)

    if not profile.points:
        doc.saveas(str(path))
        return

    # Escalas de desenho
    h_scale = 1.0 / scale_horizontal
    v_scale = 1.0 / scale_vertical
    distortion = v_scale / h_scale  # Exagero vertical habitual (ex: 10x)

    datum_z = math.floor(profile.min_z / 10.0) * 10.0 - 5.0

    pts_prim_cad = []
    pts_proj_cad = []

    for pt in profile.points:
        x_cad = pt.station
        if pt.z_primitive is not None:
            y_cad_prim = (pt.z_primitive - datum_z) * distortion
            pts_prim_cad.append((x_cad, y_cad_prim))

        if pt.z_project is not None:
            y_cad_proj = (pt.z_project - datum_z) * distortion
            pts_proj_cad.append((x_cad, y_cad_proj))

    # Desenha polilinhas do perfil
    if len(pts_prim_cad) >= 2:
        msp.add_lwpolyline(pts_prim_cad, dxfattribs={"layer": "PERFIL_TERRENO"})
    if len(pts_proj_cad) >= 2:
        msp.add_lwpolyline(pts_proj_cad, dxfattribs={"layer": "PERFIL_PROJETO"})

    # Grade e estacamento
    for pt in profile.points:
        x_cad = pt.station
        txt_st = f"Est. {pt.station:.0f}m"
        t = msp.add_text(txt_st, dxfattribs={"layer": "PERFIL_TEXTOS", "height": 1.5, "rotation": 90.0})
        t.set_placement((x_cad, -5.0), align=TextEntityAlignment.MIDDLE_RIGHT)

    doc.saveas(str(path))


def export_cross_sections_dxf(
    cross_sections: Sequence[CrossSection],
    filepath: str | Path,
    dxf_version: str = "R2010",
) -> None:
    """Exporta a prancha de secoes transversais para CAD DXF em malha disposta."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.new(dxf_version)
    msp = doc.modelspace()

    layers = {
        "SECAO_TERRENO": 3,
        "SECAO_PROJETO": 1,
        "SECAO_TEXTOS": 7,
    }
    for name, color in layers.items():
        if name not in doc.layers:
            doc.layers.add(name=name, color=color)

    # Dispoe as secoes em grade 2xN
    col_spacing = 60.0
    row_spacing = 40.0

    for idx, sec in enumerate(cross_sections):
        col = idx % 2
        row = idx // 2

        origin_x = col * col_spacing
        origin_y = -row * row_spacing

        # Titulo da secao
        title = f"Estaca {sec.station:.2f}m (C={sec.cut_area_m2:.2f}m², A={sec.fill_area_m2:.2f}m²)"
        txt = msp.add_text(title, dxfattribs={"layer": "SECAO_TEXTOS", "height": 1.5})
        txt.set_placement((origin_x, origin_y + 10.0), align=TextEntityAlignment.BOTTOM_LEFT)

        pts_prim = []
        pts_proj = []

        for p in sec.points:
            if p.z_primitive is not None:
                pts_prim.append((origin_x + p.offset, origin_y + (p.z_primitive % 50.0)))
            if p.z_project is not None:
                pts_proj.append((origin_x + p.offset, origin_y + (p.z_project % 50.0)))

        if len(pts_prim) >= 2:
            msp.add_lwpolyline(pts_prim, dxfattribs={"layer": "SECAO_TERRENO"})
        if len(pts_proj) >= 2:
            msp.add_lwpolyline(pts_proj, dxfattribs={"layer": "SECAO_PROJETO"})

    doc.saveas(str(path))
