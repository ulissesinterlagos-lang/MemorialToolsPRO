"""Comandos topográficos integrados ao motor CAD.

Implementa:
1. VERTICES: Numera e insere textos dos vértices de uma polilinha selecionada na camada VERTICES.
2. DISTAZ: Calcula distância horizontal, azimute e rumo entre dois pontos clicados (utilizando core/geodesy.py).
3. AREA: Calcula área e perímetro de uma polilinha fechada ou pontos informados.
4. POLIGONAL: Cria polilinha e vértices fechados a partir de uma sequência de pontos topográficos.
"""

from __future__ import annotations

from core.cad_engine import CadCommand, CadEngine, parse_coordinate_string
from core.cad_model import PointEntity, PolylineEntity, TextEntity
from core.geodesy import (
    calculate_azimuth,
    calculate_horizontal_distance,
    format_bearing,
    format_dms,
    polygon_area_and_perimeter,
)


class VerticesCommand(CadCommand):
    """Comando VERTICES: numera os vértices de uma polilinha com prefixo e número inicial."""

    def start(self) -> str:
        self.prompt = "VERTICES: Informe prefixo e número inicial (ex: M-01) ou clique na polilinha:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "VERTICES finalizado."

        # Trata entrada como "M-01" ou "M- 01" ou apenas número
        parts = s.split()
        if len(parts) >= 2:
            prefix = parts[0]
            if prefix.endswith("-") and len(parts) > 1 and parts[1].isdigit():
                prefix = f"{prefix}{parts[1]}"
                start_num = int(parts[2]) if len(parts) > 2 else 1
            else:
                try:
                    start_num = int(parts[1])
                except ValueError:
                    start_num = 1
        elif len(parts) == 1:
            if parts[0].isdigit():
                prefix = "M-"
                start_num = int(parts[0])
            else:
                prefix = parts[0]
                if not prefix.endswith("-"):
                    prefix += "-"
                start_num = 1
        else:
            prefix = "M-"
            start_num = 1

        # Seleciona a última polilinha ou polígono criado
        polys = [e for e in self.drawing.entities if isinstance(e, PolylineEntity)]
        if not polys:
            self.is_finished = True
            return "Nenhuma polilinha encontrada no desenho."

        poly = polys[-1]
        self.drawing.push_undo_state()

        # Garante camada VERTICES
        if "VERTICES" not in self.drawing.layers:
            self.drawing.add_layer("VERTICES", color_rgb=(50, 255, 50))

        for i, v in enumerate(poly.vertices):
            # Se o prefixo já continha o número (ex: M-01), extrai prefixo base e numero
            match_p = "".join([c for c in prefix if not c.isdigit() and c != "-"])
            match_n = "".join([c for c in prefix if c.isdigit()])
            if match_n:
                base_num = int(match_n) + i
                base_pfx = prefix.split(match_n)[0]
                code = f"{base_pfx}{base_num:02d}"
            else:
                code = f"{prefix}{start_num + i:02d}"

            txt = TextEntity(
                entity_id=self.drawing.generate_id("TXT"),
                layer="VERTICES",
                text=code,
                position=(v[0] + 1.5, v[1] + 1.5, v[2]),
                height=2.0,
            )
            self.drawing.add_entity(txt, record_undo=False)

        self.is_finished = True
        return f"{len(poly.vertices)} vértices numerados com prefixo '{prefix}'."


class DistAzCommand(CadCommand):
    """Comando DISTAZ: calcula distância e azimute/rumo entre dois pontos."""

    def start(self) -> str:
        self.pts: list[tuple[float, float, float]] = []
        self.prompt = "DISTAZ: Informe o primeiro ponto:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "DISTAZ cancelado."

        pt = parse_coordinate_string(s, last_point=self.engine.last_point)
        if not pt:
            return "Ponto inválido. Tente novamente:"

        self.pts.append(pt)
        self.engine.last_point = pt

        if len(self.pts) == 1:
            self.prompt = "DISTAZ: Informe o segundo ponto:"
            return self.prompt

        elif len(self.pts) == 2:
            p1, p2 = self.pts[0], self.pts[1]
            dist = calculate_horizontal_distance(p1[0], p1[1], p2[0], p2[1])
            az = calculate_azimuth(p1[0], p1[1], p2[0], p2[1])
            bearing = format_bearing(az, 2)
            dms = format_dms(az, 2)

            self.is_finished = True
            return f"Distância: {dist:.3f} m | Azimute: {dms} | Rumo: {bearing} | dE: {p2[0]-p1[0]:.3f}m | dN: {p2[1]-p1[1]:.3f}m"

        self.is_finished = True
        return "DISTAZ finalizado."


class AreaCommand(CadCommand):
    """Comando AREA: calcula área e perímetro de polilinha fechada ou vértices."""

    def start(self) -> str:
        self.pts: list[tuple[float, float, float]] = []
        self.prompt = "AREA: Informe o primeiro vértice ou selecione polilinha:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            if len(self.pts) >= 3:
                coords_2d = [(p[0], p[1]) for p in self.pts]
                area, perim = polygon_area_and_perimeter(coords_2d)
                self.is_finished = True
                return f"Área: {area:,.2f} m² ({area/10000.0:.4f} ha) | Perímetro: {perim:,.2f} m"
            else:
                self.is_finished = True
                return "Área cancelada (menos de 3 vértices)."

        # Tenta selecionar polilinha por ID
        ent = self.drawing.get_entity_by_id(s)
        if isinstance(ent, PolylineEntity):
            coords_2d = [(v[0], v[1]) for v in ent.vertices]
            area, perim = polygon_area_and_perimeter(coords_2d)
            self.is_finished = True
            return f"Área da Polilinha {ent.entity_id}: {area:,.2f} m² ({area/10000.0:.4f} ha) | Perímetro: {perim:,.2f} m"

        pt = parse_coordinate_string(s, last_point=self.engine.last_point)
        if not pt:
            return "Ponto ou polilinha inválida:"

        self.pts.append(pt)
        self.engine.last_point = pt
        self.prompt = "Próximo vértice ou Enter para calcular:"
        return self.prompt


class PoligonalCommand(CadCommand):
    """Comando POLIGONAL: cria poligonal fechada a partir de pontos inseridos."""

    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.vertices: list[tuple[float, float, float]] = []

    def start(self) -> str:
        self.prompt = "POLIGONAL: Informe o primeiro vértice da poligonal:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            if len(self.vertices) >= 3:
                self._commit_poligonal()
                self.is_finished = True
                return f"Poligonal fechada criada com {len(self.vertices)} vértices."
            else:
                self.is_finished = True
                return "Poligonal cancelada (requer pelo menos 3 vértices)."

        pt = parse_coordinate_string(s, last_point=self.engine.last_point)
        if not pt:
            return "Vértice inválido. Tente novamente:"

        self.vertices.append(pt)
        self.engine.last_point = pt
        self.prompt = "Próximo vértice ou Enter para fechar:"
        return self.prompt

    def _commit_poligonal(self) -> None:
        self.drawing.push_undo_state()
        if "PERIMETRO" not in self.drawing.layers:
            self.drawing.add_layer("PERIMETRO", color_rgb=(255, 50, 50))

        poly = PolylineEntity(
            entity_id=self.drawing.generate_id("POLI"),
            layer="PERIMETRO",
            vertices=list(self.vertices),
            is_closed=True,
        )
        self.drawing.add_entity(poly, record_undo=False)

        # Adiciona pontos nos vértices
        for idx, v in enumerate(self.vertices):
            pt_ent = PointEntity(
                entity_id=self.drawing.generate_id("PT"),
                layer="VERTICES",
                x=v[0],
                y=v[1],
                z=v[2],
            )
            self.drawing.add_entity(pt_ent, record_undo=False)
