"""Modulo de Modelo Digital de Terreno (MDT / TIN), Interpolacao e Curvas de Nivel.

Fornece:
1. Geracao de Malha Triangular Irregular (TIN) via Delaunay 2D (scipy.spatial.Delaunay).
2. Suporte a linhas de quebra / linhas obrigatorias (breaklines) via densificacao e insercao.
3. Filtragem de triangulos espurios por comprimento maximo de aresta.
4. Interpolacao de cota (Z) rigorosa via coordenadas baricentricas no plano de cada triangulo.
5. Extracao vetorial de curvas de nivel mestras e intermediarias (marching triangles).
6. Encadeamento e suavizacao vetorial de curvas de nivel (algoritmo de Chaikin / B-Spline).
7. Calculo de metricas topograficas do terreno: area projetada (2D), area real 3D, cotas extremas e declividade.
8. Exportacao estruturada para CAD (.dxf) com organizacao em camadas tecnicas (CURVAS_MESTRAS, CURVAS_INTERMEDIARIAS, MDT_TRIANGULOS, MDT_COTAS).
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

import ezdxf
from ezdxf.enums import TextEntityAlignment
import numpy as np
from scipy.spatial import Delaunay
from shapely.geometry import LineString, MultiLineString, Point, Polygon

from core.importers_points import TopoPoint


@dataclass
class ContourLine:
    """Representacao vetorial de uma curva de nivel."""
    elevation: float
    points: list[tuple[float, float, float]]
    is_index: bool = False  # True = Mestra, False = Intermediaria
    is_closed: bool = False

    @property
    def length_2d(self) -> float:
        """Comprimento 2D da curva de nivel."""
        if len(self.points) < 2:
            return 0.0
        coords = np.array(self.points)[:, :2]
        deltas = np.diff(coords, axis=0)
        return float(np.sum(np.hypot(deltas[:, 0], deltas[:, 1])))


@dataclass
class TerrainStatistics:
    """Metricas e estatisticas geometricas do MDT."""
    min_elevation: float
    max_elevation: float
    mean_elevation: float
    area_2d_m2: float
    area_3d_m2: float
    num_triangles: int
    num_vertices: int
    mean_slope_degrees: float


@dataclass
class DtmDxfExportOptions:
    """Opcoes de estilizacao e exportacao do MDT para DXF."""
    dxf_version: str = "R2010"
    export_triangles: bool = True
    export_intermediate_contours: bool = True
    export_index_contours: bool = True
    export_contour_labels: bool = True
    color_index_contours: int = 1         # Vermelho
    color_intermediate_contours: int = 8  # Cinza escuro
    color_triangles: int = 9              # Cinza claro
    color_labels: int = 7                 # Branco / Preto
    text_height_labels: float = 1.2
    label_spacing: float = 100.0          # Distancia aproximada entre rotulos ao longo da curva mestra


class DigitalTerrainModel:
    """Modelo Digital de Terreno (MDT / TIN) baseado em Triangulacao de Delaunay."""

    def __init__(
        self,
        points: Sequence[TopoPoint | tuple[float, float, float] | Sequence[float]],
        breaklines: Sequence[Sequence[tuple[float, float, float] | Sequence[float]]] | None = None,
        max_edge_length: float | None = None,
        breakline_densify_interval: float = 2.0,
    ):
        """Inicializa e controi a triangulacao do terreno.

        Parameters:
            points: Nuvem de pontos 3D contendo coordenadas (X, Y, Z).
            breaklines: Lista de linhas de quebra (cristas, talvegues, bordas) com pontos 3D.
            max_edge_length: Comprimento maximo de aresta para descartar triangulos espurios de borda.
            breakline_densify_interval: Intervalo de densificacao de pontos ao longo das breaklines em metros.
        """
        self.max_edge_length = max_edge_length
        self._raw_points = list(points)
        self._breaklines = list(breaklines) if breaklines else []
        self.breakline_densify_interval = breakline_densify_interval

        self.vertices_xyz: np.ndarray = np.empty((0, 3), dtype=np.float64)
        self.triangles: np.ndarray = np.empty((0, 3), dtype=np.int32)
        self.delaunay: Delaunay | None = None

        self._build_tin()

    def _build_tin(self) -> None:
        """Processa pontos, insere breaklines densificadas e triangula via Delaunay."""
        pts_list: list[tuple[float, float, float]] = []

        # 1. Processa pontos principais
        for p in self._raw_points:
            if isinstance(p, TopoPoint):
                pts_list.append((float(p.easting), float(p.northing), float(p.elevation)))
            elif isinstance(p, (tuple, list)) and len(p) >= 3:
                pts_list.append((float(p[0]), float(p[1]), float(p[2])))
            else:
                raise ValueError(f"Formato de ponto invalido no MDT: {p}")

        # 2. Processa breaklines com densificacao para conformar a triangulacao
        for bl in self._breaklines:
            bl_coords = [(float(pt[0]), float(pt[1]), float(pt[2])) for pt in bl if len(pt) >= 3]
            if len(bl_coords) < 2:
                continue

            for i in range(len(bl_coords) - 1):
                p1 = bl_coords[i]
                p2 = bl_coords[i + 1]
                dx = p2[0] - p1[0]
                dy = p2[1] - p1[1]
                dz = p2[2] - p1[2]
                dist_xy = math.hypot(dx, dy)

                pts_list.append(p1)

                if dist_xy > self.breakline_densify_interval:
                    num_steps = max(1, int(math.ceil(dist_xy / self.breakline_densify_interval)))
                    for step in range(1, num_steps):
                        t = step / float(num_steps)
                        interp_x = p1[0] + t * dx
                        interp_y = p1[1] + t * dy
                        interp_z = p1[2] + t * dz
                        pts_list.append((interp_x, interp_y, interp_z))

            pts_list.append(bl_coords[-1])

        if len(pts_list) < 3:
            raise ValueError("O MDT requer no minimo 3 pontos nao colineares para triangulacao.")

        # 3. Remove duplicatas espaciais no plano 2D com tolerancia de 1mm
        raw_arr = np.array(pts_list, dtype=np.float64)
        # Ordena e elimina duplicatas de coordenadas (X, Y)
        rounded_xy = np.round(raw_arr[:, :2], decimals=3)
        _, unique_indices = np.unique(rounded_xy, axis=0, return_index=True)
        self.vertices_xyz = raw_arr[np.sort(unique_indices)]

        if len(self.vertices_xyz) < 3:
            raise ValueError("Apos remocao de duplicatas, restaram menos de 3 pontos para o MDT.")

        coords_2d = self.vertices_xyz[:, :2]
        self.delaunay = Delaunay(coords_2d)

        all_triangles = self.delaunay.simplices.copy()

        # 4. Filtragem de arestas excessivamente longas (triangulos espurios na borda convexa)
        if self.max_edge_length is not None and self.max_edge_length > 0:
            valid_triangles = []
            for tri in all_triangles:
                p0 = coords_2d[tri[0]]
                p1 = coords_2d[tri[1]]
                p2 = coords_2d[tri[2]]

                d01 = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
                d12 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                d20 = math.hypot(p0[0] - p2[0], p0[1] - p2[1])

                if max(d01, d12, d20) <= self.max_edge_length:
                    valid_triangles.append(tri)

            self.triangles = np.array(valid_triangles, dtype=np.int32) if valid_triangles else np.empty((0, 3), dtype=np.int32)
        else:
            self.triangles = all_triangles

    @property
    def num_vertices(self) -> int:
        return len(self.vertices_xyz)

    @property
    def num_triangles(self) -> int:
        return len(self.triangles)

    # -------------------------------------------------------------------------
    # INTERPOLACAO DE COTA (Z)
    # -------------------------------------------------------------------------
    def interpolate_elevation(self, x: float, y: float) -> float | None:
        """Interpola rigorosamente a cota Z de um ponto (X, Y) sobre o plano do triangulo que o contem.

        Retorna None se o ponto estiver fora da area do MDT.
        """
        if self.delaunay is None or len(self.triangles) == 0:
            return None

        pt = np.array([float(x), float(y)], dtype=np.float64)
        simplex_idx = self.delaunay.find_simplex(pt)
        if simplex_idx < 0:
            return None

        # Verifica se o simplex encontrado pertence aos triangulos validos
        simplex_verts = self.delaunay.simplices[simplex_idx]
        # Se houve filtragem por max_edge_length, confirma se o triangulo esta mantido
        if self.max_edge_length is not None:
            is_valid_simplex = False
            for tri in self.triangles:
                if np.array_equal(tri, simplex_verts):
                    is_valid_simplex = True
                    break
            if not is_valid_simplex:
                return None

        p0_idx, p1_idx, p2_idx = simplex_verts
        p0 = self.vertices_xyz[p0_idx]
        p1 = self.vertices_xyz[p1_idx]
        p2 = self.vertices_xyz[p2_idx]

        # Calculo via coordenadas baricentricas 2D
        x0, y0, z0 = p0
        x1, y1, z1 = p1
        x2, y2, z2 = p2

        denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denom) < 1e-12:
            # Triangulo degenerado colinear
            return float((z0 + z1 + z2) / 3.0)

        w0 = ((y1 - y2) * (x - x2) + (x2 - x1) * (y - y2)) / denom
        w1 = ((y2 - y0) * (x - x2) + (x0 - x2) * (y - y2)) / denom
        w2 = 1.0 - w0 - w1

        # Z interpolado no plano tridimensional
        z = w0 * z0 + w1 * z1 + w2 * z2
        return float(z)

    def interpolate_grid(
        self,
        grid_x: np.ndarray,
        grid_y: np.ndarray,
    ) -> np.ndarray:
        """Interpola cotas Z em uma grade regular ou matriz de coordenadas X e Y.

        Retorna matriz numpy com os Zs interpolados (np.nan para pontos fora do modelo).
        """
        x_flat = np.asarray(grid_x, dtype=np.float64).ravel()
        y_flat = np.asarray(grid_y, dtype=np.float64).ravel()
        z_out = np.full(x_flat.shape, np.nan, dtype=np.float64)

        for i in range(len(x_flat)):
            val = self.interpolate_elevation(x_flat[i], y_flat[i])
            if val is not None:
                z_out[i] = val

        return z_out.reshape(grid_x.shape)

    # -------------------------------------------------------------------------
    # ESTATISTICAS E METRICAS DO TERRENO
    # -------------------------------------------------------------------------
    def compute_statistics(self) -> TerrainStatistics:
        """Calcula parametros de superficie do MDT (areas 2D e 3D, cotas e declividade media)."""
        if len(self.vertices_xyz) == 0 or len(self.triangles) == 0:
            return TerrainStatistics(
                min_elevation=0.0,
                max_elevation=0.0,
                mean_elevation=0.0,
                area_2d_m2=0.0,
                area_3d_m2=0.0,
                num_triangles=0,
                num_vertices=len(self.vertices_xyz),
                mean_slope_degrees=0.0,
            )

        z_vals = self.vertices_xyz[:, 2]
        min_z = float(np.min(z_vals))
        max_z = float(np.max(z_vals))
        mean_z = float(np.mean(z_vals))

        total_area_2d = 0.0
        total_area_3d = 0.0
        weighted_slopes = 0.0

        for tri in self.triangles:
            p0 = self.vertices_xyz[tri[0]]
            p1 = self.vertices_xyz[tri[1]]
            p2 = self.vertices_xyz[tri[2]]

            # Area 2D do triangulo
            area_2d = 0.5 * abs(
                (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1])
            )
            total_area_2d += area_2d

            # Area 3D do triangulo (magnitude do produto vetorial dos vetores 3D v01 x v02)
            v01 = p1 - p0
            v02 = p2 - p0
            cross_prod = np.cross(v01, v02)
            area_3d = 0.5 * float(np.linalg.norm(cross_prod))
            total_area_3d += area_3d

            # Declividade da face do triangulo em graus
            # Vetor normal ao plano do triangulo: N = (Nx, Ny, Nz)
            norm_mag = np.linalg.norm(cross_prod)
            if norm_mag > 1e-9:
                nz = abs(cross_prod[2]) / norm_mag
                slope_rad = math.acos(min(1.0, max(0.0, nz)))
                slope_deg = math.degrees(slope_rad)
            else:
                slope_deg = 0.0

            weighted_slopes += slope_deg * area_3d

        mean_slope = (weighted_slopes / total_area_3d) if total_area_3d > 1e-9 else 0.0

        return TerrainStatistics(
            min_elevation=min_z,
            max_elevation=max_z,
            mean_elevation=mean_z,
            area_2d_m2=total_area_2d,
            area_3d_m2=total_area_3d,
            num_triangles=len(self.triangles),
            num_vertices=len(self.vertices_xyz),
            mean_slope_degrees=mean_slope,
        )

    # -------------------------------------------------------------------------
    # EXTRACAO E SUAVIZACAO DE CURVAS DE NIVEL (MARCHING TRIANGLES)
    # -------------------------------------------------------------------------
    def generate_contours(
        self,
        interval: float = 1.0,
        index_interval: float | None = None,
        min_elevation: float | None = None,
        max_elevation: float | None = None,
        smooth: bool = True,
        smooth_iterations: int = 2,
    ) -> list[ContourLine]:
        """Extrai curvas de nivel do MDT utilizando algoritmo de marching triangles.

        Parameters:
            interval: Equidistancia vertical para curvas intermediarias (m).
            index_interval: Equidistancia vertical para curvas mestras (m). Se None, usa 5 * interval.
            min_elevation: Cota minima para geracao. Se None, usa o menor Z do terreno.
            max_elevation: Cota maxima para geracao. Se None, usa o maior Z do terreno.
            smooth: Se True, aplica suavizacao vetorial de Chaikin nas curvas.
            smooth_iterations: Quantidade de refinamentos de Chaikin.

        Returns:
            Lista de ContourLine com cotas e geometrias ordenadas e classificadas.
        """
        if len(self.triangles) == 0:
            return []

        z_all = self.vertices_xyz[:, 2]
        z_min = float(np.min(z_all)) if min_elevation is None else min_elevation
        z_max = float(np.max(z_all)) if max_elevation is None else max_elevation

        if interval <= 0.0:
            raise ValueError(f"O intervalo de curvas de nivel deve ser maior que zero (recebido {interval}).")

        idx_interval = index_interval if (index_interval is not None and index_interval > 0.0) else (interval * 5.0)

        # Determina os niveis exatos de curvas de nivel
        start_level = math.ceil(z_min / interval) * interval
        end_level = math.floor(z_max / interval) * interval

        levels: list[float] = []
        curr = start_level
        while curr <= end_level + 1e-4:
            levels.append(round(curr, 4))
            curr += interval

        contours: list[ContourLine] = []

        for z_level in levels:
            segments = self._extract_segments_at_level(z_level)
            if not segments:
                continue

            # Encadeia os segmentos desordenados em polilinhas continuas
            polylines = self._chain_segments(segments)

            # Classifica se e curva mestra
            rem = abs(round(z_level % idx_interval, 4))
            is_index = math.isclose(rem, 0.0, abs_tol=1e-3) or math.isclose(rem, idx_interval, abs_tol=1e-3)

            for poly in polylines:
                if len(poly) < 2:
                    continue

                is_closed = math.hypot(poly[0][0] - poly[-1][0], poly[0][1] - poly[-1][1]) < 1e-3

                if smooth and len(poly) >= 3:
                    smoothed_pts = self._smooth_chaikin(poly, iterations=smooth_iterations, is_closed=is_closed)
                else:
                    smoothed_pts = poly

                contours.append(
                    ContourLine(
                        elevation=z_level,
                        points=smoothed_pts,
                        is_index=is_index,
                        is_closed=is_closed,
                    )
                )

        return contours

    def _extract_segments_at_level(self, z_level: float) -> list[tuple[tuple[float, float, float], tuple[float, float, float]]]:
        """Extrai todos os segmentos de intersecao no nivel z_level sobre os triangulos do MDT."""
        segments = []

        for tri in self.triangles:
            v0 = self.vertices_xyz[tri[0]]
            v1 = self.vertices_xyz[tri[1]]
            v2 = self.vertices_xyz[tri[2]]

            z0, z1, z2 = v0[2], v1[2], v2[2]

            min_z = min(z0, z1, z2)
            max_z = max(z0, z1, z2)

            if z_level < min_z or z_level > max_z:
                continue

            # Verifica intersecao nas 3 arestas: (v0-v1), (v1-v2), (v2-v0)
            pts_intersect: list[tuple[float, float, float]] = []

            for p_a, p_b in ((v0, v1), (v1, v2), (v2, v0)):
                za, zb = p_a[2], p_b[2]
                if abs(za - zb) < 1e-9:
                    # Aresta horizontal no mesmo nivel
                    if math.isclose(za, z_level, abs_tol=1e-5):
                        pts_intersect.append((p_a[0], p_a[1], z_level))
                        pts_intersect.append((p_b[0], p_b[1], z_level))
                    continue

                if (za <= z_level <= zb) or (zb <= z_level <= za):
                    t = (z_level - za) / (zb - za)
                    ix = p_a[0] + t * (p_b[0] - p_a[0])
                    iy = p_a[1] + t * (p_b[1] - p_a[1])
                    pts_intersect.append((ix, iy, z_level))

            # Elimina intersecoes redundantes na mesma aresta/vertice
            unique_pts: list[tuple[float, float, float]] = []
            for pt in pts_intersect:
                if not any(math.hypot(pt[0] - u[0], pt[1] - u[1]) < 1e-4 for u in unique_pts):
                    unique_pts.append(pt)

            if len(unique_pts) == 2:
                segments.append((unique_pts[0], unique_pts[1]))

        return segments

    @staticmethod
    def _chain_segments(
        segments: list[tuple[tuple[float, float, float], tuple[float, float, float]]],
        tolerance: float = 1e-3,
    ) -> list[list[tuple[float, float, float]]]:
        """Encadeia segmentos de reta soltos em polilinhas continuas."""
        if not segments:
            return []

        # Tabela de adjacencia com chave baseada em coordenadas quantizadas
        def _pt_key(pt: tuple[float, float, float]) -> tuple[int, int]:
            return (int(round(pt[0] / tolerance)), int(round(pt[1] / tolerance)))

        adj: dict[tuple[int, int], list[tuple[tuple[float, float, float], int]]] = defaultdict(list)
        edges = []

        for e_idx, (p1, p2) in enumerate(segments):
            edges.append((p1, p2))
            k1 = _pt_key(p1)
            k2 = _pt_key(p2)
            adj[k1].append((p2, e_idx))
            adj[k2].append((p1, e_idx))

        used_edges = set()
        polylines: list[list[tuple[float, float, float]]] = []

        # 1. Primeiro encadeia a partir de pontas soltas (grau 1 - polilinhas abertas)
        endpoint_keys = [k for k, neighbors in adj.items() if len(neighbors) == 1]

        for start_k in endpoint_keys:
            if not adj[start_k]:
                continue
            for next_pt, e_idx in adj[start_k]:
                if e_idx in used_edges:
                    continue

                used_edges.add(e_idx)
                # Reconstrói a ponta inicial exata do segmento
                p1, p2 = edges[e_idx]
                curr_pt = next_pt
                poly = [p1 if _pt_key(p2) == _pt_key(next_pt) else p2, curr_pt]

                while True:
                    curr_k = _pt_key(curr_pt)
                    found_next = False
                    for n_pt, n_idx in adj[curr_k]:
                        if n_idx not in used_edges:
                            used_edges.add(n_idx)
                            poly.append(n_pt)
                            curr_pt = n_pt
                            found_next = True
                            break
                    if not found_next:
                        break

                if len(poly) >= 2:
                    polylines.append(poly)

        # 2. Encadeia curvas fechadas restantes (aneis fechados no meio do terreno)
        for e_idx, (p1, p2) in enumerate(edges):
            if e_idx in used_edges:
                continue

            used_edges.add(e_idx)
            poly = [p1, p2]
            curr_pt = p2

            while True:
                curr_k = _pt_key(curr_pt)
                found_next = False
                for n_pt, n_idx in adj[curr_k]:
                    if n_idx not in used_edges:
                        used_edges.add(n_idx)
                        poly.append(n_pt)
                        curr_pt = n_pt
                        found_next = True
                        break
                if not found_next:
                    break

            if len(poly) >= 2:
                polylines.append(poly)

        return polylines

    @staticmethod
    def _smooth_chaikin(
        points: list[tuple[float, float, float]],
        iterations: int = 2,
        is_closed: bool = False,
    ) -> list[tuple[float, float, float]]:
        """Aplica o algoritmo de Chaikin para suavizacao de curvas com preservacao de Z."""
        if len(points) < 3:
            return points

        z = points[0][2]
        current = [(p[0], p[1]) for p in points]

        for _ in range(iterations):
            new_pts = []
            n = len(current)

            if is_closed:
                for i in range(n - 1):
                    p0 = current[i]
                    p1 = current[i + 1]
                    q = (0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1])
                    r = (0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1])
                    new_pts.extend([q, r])
                new_pts.append(new_pts[0])  # Fecha o anel
            else:
                new_pts.append(current[0])  # Mantem a ponta aberta original
                for i in range(n - 1):
                    p0 = current[i]
                    p1 = current[i + 1]
                    q = (0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1])
                    r = (0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1])
                    new_pts.extend([q, r])
                new_pts.append(current[-1])  # Mantem o fim original

            current = new_pts

        return [(p[0], p[1], z) for p in current]

    # -------------------------------------------------------------------------
    # EXPORTACAO PARA CAD DXF (CURVAS DE NIVEL E MALHA DE TRIANGULOS 3DFACE)
    # -------------------------------------------------------------------------
    def export_dxf(
        self,
        filepath: str | Path,
        contours: list[ContourLine] | None = None,
        options: DtmDxfExportOptions | None = None,
    ) -> None:
        """Exporta o MDT e as curvas de nivel para arquivo CAD DXF com camadas padronizadas.

        Camadas:
          - CURVAS_MESTRAS: Curvas mestras (LWPOLYLINE com elevacao).
          - CURVAS_INTERMEDIARIAS: Curvas intermediarias.
          - MDT_TRIANGULOS: Faces 3D da malha do terreno (3DFACE).
          - CURVAS_TEXTOS: Rotulos de cota ao longo das curvas mestras.
        """
        opts = options or DtmDxfExportOptions()
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)

        doc = ezdxf.new(opts.dxf_version)
        msp = doc.modelspace()

        # Configura as camadas tecnicas
        layers_spec = {
            "CURVAS_MESTRAS": opts.color_index_contours,
            "CURVAS_INTERMEDIARIAS": opts.color_intermediate_contours,
            "MDT_TRIANGULOS": opts.color_triangles,
            "CURVAS_TEXTOS": opts.color_labels,
        }
        for lay_name, color in layers_spec.items():
            if lay_name not in doc.layers:
                doc.layers.add(name=lay_name, color=color)

        # 1. Exporta faces tridimensionais (3DFACE) do MDT
        if opts.export_triangles and len(self.triangles) > 0:
            for tri in self.triangles:
                p0 = tuple(self.vertices_xyz[tri[0]])
                p1 = tuple(self.vertices_xyz[tri[1]])
                p2 = tuple(self.vertices_xyz[tri[2]])
                # Adiciona face 3D
                msp.add_3dface([p0, p1, p2, p2], dxfattribs={"layer": "MDT_TRIANGULOS"})

        # 2. Exporta Curvas de Nivel
        contour_list = contours if contours is not None else self.generate_contours()

        for c in contour_list:
            if c.is_index and not opts.export_index_contours:
                continue
            if not c.is_index and not opts.export_intermediate_contours:
                continue

            layer_name = "CURVAS_MESTRAS" if c.is_index else "CURVAS_INTERMEDIARIAS"
            pts_2d = [(p[0], p[1]) for p in c.points]

            # Adiciona LWPOLYLINE com elevacao Z definida
            pline = msp.add_lwpolyline(
                pts_2d,
                close=c.is_closed,
                dxfattribs={
                    "layer": layer_name,
                    "elevation": c.elevation,
                },
            )

            # Rotulacao de cota nas curvas mestras
            if c.is_index and opts.export_contour_labels and len(c.points) >= 2:
                self._add_contour_labels(msp, c, opts)

        doc.saveas(str(path))

    @staticmethod
    def _add_contour_labels(msp: Any, contour: ContourLine, opts: DtmDxfExportOptions) -> None:
        """Adiciona rotulos de cota alinhados com o segmento da curva mestra."""
        pts = contour.points
        accum_dist = 0.0
        elev_str = f"{contour.elevation:,.0f}" if contour.elevation.is_integer() else f"{contour.elevation:,.1f}"

        for i in range(len(pts) - 1):
            p1 = pts[i]
            p2 = pts[i + 1]
            dx = p2[0] - p1[0]
            dy = p2[1] - p1[1]
            seg_len = math.hypot(dx, dy)
            accum_dist += seg_len

            if accum_dist >= opts.label_spacing or (i == len(pts) // 2 and accum_dist < opts.label_spacing):
                accum_dist = 0.0
                mid_x = (p1[0] + p2[0]) * 0.5
                mid_y = (p1[1] + p2[1]) * 0.5

                ang_rad = math.atan2(dy, dx)
                ang_deg = math.degrees(ang_rad) % 360.0
                if 90.0 < ang_deg <= 270.0:
                    ang_deg = (ang_deg + 180.0) % 360.0

                txt = msp.add_text(
                    elev_str,
                    dxfattribs={
                        "layer": "CURVAS_TEXTOS",
                        "height": opts.text_height_labels,
                        "rotation": ang_deg,
                    },
                )
                txt.set_placement((mid_x, mid_y), align=TextEntityAlignment.MIDDLE_CENTER)
