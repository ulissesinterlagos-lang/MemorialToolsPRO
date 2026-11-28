"""Modulo de parcelamento de solo: Desmembramento, Remembramento e Divisao de Areas.

Fornece operacoes topograficas rigorosas utilizando Shapely e busca binaria geometrica:
1. Desmembramento por linha paralela a um segmento de referencia ou azimute.
2. Desmembramento por corte radial pivotado em um vertice fixo.
3. Divisao automatica de um poligono em N lotes de areas iguais ou especificadas.
4. Remembramento (fusao) de multiplos poligonos adjacentes com remocao de vertices colineares redundantes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Literal, Sequence

import numpy as np
from shapely.geometry import GeometryCollection, LineString, MultiPolygon, Point, Polygon
from shapely.ops import split, unary_union

from core.geodesy import calculate_azimuth, polygon_area_and_perimeter


@dataclass
class SubdivisionCutResult:
    """Resultado de uma operacao de desmembramento / corte de poligono."""

    lot: Polygon
    remainder: Polygon
    cut_line: LineString
    target_area: float
    lot_area: float
    remainder_area: float
    error_m2: float

    @property
    def is_success(self) -> bool:
        """Indica se a diferenca entre a area obtida e a area alvo esta dentro da tolerancia."""
        return abs(self.error_m2) <= 1e-3


def _ensure_polygon(poly_input: Polygon | Sequence[tuple[float, float]] | Sequence[tuple[float, float, float]]) -> Polygon:
    """Garante que a entrada seja um Shapely Polygon valido e simplificado."""
    if isinstance(poly_input, Polygon):
        poly = poly_input
    else:
        coords = [(float(pt[0]), float(pt[1])) for pt in poly_input]
        if coords[0] != coords[-1]:
            coords.append(coords[0])
        poly = Polygon(coords)

    if not poly.is_valid:
        poly = poly.buffer(0)

    if poly.is_empty or not isinstance(poly, (Polygon, MultiPolygon)):
        raise ValueError("Geometria de poligono invalida fornecida para parcelamento.")

    if isinstance(poly, MultiPolygon):
        # Seleciona o maior componente se for um MultiPolygon
        poly = max(poly.geoms, key=lambda g: g.area)

    return poly


def _get_direction_and_normal(
    reference_direction: tuple[tuple[float, float], tuple[float, float]] | float | int | Sequence[tuple[float, float]]
) -> tuple[np.ndarray, np.ndarray]:
    """Extrai o vetor unitario de direcao (u) e o vetor normal perpendicular (n)."""
    if isinstance(reference_direction, (float, int)):
        az_deg = float(reference_direction)
        az_rad = math.radians(az_deg)
        # Azimute: 0=Norte(0,1), 90=Leste(1,0)
        u_x = math.sin(az_rad)
        u_y = math.cos(az_rad)
    elif isinstance(reference_direction, (tuple, list)) and len(reference_direction) == 2:
        pt1 = reference_direction[0]
        pt2 = reference_direction[1]
        dx = pt2[0] - pt1[0]
        dy = pt2[1] - pt1[1]
        length = math.hypot(dx, dy)
        if length < 1e-9:
            raise ValueError("Pontos do segmento de referencia sao coincidentes.")
        u_x = dx / length
        u_y = dy / length
    else:
        raise ValueError("reference_direction deve ser um azimute (float/int) ou um par de pontos ((x1,y1), (x2,y2)).")

    u_vec = np.array([u_x, u_y], dtype=np.float64)
    # Normal a 90 graus no sentido horario (u_y, -u_x) apontando a direita da direcao de referencia
    n_vec = np.array([u_y, -u_x], dtype=np.float64)

    return u_vec, n_vec


def _evaluate_parallel_cut(
    poly: Polygon,
    u_vec: np.ndarray,
    n_vec: np.ndarray,
    h: float,
    bbox_span: float,
) -> tuple[Polygon, Polygon, float, float, LineString]:
    """Calcula a divisao do poligono por uma linha em deslocamento h na normal n_vec."""
    center_pt = h * n_vec
    p_start = center_pt - 10.0 * bbox_span * u_vec
    p_end = center_pt + 10.0 * bbox_span * u_vec

    cut_line = LineString([(p_start[0], p_start[1]), (p_end[0], p_end[1])])

    split_result = split(poly, cut_line)

    pieces_lower: list[Polygon] = []
    pieces_upper: list[Polygon] = []

    for geom in split_result.geoms:
        if not isinstance(geom, Polygon) or geom.area < 1e-9:
            continue
        c = geom.centroid
        proj_h = c.x * n_vec[0] + c.y * n_vec[1]
        if proj_h <= h:
            pieces_lower.append(geom)
        else:
            pieces_upper.append(geom)

    geom_lower = unary_union(pieces_lower) if pieces_lower else Polygon()
    geom_upper = unary_union(pieces_upper) if pieces_upper else Polygon()

    if isinstance(geom_lower, MultiPolygon):
        geom_lower = max(geom_lower.geoms, key=lambda g: g.area)
    if isinstance(geom_upper, MultiPolygon):
        geom_upper = max(geom_upper.geoms, key=lambda g: g.area)

    area_lower = geom_lower.area if isinstance(geom_lower, Polygon) else 0.0
    area_upper = geom_upper.area if isinstance(geom_upper, Polygon) else 0.0

    return geom_lower, geom_upper, area_lower, area_upper, cut_line


def subdivide_by_parallel_cut(
    polygon: Polygon | Sequence[tuple[float, float]] | Sequence[tuple[float, float, float]],
    target_area: float,
    reference_direction: tuple[tuple[float, float], tuple[float, float]] | float | int,
    side: Literal["lower", "upper"] = "lower",
    tolerance: float = 1e-4,
    max_iterations: int = 80,
) -> SubdivisionCutResult:
    """Desmembra um poligono por uma linha de corte paralela a uma direcao de referencia.

    Utiliza busca binaria rigorosa sobre o eixo normal para determinar a posicao exata
    da linha de corte que gera a area solicitada.

    Parameters:
        polygon: Shapely Polygon ou sequencia de coordenadas dos vertices.
        target_area: Area desejada para o lote desmembrado em m².
        reference_direction: Azimute (graus) ou par de pontos ((x1,y1), (x2,y2)) definindo a direcao.
        side: "lower" para acumular a area do lado de menor projecao normal, "upper" para o lado oposto.
        tolerance: Tolerancia de convergencia de area em m² (padrao: 1e-4 m²).
        max_iterations: Numero maximo de iteracoes de busca binaria.

    Returns:
        SubdivisionCutResult contendo o lote destacado, remanescente, linha de corte e erros.
    """
    poly = _ensure_polygon(polygon)
    total_area = poly.area

    if target_area <= 0.0:
        raise ValueError(f"Area alvo ({target_area:.2f} m²) deve ser estritamente positiva.")
    if target_area >= total_area:
        raise ValueError(
            f"Area alvo ({target_area:.2f} m²) nao pode ser maior ou igual a area total do poligono ({total_area:.2f} m²)."
        )

    u_vec, n_vec = _get_direction_and_normal(reference_direction)

    ext_coords = np.array(poly.exterior.coords, dtype=np.float64)
    projections = ext_coords[:, 0] * n_vec[0] + ext_coords[:, 1] * n_vec[1]

    h_min = float(np.min(projections))
    h_max = float(np.max(projections))

    min_x, min_y, max_x, max_y = poly.bounds
    bbox_span = math.hypot(max_x - min_x, max_y - min_y)

    low = h_min
    high = h_max

    best_lot = Polygon()
    best_rem = Polygon()
    best_cut_line = LineString()
    best_error = float("inf")

    for _ in range(max_iterations):
        mid = (low + high) * 0.5
        g_low, g_up, a_low, a_up, c_line = _evaluate_parallel_cut(poly, u_vec, n_vec, mid, bbox_span)

        current_lot = g_low if side == "lower" else g_up
        current_rem = g_up if side == "lower" else g_low
        current_area = a_low if side == "lower" else a_up

        error = current_area - target_area
        abs_err = abs(error)

        if abs_err < abs(best_error):
            best_error = error
            best_lot = current_lot
            best_rem = current_rem
            best_cut_line = c_line

        if abs_err <= tolerance:
            break

        if side == "lower":
            if current_area < target_area:
                low = mid
            else:
                high = mid
        else:
            if current_area < target_area:
                high = mid
            else:
                low = mid

    lot_area = best_lot.area if isinstance(best_lot, Polygon) else 0.0
    rem_area = best_rem.area if isinstance(best_rem, Polygon) else 0.0

    return SubdivisionCutResult(
        lot=best_lot,
        remainder=best_rem,
        cut_line=best_cut_line,
        target_area=target_area,
        lot_area=lot_area,
        remainder_area=rem_area,
        error_m2=lot_area - target_area,
    )


def subdivide_by_pivot_cut(
    polygon: Polygon | Sequence[tuple[float, float]] | Sequence[tuple[float, float, float]],
    target_area: float,
    pivot_vertex: tuple[float, float] | Point | int,
    start_angle_deg: float | None = None,
    end_angle_deg: float | None = None,
    tolerance: float = 1e-4,
    max_iterations: int = 80,
) -> SubdivisionCutResult:
    """Desmembra um poligono por um raio de corte partindo de um vertice ou ponto fixo (pivo).

    Varre o angulo do raio a partir do pivo usando busca binaria geometrica para destacar a area desejada.

    Parameters:
        polygon: Shapely Polygon ou sequencia de coordenadas.
        target_area: Area desejada para o lote em m².
        pivot_vertex: Ponto (x, y), Shapely Point ou indice do vertice do poligono.
        start_angle_deg: Angulo inicial em graus (0=Leste, 90=Norte). Se None, calculado automaticamente.
        end_angle_deg: Angulo final em graus. Se None, varia em 360 graus a partir do inicial.
        tolerance: Tolerancia de convergencia de area em m².
        max_iterations: Iteracoes maximas de busca binaria.

    Returns:
        SubdivisionCutResult contendo o lote destacado, remanescente e linha de corte.
    """
    poly = _ensure_polygon(polygon)
    total_area = poly.area

    if target_area <= 0.0 or target_area >= total_area:
        raise ValueError(f"Area alvo ({target_area:.2f} m²) invalida para poligono de area {total_area:.2f} m².")

    # Identifica as coordenadas do ponto pivo
    if isinstance(pivot_vertex, int):
        coords = list(poly.exterior.coords)
        idx = pivot_vertex % (len(coords) - 1)
        px, py = coords[idx][0], coords[idx][1]
    elif isinstance(pivot_vertex, Point):
        px, py = pivot_vertex.x, pivot_vertex.y
    else:
        px, py = float(pivot_vertex[0]), float(pivot_vertex[1])

    pivot_pt = Point(px, py)

    min_x, min_y, max_x, max_y = poly.bounds
    radius = math.hypot(max_x - min_x, max_y - min_y) * 5.0

    if start_angle_deg is None:
        start_angle_deg = 0.0
    if end_angle_deg is None:
        end_angle_deg = start_angle_deg + 360.0

    low_ang = start_angle_deg
    high_ang = end_angle_deg

    def _eval_angle(ang_deg: float) -> tuple[Polygon, Polygon, float, LineString]:
        ang_rad = math.radians(ang_deg)
        dx = math.cos(ang_rad) * radius
        dy = math.sin(ang_rad) * radius

        p_end_x = px + dx
        p_end_y = py + dy
        p_start_x = px - dx
        p_start_y = py - dy

        c_line = LineString([(p_start_x, p_start_y), (p_end_x, p_end_y)])
        split_res = split(poly, c_line)

        p_a: list[Polygon] = []
        p_b: list[Polygon] = []

        for g in split_res.geoms:
            if not isinstance(g, Polygon) or g.area < 1e-9:
                continue
            c = g.centroid
            # Classifica o lado pelo angulo em relacao ao pivo
            v_x = c.x - px
            v_y = c.y - py
            c_ang = math.degrees(math.atan2(v_y, v_x)) % 360.0
            sweep_ang = (c_ang - (start_angle_deg % 360.0)) % 360.0
            target_sweep = (ang_deg - start_angle_deg) % 360.0

            if sweep_ang <= target_sweep:
                p_a.append(g)
            else:
                p_b.append(g)

        g_a = unary_union(p_a) if p_a else Polygon()
        g_b = unary_union(p_b) if p_b else Polygon()

        if isinstance(g_a, MultiPolygon):
            g_a = max(g_a.geoms, key=lambda g: g.area)
        if isinstance(g_b, MultiPolygon):
            g_b = max(g_b.geoms, key=lambda g: g.area)

        area_a = g_a.area if isinstance(g_a, Polygon) else 0.0
        return g_a, g_b, area_a, c_line

    best_lot = Polygon()
    best_rem = Polygon()
    best_cut_line = LineString()
    best_error = float("inf")

    for _ in range(max_iterations):
        mid_ang = (low_ang + high_ang) * 0.5
        g_a, g_b, area_a, c_line = _eval_angle(mid_ang)

        error = area_a - target_area
        abs_err = abs(error)

        if abs_err < abs(best_error):
            best_error = error
            best_lot = g_a
            best_rem = g_b
            best_cut_line = c_line

        if abs_err <= tolerance:
            break

        if area_a < target_area:
            low_ang = mid_ang
        else:
            high_ang = mid_ang

    lot_area = best_lot.area if isinstance(best_lot, Polygon) else 0.0
    rem_area = best_rem.area if isinstance(best_rem, Polygon) else 0.0

    return SubdivisionCutResult(
        lot=best_lot,
        remainder=best_rem,
        cut_line=best_cut_line,
        target_area=target_area,
        lot_area=lot_area,
        remainder_area=rem_area,
        error_m2=lot_area - target_area,
    )


def subdivide_n_lots(
    polygon: Polygon | Sequence[tuple[float, float]] | Sequence[tuple[float, float, float]],
    n_lots_or_areas: int | Sequence[float],
    reference_direction: tuple[tuple[float, float], tuple[float, float]] | float | int = 0.0,
    tolerance: float = 1e-4,
) -> list[SubdivisionCutResult]:
    """Divide um poligono em N lotes de areas iguais ou de acordo com uma lista de areas especificas.

    Parameters:
        polygon: Shapely Polygon ou lista de coordenadas.
        n_lots_or_areas: Numero inteiro N de lotes iguais OU lista de areas especificadas em m².
        reference_direction: Azimute ou segmento de referencia para os cortes paralelos.
        tolerance: Tolerancia de convergencia por lote.

    Returns:
        Lista de SubdivisionCutResult para cada lote destacado.
    """
    poly = _ensure_polygon(polygon)
    total_area = poly.area

    if isinstance(n_lots_or_areas, int):
        n = n_lots_or_areas
        if n < 2:
            raise ValueError("O numero de lotes deve ser pelo menos 2.")
        target_areas = [total_area / n] * n
    else:
        target_areas = [float(a) for a in n_lots_or_areas]
        if len(target_areas) < 2:
            raise ValueError("Devem ser fornecidas pelo menos 2 areas para a divisao.")
        sum_specified = sum(target_areas)
        if abs(sum_specified - total_area) > 1e-2:
            raise ValueError(
                f"A soma das areas especificadas ({sum_specified:.2f} m²) difere da area total do poligono ({total_area:.2f} m²)."
            )

    results: list[SubdivisionCutResult] = []
    current_rem = poly

    for i in range(len(target_areas) - 1):
        target_a = target_areas[i]
        cut_res = subdivide_by_parallel_cut(
            polygon=current_rem,
            target_area=target_a,
            reference_direction=reference_direction,
            side="lower",
            tolerance=tolerance,
        )
        results.append(cut_res)
        current_rem = cut_res.remainder

    # O ultimo lote e o remanescente final
    last_target = target_areas[-1]
    last_res = SubdivisionCutResult(
        lot=current_rem,
        remainder=Polygon(),
        cut_line=LineString(),
        target_area=last_target,
        lot_area=current_rem.area,
        remainder_area=0.0,
        error_m2=current_rem.area - last_target,
    )
    results.append(last_res)

    return results


def remove_collinear_vertices(
    geometry: Polygon | MultiPolygon,
    tolerance: float = 1e-5,
) -> Polygon | MultiPolygon:
    """Remove vertices colineares redundantes dos aneis exterior e interiores de uma geometria Shapely.

    Parameters:
        geometry: Shapely Polygon ou MultiPolygon.
        tolerance: Tolerancia em metros para a distancia perpendicular de colinearidade.

    Returns:
        Nova geometria simplificada sem vertices intermediarios colineares.
    """
    def _clean_ring(ring_coords: Sequence[tuple[float, ...]]) -> list[tuple[float, float]]:
        pts = [(float(c[0]), float(c[1])) for c in ring_coords]
        if len(pts) <= 4:
            return pts

        # Garante anel aberto para filtragem
        if pts[0] == pts[-1]:
            pts = pts[:-1]

        n = len(pts)
        keep = [True] * n

        for i in range(n):
            p_prev = np.array(pts[i - 1], dtype=np.float64)
            p_curr = np.array(pts[i], dtype=np.float64)
            p_next = np.array(pts[(i + 1) % n], dtype=np.float64)

            v_line = p_next - p_prev
            len_line = np.hypot(v_line[0], v_line[1])

            if len_line < 1e-9:
                keep[i] = False
                continue

            # Area do triangulo / produto vetorial 2D
            cross_prod = abs((p_next[0] - p_prev[0]) * (p_prev[1] - p_curr[1]) - (p_prev[0] - p_curr[0]) * (p_next[1] - p_prev[1]))
            dist_perp = cross_prod / len_line

            if dist_perp <= tolerance:
                # Verifica se p_curr esta entre p_prev e p_next (produto escalar > 0)
                v1 = p_curr - p_prev
                v2 = p_next - p_curr
                if np.dot(v1, v2) >= 0:
                    keep[i] = False

        cleaned = [pts[i] for i in range(n) if keep[i]]
        if len(cleaned) < 3:
            return pts
        # Garante anel fechado
        cleaned.append(cleaned[0])
        return cleaned

    if isinstance(geometry, Polygon):
        if geometry.is_empty:
            return geometry
        ext_clean = _clean_ring(geometry.exterior.coords)
        int_clean = [_clean_ring(ring.coords) for ring in geometry.interiors]
        res_poly = Polygon(shell=ext_clean, holes=int_clean)
        return res_poly if res_poly.is_valid else geometry

    elif isinstance(geometry, MultiPolygon):
        cleaned_polys = [remove_collinear_vertices(p, tolerance) for p in geometry.geoms if isinstance(p, Polygon)]
        return MultiPolygon(cleaned_polys)

    return geometry


def merge_polygons(
    polygons: Sequence[Polygon | Sequence[tuple[float, float]] | Sequence[tuple[float, float, float]]],
    collinear_tolerance: float = 1e-5,
) -> Polygon | MultiPolygon:
    """Realiza o remembramento (fusao) de multiplos poligonos adjacentes.

    Elimina as divisas internas e remove vertices colineares redundantes da geometria resultante.

    Parameters:
        polygons: Lista de Shapely Polygons ou listas de coordenadas de vertices.
        collinear_tolerance: Tolerancia em metros para a simplificacao de vertices colineares.

    Returns:
        Polygon ou MultiPolygon resultante da uniao limpa.
    """
    if not polygons:
        raise ValueError("Nenhum poligono fornecido para o remembramento.")

    shapely_polys: list[Polygon] = [_ensure_polygon(p) for p in polygons]

    # Realiza a uniao espacial
    merged = unary_union(shapely_polys)

    if merged.is_empty:
        raise ValueError("A uniao dos poligonos fornecidos resultou em uma geometria vazia.")

    # Aplica a limpeza de vertices colineares
    if isinstance(merged, (Polygon, MultiPolygon)):
        cleaned_merged = remove_collinear_vertices(merged, tolerance=collinear_tolerance)
        return cleaned_merged

    return merged
