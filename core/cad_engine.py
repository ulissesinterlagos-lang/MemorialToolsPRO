"""Motor de comandos do sistema CAD (core/cad_engine.py).

Implementa a maquina de estados de comandos, prompts, aliases, parser de coordenadas
(absolutas, relativas @dx,dy, polares @dist<angulo, absolutas forcadas #x,y, distancia direta),
suporte a comandos por codigo ou script via run(texto), e ferramentas fundamentais:
- LINE (encadeada, Desfazer [U], Fechar [C])
- POINT
- CIRCLE (Centro+Raio, Centro+Diametro, 2P, 3P)
- POLYLINE / PLINE (encadeada, Desfazer [U], Fechar [C])
- RECTANGLE / RECTANG (dois cantos opostos)
- ERASE (por ID, ALL, LAST)
- MOVE, COPY, ROTATE, SCALE
- UNDO / REDO

Totalmente desacoplado de interfaces graficas (puro Python), permitindo automacao
e execucao sem janelas.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from core.cad_edit import copy_entities, move_entities, rotate_entities
from core.cad_model import (
    CadEntity,
    CircleEntity,
    Drawing,
    LineEntity,
    PointEntity,
    PolylineEntity,
)


# =============================================================================
# PARSER DE COORDENADAS E ENTRADA CAD
# =============================================================================

@dataclass
class ParsedCoordinate:
    """Resultado da interpretacao de uma expressao de coordenada."""
    x: float
    y: float
    z: float = 0.0
    is_relative: bool = False
    is_polar: bool = False


def parse_coordinate_string(
    text: str,
    last_point: tuple[float, float, float] | None = None,
    current_direction_rad: float | None = None,
) -> tuple[float, float, float] | None:
    """Interpreta expressoes de coordenadas padrao CAD.

    Formatos suportados:
    - Absoluta: "10,20" ou "10,20,5"
    - Absoluta forcada: "#10,20" ou "#10,20,5"
    - Relativa cartesiana: "@10,20" ou "@10,20,5"
    - Relativa polar: "@10<45" (distancia 10 em angulo de 45 graus)
    - Distancia direta: "25.5" (usa current_direction_rad se disponivel, senao angulo 0)
    """
    s = text.strip()
    if not s:
        return None

    ref_x = last_point[0] if last_point else 0.0
    ref_y = last_point[1] if last_point else 0.0
    ref_z = last_point[2] if (last_point and len(last_point) > 2) else 0.0

    # 1. Absoluta forcada (#x,y)
    if s.startswith("#"):
        parts = s[1:].split(",")
        try:
            x = float(parts[0].strip())
            y = float(parts[1].strip())
            z = float(parts[2].strip()) if len(parts) > 2 else 0.0
            return (x, y, z)
        except (ValueError, IndexError):
            return None

    # 2. Polar relativa (@dist<angulo)
    if "<" in s:
        s_clean = s[1:] if s.startswith("@") else s
        parts = s_clean.split("<")
        if len(parts) == 2:
            try:
                dist = float(parts[0].strip())
                ang_deg = float(parts[1].strip())
                ang_rad = math.radians(ang_deg)
                dx = dist * math.cos(ang_rad)
                dy = dist * math.sin(ang_rad)
                return (ref_x + dx, ref_y + dy, ref_z)
            except ValueError:
                return None

    # 3. Relativa cartesiana (@dx,dy)
    if s.startswith("@"):
        parts = s[1:].split(",")
        try:
            dx = float(parts[0].strip())
            dy = float(parts[1].strip())
            dz = float(parts[2].strip()) if len(parts) > 2 else 0.0
            return (ref_x + dx, ref_y + dy, ref_z + dz)
        except (ValueError, IndexError):
            return None

    # 4. Cartesiana absoluta simples (x,y)
    if "," in s:
        parts = s.split(",")
        try:
            x = float(parts[0].strip())
            y = float(parts[1].strip())
            z = float(parts[2].strip()) if len(parts) > 2 else 0.0
            return (x, y, z)
        except (ValueError, IndexError):
            return None

    # 5. Distancia direta (escalar unico)
    try:
        dist = float(s)
        ang = current_direction_rad if current_direction_rad is not None else 0.0
        dx = dist * math.cos(ang)
        dy = dist * math.sin(ang)
        return (ref_x + dx, ref_y + dy, ref_z)
    except ValueError:
        return None


# =============================================================================
# COMANDOS INTERATIVOS CAD
# =============================================================================

class CadCommand:
    """Classe base para comandos com maquina de estados e prompts."""

    def __init__(self, engine: CadEngine) -> None:
        self.engine = engine
        self.drawing = engine.drawing
        self.prompt = ""
        self.is_finished = False

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        """Ponto base de referencia para elastico (rubber band) no viewport."""
        return None

    @property
    def preview_type(self) -> str:
        """Tipo de elastico para renderizacao no viewport (LINE, CIRCLE, RECTANGLE)."""
        return "LINE"

    def start(self) -> str:
        """Inicia o comando e devolve o primeiro prompt."""
        raise NotImplementedError

    def feed(self, user_input: str) -> str:
        """Recebe entrada do usuario (texto digitado, coordenada ou Enter)."""
        raise NotImplementedError

    def cancel(self) -> str:
        """Cancela operacao via tecla ESC."""
        self.is_finished = True
        return "Comando cancelado."


class LineCommand(CadCommand):
    """Comando LINE (cria segmentos encadeados com opcoes Desfazer e Fechar)."""

    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.start_point: tuple[float, float, float] | None = None
        self.current_point: tuple[float, float, float] | None = None
        self.created_segments: list[LineEntity] = []

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        return self.current_point

    @property
    def preview_type(self) -> str:
        return "LINE"

    def start(self) -> str:
        self.prompt = "LINE Especifique o primeiro ponto:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()

        # Enter vazio finaliza a linha
        if not s:
            self.is_finished = True
            return "LINE finalizado."

        # Estado 1: Aguardando primeiro ponto
        if self.start_point is None:
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Ponto inicial inválido. Tente novamente:"
            self.start_point = pt
            self.current_point = pt
            self.engine.last_point = pt
            self.prompt = "Próximo ponto ou [Desfazer]:"
            return self.prompt

        # Estado 2: Aguardando proximos pontos
        s_upper = s.upper()

        # Opcao Desfazer (U)
        if s_upper in ("U", "DESFAZER", "UNDO"):
            if self.created_segments:
                last_seg = self.created_segments.pop()
                self.drawing.remove_entity(last_seg.entity_id, record_undo=False)
                # Recua o ponto corrente
                if self.created_segments:
                    self.current_point = self.created_segments[-1].end
                else:
                    self.current_point = self.start_point
                self.engine.last_point = self.current_point
                return f"Segmento desfeito. {self.prompt}"
            else:
                return f"Nenhum segmento para desfazer nesta linha. {self.prompt}"

        # Opcao Fechar (C / CLOSE / FECHAR)
        if s_upper in ("C", "CLOSE", "FECHAR", "F"):
            if len(self.created_segments) >= 2 and self.start_point is not None:
                seg_close = LineEntity(
                    entity_id=self.drawing.generate_id("LINE"),
                    layer=self.drawing.active_layer,
                    start=self.current_point,  # type: ignore[arg-type]
                    end=self.start_point,
                )
                self.drawing.add_entity(seg_close, record_undo=False)
                self.created_segments.append(seg_close)
                self.engine.last_point = self.start_point
                self.is_finished = True
                return "LINE fechado e finalizado."
            else:
                return "Requer pelo menos 2 segmentos para fechar. Próximo ponto:"

        # Nova coordenada do segmento
        next_pt = parse_coordinate_string(s, last_point=self.current_point)
        if next_pt is None:
            return f"Entrada inválida. {self.prompt}"

        # Se for o primeiro segmento deste comando, cria o ponto de restauração de undo
        if not self.created_segments:
            self.drawing.push_undo_state()

        seg = LineEntity(
            entity_id=self.drawing.generate_id("LINE"),
            layer=self.drawing.active_layer,
            start=self.current_point,  # type: ignore[arg-type]
            end=next_pt,
        )
        self.drawing.add_entity(seg, record_undo=False)
        self.created_segments.append(seg)

        self.current_point = next_pt
        self.engine.last_point = next_pt

        close_opt = "/Fechar" if len(self.created_segments) >= 2 else ""
        self.prompt = f"Próximo ponto ou [Desfazer{close_opt}]:"
        return self.prompt


class PolylineCommand(CadCommand):
    """Comando POLYLINE / PLINE (cria polilinha continua com vertices e fechamento)."""

    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.vertices: list[tuple[float, float, float]] = []

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        return self.vertices[-1] if self.vertices else None

    @property
    def preview_type(self) -> str:
        return "LINE"

    def start(self) -> str:
        self.prompt = "PLINE Especifique o ponto inicial:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()

        # Enter sem texto finaliza a polilinha aberta
        if not s:
            if len(self.vertices) >= 2:
                self._commit_polyline(is_closed=False)
                self.is_finished = True
                return "PLINE finalizado com sucesso."
            else:
                self.is_finished = True
                return "PLINE cancelado (menos de 2 vértices)."

        # Estado 1: Primeiro vertice
        if not self.vertices:
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Ponto inicial inválido. Tente novamente:"
            self.vertices.append(pt)
            self.engine.last_point = pt
            self.prompt = "Próximo ponto:"
            return self.prompt

        s_upper = s.upper()

        # Opcao Desfazer (U)
        if s_upper in ("U", "DESFAZER", "UNDO"):
            if len(self.vertices) > 1:
                self.vertices.pop()
                self.engine.last_point = self.vertices[-1]
                return f"Último vértice desfeito. {self.prompt}"
            elif len(self.vertices) == 1:
                self.vertices.clear()
                self.prompt = "PLINE Especifique o ponto inicial:"
                return self.prompt

        # Opcao Fechar (C)
        if s_upper in ("C", "CLOSE", "FECHAR", "F"):
            if len(self.vertices) >= 3:
                self._commit_polyline(is_closed=True)
                self.is_finished = True
                return "PLINE fechada e finalizada."
            else:
                return "Requer pelo menos 3 vértices para fechar polilinha. Próximo ponto:"

        # Adiciona proximo vertice
        next_pt = parse_coordinate_string(s, last_point=self.vertices[-1])
        if next_pt is None:
            return f"Coordenada inválida. {self.prompt}"

        self.vertices.append(next_pt)
        self.engine.last_point = next_pt

        close_opt = "/Fechar" if len(self.vertices) >= 2 else ""
        self.prompt = f"Próximo ponto ou [Desfazer{close_opt}]:"
        return self.prompt

    def _commit_polyline(self, is_closed: bool) -> None:
        poly = PolylineEntity(
            entity_id=self.drawing.generate_id("PLINE"),
            layer=self.drawing.active_layer,
            vertices=list(self.vertices),
            is_closed=is_closed,
        )
        self.drawing.add_entity(poly, record_undo=True)


class RectangleCommand(CadCommand):
    """Comando RECTANGLE / RECTANG (cria retângulo por dois cantos opostos)."""

    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.corner1: tuple[float, float, float] | None = None

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        return self.corner1

    @property
    def preview_type(self) -> str:
        return "RECTANGLE"

    def start(self) -> str:
        self.prompt = "RECTANGLE Especifique o primeiro canto:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "RECTANGLE cancelado."

        if self.corner1 is None:
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Primeiro canto inválido. Tente novamente:"
            self.corner1 = pt
            self.engine.last_point = pt
            self.prompt = "Especifique o canto oposto:"
            return self.prompt

        pt2 = parse_coordinate_string(s, last_point=self.corner1)
        if pt2 is None:
            return "Canto oposto inválido. Tente novamente:"

        x1, y1, z1 = self.corner1
        x2, y2, z2 = pt2

        vertices = [
            (x1, y1, z1),
            (x2, y1, z1),
            (x2, y2, z1),
            (x1, y2, z1),
        ]

        poly = PolylineEntity(
            entity_id=self.drawing.generate_id("RECT"),
            layer=self.drawing.active_layer,
            vertices=vertices,
            is_closed=True,
        )
        self.drawing.add_entity(poly, record_undo=True)
        self.engine.last_point = pt2
        self.is_finished = True
        return f"Retângulo criado de ({x1:.2f},{y1:.2f}) até ({x2:.2f},{y2:.2f})."


class PointCommand(CadCommand):
    """Comando POINT (cria ponto isolado)."""

    def start(self) -> str:
        self.prompt = "POINT Especifique um ponto:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "POINT finalizado."

        pt = parse_coordinate_string(s, last_point=self.engine.last_point)
        if pt is None:
            return "Ponto inválido. Tente novamente:"

        pt_ent = PointEntity(
            entity_id=self.drawing.generate_id("PT"),
            layer=self.drawing.active_layer,
            x=pt[0],
            y=pt[1],
            z=pt[2],
        )
        self.drawing.add_entity(pt_ent, record_undo=True)
        self.engine.last_point = pt
        self.is_finished = True
        return f"Ponto criado em ({pt[0]:.3f}, {pt[1]:.3f}, {pt[2]:.3f})."


class CircleCommand(CadCommand):
    """Comando CIRCLE com suporte a Centro+Raio, Centro+Diametro, 2P e 3P."""

    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.mode = "DEFAULT"  # DEFAULT, 2P, 3P
        self.center: tuple[float, float, float] | None = None
        self.awaiting_diameter = False
        self.points_collected: list[tuple[float, float, float]] = []

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        if self.mode == "DEFAULT" and self.center is not None:
            return self.center
        if self.mode == "2P" and len(self.points_collected) == 1:
            return self.points_collected[0]
        return None

    @property
    def preview_type(self) -> str:
        if self.mode == "2P":
            return "LINE"
        return "CIRCLE"

    def start(self) -> str:
        self.prompt = "CIRCLE Especifique o ponto central ou [2P/3P]:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "CIRCLE cancelado."

        s_upper = s.upper()

        # 1. Modo 2P
        if self.mode == "2P":
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Ponto inválido. Tente novamente:"
            self.points_collected.append(pt)
            self.engine.last_point = pt
            if len(self.points_collected) == 1:
                self.prompt = "Segundo ponto no diâmetro:"
                return self.prompt
            elif len(self.points_collected) == 2:
                p1, p2 = self.points_collected[0], self.points_collected[1]
                diam = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                if diam < 1e-9:
                    self.is_finished = True
                    return "Diâmetro nulo. Círculo cancelado."
                cx = (p1[0] + p2[0]) * 0.5
                cy = (p1[1] + p2[1]) * 0.5
                r = diam * 0.5
                circ = CircleEntity(
                    entity_id=self.drawing.generate_id("CIRC"),
                    layer=self.drawing.active_layer,
                    center=(cx, cy, p1[2]),
                    radius=r,
                )
                self.drawing.add_entity(circ, record_undo=True)
                self.is_finished = True
                return f"Círculo 2P criado (Raio: {r:.3f})."

        # 2. Modo 3P
        if self.mode == "3P":
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Ponto inválido. Tente novamente:"
            self.points_collected.append(pt)
            self.engine.last_point = pt
            if len(self.points_collected) == 1:
                self.prompt = "Segundo ponto no círculo:"
                return self.prompt
            elif len(self.points_collected) == 2:
                self.prompt = "Terceiro ponto no círculo:"
                return self.prompt
            elif len(self.points_collected) == 3:
                p1, p2, p3 = self.points_collected
                d = 2 * (p1[0] * (p2[1] - p3[1]) + p2[0] * (p3[1] - p1[1]) + p3[0] * (p1[1] - p2[1]))
                if abs(d) < 1e-9:
                    self.is_finished = True
                    return "Pontos colineares. Não é possível traçar círculo 3P."

                ux = (
                    (p1[0] ** 2 + p1[1] ** 2) * (p2[1] - p3[1]) +
                    (p2[0] ** 2 + p2[1] ** 2) * (p3[1] - p1[1]) +
                    (p3[0] ** 2 + p3[1] ** 2) * (p1[1] - p2[1])
                ) / d
                uy = (
                    (p1[0] ** 2 + p1[1] ** 2) * (p3[0] - p2[0]) +
                    (p2[0] ** 2 + p2[1] ** 2) * (p1[0] - p3[0]) +
                    (p3[0] ** 2 + p3[1] ** 2) * (p2[0] - p1[0])
                ) / d
                r = math.hypot(p1[0] - ux, p1[1] - uy)

                circ = CircleEntity(
                    entity_id=self.drawing.generate_id("CIRC"),
                    layer=self.drawing.active_layer,
                    center=(ux, uy, p1[2]),
                    radius=r,
                )
                self.drawing.add_entity(circ, record_undo=True)
                self.is_finished = True
                return f"Círculo 3P criado (Centro: {ux:.2f},{uy:.2f} Raio: {r:.2f})."

        # 3. Modo Padrao
        if self.center is None:
            if s_upper == "2P":
                self.mode = "2P"
                self.prompt = "Primeiro ponto no diâmetro:"
                return self.prompt
            elif s_upper == "3P":
                self.mode = "3P"
                self.prompt = "Primeiro ponto no círculo:"
                return self.prompt

            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Centro inválido. Tente novamente [ou 2P/3P]:"
            self.center = pt
            self.engine.last_point = pt
            self.prompt = "Especifique o raio ou [Diâmetro]:"
            return self.prompt

        # 4. Aguardando Diametro (D) ou Raio
        if self.awaiting_diameter:
            try:
                diam = float(s)
                r = abs(diam) * 0.5
            except ValueError:
                pt_edge = parse_coordinate_string(s, last_point=self.center)
                if pt_edge is None:
                    return "Diâmetro inválido. Tente novamente:"
                r = math.hypot(pt_edge[0] - self.center[0], pt_edge[1] - self.center[1]) * 0.5

            circ = CircleEntity(
                entity_id=self.drawing.generate_id("CIRC"),
                layer=self.drawing.active_layer,
                center=self.center,
                radius=r,
            )
            self.drawing.add_entity(circ, record_undo=True)
            self.is_finished = True
            return f"Círculo criado com diâmetro {r * 2:.3f}."

        if s_upper in ("D", "DIAMETRO", "DIAMETER"):
            self.awaiting_diameter = True
            self.prompt = "Especifique o diâmetro do círculo:"
            return self.prompt

        try:
            r = abs(float(s))
        except ValueError:
            pt_edge = parse_coordinate_string(s, last_point=self.center)
            if pt_edge is None:
                return "Raio inválido. Tente novamente [ou Diâmetro]:"
            r = math.hypot(pt_edge[0] - self.center[0], pt_edge[1] - self.center[1])

        if r < 1e-9:
            return "O raio deve ser maior que zero:"

        circ = CircleEntity(
            entity_id=self.drawing.generate_id("CIRC"),
            layer=self.drawing.active_layer,
            center=self.center,
            radius=r,
        )
        self.drawing.add_entity(circ, record_undo=True)
        self.is_finished = True
        return f"Círculo criado com raio {r:.3f}."


class EraseCommand(CadCommand):
    """Comando ERASE (apaga entidades por ID, 'ALL', 'LAST' ou ponto)."""

    def start(self) -> str:
        self.prompt = "ERASE Selecione objetos para apagar [ALL/LAST/ID]:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "ERASE finalizado."

        s_upper = s.upper()

        if s_upper in ("ALL", "TUDO", "*"):
            count = len(self.drawing.entities)
            self.drawing.clear(record_undo=True)
            self.is_finished = True
            return f"{count} objeto(s) apagado(s)."

        if s_upper in ("L", "LAST", "ULTIMO", "ÚLTIMO"):
            if self.drawing.entities:
                last_ent = self.drawing.entities[-1]
                self.drawing.remove_entity(last_ent.entity_id, record_undo=True)
                self.is_finished = True
                return f"Objeto {last_ent.entity_id} apagado."
            self.is_finished = True
            return "Nenhum objeto no desenho para apagar."

        ent = self.drawing.get_entity_by_id(s)
        if ent:
            self.drawing.remove_entity(ent.entity_id, record_undo=True)
            self.is_finished = True
            return f"Objeto {ent.entity_id} apagado."

        pt = parse_coordinate_string(s)
        if pt:
            closest = None
            closest_dist = float("inf")
            for e in self.drawing.entities:
                bb = e.get_bounding_box()
                if bb:
                    cx = (bb[0] + bb[2]) * 0.5
                    cy = (bb[1] + bb[3]) * 0.5
                    d = math.hypot(cx - pt[0], cy - pt[1])
                    if d < closest_dist:
                        closest_dist = d
                        closest = e
            if closest and closest_dist < 50.0:
                self.drawing.remove_entity(closest.entity_id, record_undo=True)
                self.is_finished = True
                return f"Objeto {closest.entity_id} apagado."

        return f"Nenhum objeto encontrado com '{s}'. {self.prompt}"


class MoveCommand(CadCommand):
    """Comando MOVE (Move entidades selecionadas por ponto base e deslocamento)."""

    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.target_ids: list[str] = []
        self.base_point: tuple[float, float, float] | None = None

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        return self.base_point

    @property
    def preview_type(self) -> str:
        return "LINE"

    def start(self) -> str:
        if self.engine.selected_entity_ids:
            self.target_ids = list(self.engine.selected_entity_ids)
            self.prompt = f"MOVE ({len(self.target_ids)} selecionados) Especifique o ponto base:"
        else:
            self.prompt = "MOVE Selecione objetos (informe ID, LAST ou ALL):"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "MOVE cancelado."

        if not self.target_ids:
            s_upper = s.upper()
            if s_upper in ("ALL", "TUDO"):
                self.target_ids = [e.entity_id for e in self.drawing.entities]
            elif s_upper in ("LAST", "L") and self.drawing.entities:
                self.target_ids = [self.drawing.entities[-1].entity_id]
            else:
                ent = self.drawing.get_entity_by_id(s)
                if ent:
                    self.target_ids = [ent.entity_id]

            if not self.target_ids:
                return "Nenhum objeto selecionado. Informe ID, LAST ou ALL:"
            self.prompt = f"MOVE ({len(self.target_ids)} selecionados) Especifique o ponto base:"
            return self.prompt

        if self.base_point is None:
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Ponto base inválido. Tente novamente:"
            self.base_point = pt
            self.engine.last_point = pt
            self.prompt = "Especifique o segundo ponto de deslocamento:"
            return self.prompt

        pt2 = parse_coordinate_string(s, last_point=self.base_point)
        if pt2 is None:
            return "Ponto de deslocamento inválido. Tente novamente:"

        dx = pt2[0] - self.base_point[0]
        dy = pt2[1] - self.base_point[1]

        move_entities(self.drawing, self.target_ids, dx, dy)
        self.engine.last_point = pt2
        self.is_finished = True
        return f"{len(self.target_ids)} objeto(s) movido(s) por ({dx:.2f}, {dy:.2f})."


class CopyCommand(CadCommand):
    """Comando COPY (Copia entidades por ponto base e deslocamento)."""

    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.target_ids: list[str] = []
        self.base_point: tuple[float, float, float] | None = None

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        return self.base_point

    @property
    def preview_type(self) -> str:
        return "LINE"

    def start(self) -> str:
        if self.engine.selected_entity_ids:
            self.target_ids = list(self.engine.selected_entity_ids)
            self.prompt = f"COPY ({len(self.target_ids)} selecionados) Especifique o ponto base:"
        else:
            self.prompt = "COPY Selecione objetos (informe ID, LAST ou ALL):"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "COPY cancelado."

        if not self.target_ids:
            s_upper = s.upper()
            if s_upper in ("ALL", "TUDO"):
                self.target_ids = [e.entity_id for e in self.drawing.entities]
            elif s_upper in ("LAST", "L") and self.drawing.entities:
                self.target_ids = [self.drawing.entities[-1].entity_id]
            else:
                ent = self.drawing.get_entity_by_id(s)
                if ent:
                    self.target_ids = [ent.entity_id]

            if not self.target_ids:
                return "Nenhum objeto selecionado. Informe ID, LAST ou ALL:"
            self.prompt = f"COPY ({len(self.target_ids)} selecionados) Especifique o ponto base:"
            return self.prompt

        if self.base_point is None:
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Ponto base inválido. Tente novamente:"
            self.base_point = pt
            self.engine.last_point = pt
            self.prompt = "Especifique o ponto de destino:"
            return self.prompt

        pt2 = parse_coordinate_string(s, last_point=self.base_point)
        if pt2 is None:
            return "Ponto de destino inválido. Tente novamente:"

        dx = pt2[0] - self.base_point[0]
        dy = pt2[1] - self.base_point[1]

        new_ids = copy_entities(self.drawing, self.target_ids, dx, dy)
        self.engine.last_point = pt2
        self.is_finished = True
        return f"{len(new_ids)} objeto(s) copiado(s) com sucesso."


# =============================================================================
# MOTOR PRINCIPAL (CAD ENGINE)
# =============================================================================

class CadEngine:
    """Motor central de comandos do CAD.

    Executa comandos interativos e por script sem dependencia de GUI.
    """

    ALIASES = {
        "L": "LINE",
        "LINHA": "LINE",
        "PL": "POLYLINE",
        "PLINE": "POLYLINE",
        "POLILINHA": "POLYLINE",
        "POLYLINE": "POLYLINE",
        "REC": "RECTANGLE",
        "RECT": "RECTANGLE",
        "RECTANG": "RECTANGLE",
        "RECTANGLE": "RECTANGLE",
        "RETANGULO": "RECTANGLE",
        "RETÂNGULO": "RECTANGLE",
        "PO": "POINT",
        "P": "POINT",
        "PONTO": "POINT",
        "POINT": "POINT",
        "C": "CIRCLE",
        "CIRCULO": "CIRCLE",
        "CÍRCULO": "CIRCLE",
        "CIRCLE": "CIRCLE",
        "E": "ERASE",
        "APAGAR": "ERASE",
        "ERASE": "ERASE",
        "M": "MOVE",
        "MOVER": "MOVE",
        "MOVE": "MOVE",
        "CO": "COPY",
        "CP": "COPY",
        "COPIAR": "COPY",
        "COPY": "COPY",
        "U": "UNDO",
        "DESFAZER": "UNDO",
        "UNDO": "UNDO",
        "REDO": "REDO",
        "REFAZER": "REDO",
    }

    def __init__(self, drawing: Drawing | None = None) -> None:
        self.drawing = drawing or Drawing()
        self.active_command: CadCommand | None = None
        self.prompt: str = "Comando:"
        self.last_point: tuple[float, float, float] | None = None
        self.last_command_name: str = ""
        self.command_history: list[str] = []
        self.history_index: int = -1
        self.selected_entity_ids: set[str] = set()

    def get_previous_history_command(self) -> str:
        """Navega para o comando anterior do historico (Seta Para Cima)."""
        if not self.command_history:
            return ""
        if self.history_index == -1:
            self.history_index = len(self.command_history) - 1
        else:
            self.history_index = max(0, self.history_index - 1)
        return self.command_history[self.history_index]

    def get_next_history_command(self) -> str:
        """Navega para o proximo comando do historico (Seta Para Baixo)."""
        if not self.command_history or self.history_index == -1:
            return ""
        self.history_index += 1
        if self.history_index >= len(self.command_history):
            self.history_index = -1
            return ""
        return self.command_history[self.history_index]

    def feed(self, user_input: str) -> str:
        """Processa uma linha ou token de entrada do usuario."""
        raw_str = user_input.strip()

        # 1. Se houver comando ativo, repassa a entrada para ele
        if self.active_command is not None:
            if raw_str.upper() == "ESC":
                msg = self.active_command.cancel()
                self.active_command = None
                self.prompt = "Comando:"
                return msg

            resp = self.active_command.feed(raw_str)
            if self.active_command.is_finished:
                self.active_command = None
                self.prompt = "Comando:"
            else:
                self.prompt = self.active_command.prompt
            return resp

        # 2. Sem comando ativo: Trata Enter vazio para repetir ultimo comando
        if not raw_str:
            if self.last_command_name:
                return self._start_named_command(self.last_command_name)
            self.prompt = "Comando:"
            return "Nenhum comando anterior para repetir."

        if raw_str.upper() == "ESC":
            self.selected_entity_ids.clear()
            self.prompt = "Comando:"
            return "Seleção limpa."

        # Guarda no historico
        self.command_history.append(raw_str)
        self.history_index = -1

        tokens = raw_str.split(None, 1)
        cmd_name = tokens[0].upper()
        remainder = tokens[1] if len(tokens) > 1 else ""

        canonical = self.ALIASES.get(cmd_name, cmd_name)
        self.last_command_name = canonical

        resp = self._start_named_command(canonical)

        if remainder and self.active_command is not None:
            return self.run(remainder)

        return resp

    def _start_named_command(self, cmd_name: str) -> str:
        """Inicia comando pelo nome padronizado."""
        if cmd_name == "UNDO":
            if self.drawing.undo():
                self.prompt = "Comando:"
                return "Ação desfeita (UNDO)."
            self.prompt = "Comando:"
            return "Nada a desfazer."

        if cmd_name == "REDO":
            if self.drawing.redo():
                self.prompt = "Comando:"
                return "Ação refeita (REDO)."
            self.prompt = "Comando:"
            return "Nada a refazer."

        cmd_map: dict[str, type[CadCommand]] = {
            "LINE": LineCommand,
            "POLYLINE": PolylineCommand,
            "PLINE": PolylineCommand,
            "RECTANGLE": RectangleCommand,
            "POINT": PointCommand,
            "CIRCLE": CircleCommand,
            "ERASE": EraseCommand,
            "MOVE": MoveCommand,
            "COPY": CopyCommand,
        }

        cmd_class = cmd_map.get(cmd_name)
        if cmd_class:
            self.active_command = cmd_class(self)
            self.prompt = self.active_command.start()
            return self.prompt

        self.prompt = "Comando:"
        return f"Comando '{cmd_name}' desconhecido."

    def cancel(self) -> str:
        """Simula o pressionamento da tecla ESC."""
        return self.feed("ESC")

    def run(self, script: str) -> str:
        """Executa uma string contendo comandos e coordenadas sequenciais."""
        tokens: list[str] = []
        for line in script.splitlines():
            line_str = line.strip()
            if not line_str:
                tokens.append("")
                continue

            parts = re.split(r"\s+", line_str)
            tokens.extend([p for p in parts if p])

        last_resp = ""
        for t in tokens:
            last_resp = self.feed(t)

        return last_resp
