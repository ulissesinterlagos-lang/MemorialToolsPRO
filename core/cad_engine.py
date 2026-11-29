"""Motor de comandos do sistema CAD (core/cad_engine.py).

Implementa a máquina de estados de comandos, prompts, aliases, parser de coordenadas
e integração com comandos topográficos especializados (LINE, POINT, CIRCLE, POLYLINE,
RECTANGLE, ERASE, MOVE, COPY, UNDO, REDO, VERTICES, DISTAZ, AREA, POLIGONAL).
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
    """Interpreta expressões de coordenadas padrão CAD."""
    s = text.strip()
    if not s:
        return None

    ref_x = last_point[0] if last_point else 0.0
    ref_y = last_point[1] if last_point else 0.0
    ref_z = last_point[2] if (last_point and len(last_point) > 2) else 0.0

    if s.startswith("#"):
        parts = s[1:].split(",")
        try:
            x = float(parts[0].strip())
            y = float(parts[1].strip())
            z = float(parts[2].strip()) if len(parts) > 2 else 0.0
            return (x, y, z)
        except (ValueError, IndexError):
            return None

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

    if s.startswith("@"):
        parts = s[1:].split(",")
        try:
            dx = float(parts[0].strip())
            dy = float(parts[1].strip())
            dz = float(parts[2].strip()) if len(parts) > 2 else 0.0
            return (ref_x + dx, ref_y + dy, ref_z + dz)
        except (ValueError, IndexError):
            return None

    if "," in s:
        parts = s.split(",")
        try:
            x = float(parts[0].strip())
            y = float(parts[1].strip())
            z = float(parts[2].strip()) if len(parts) > 2 else 0.0
            return (x, y, z)
        except (ValueError, IndexError):
            return None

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
    def __init__(self, engine: CadEngine) -> None:
        self.engine = engine
        self.drawing = engine.drawing
        self.prompt = ""
        self.is_finished = False

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        return None

    @property
    def preview_type(self) -> str:
        return "LINE"

    def start(self) -> str:
        raise NotImplementedError

    def feed(self, user_input: str) -> str:
        raise NotImplementedError

    def cancel(self) -> str:
        self.is_finished = True
        return "Comando cancelado."


class LineCommand(CadCommand):
    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.start_point: tuple[float, float, float] | None = None
        self.current_point: tuple[float, float, float] | None = None
        self.created_segments: list[LineEntity] = []

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        return self.current_point

    def start(self) -> str:
        self.prompt = "LINE Especifique o primeiro ponto:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "LINE finalizado."

        if self.start_point is None:
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Ponto inicial inválido:"
            self.start_point = pt
            self.current_point = pt
            self.engine.last_point = pt
            self.prompt = "Próximo ponto ou [Desfazer]:"
            return self.prompt

        s_upper = s.upper()
        if s_upper in ("U", "DESFAZER", "UNDO"):
            if self.created_segments:
                last_seg = self.created_segments.pop()
                self.drawing.remove_entity(last_seg.entity_id, record_undo=False)
                self.current_point = self.created_segments[-1].end if self.created_segments else self.start_point
                self.engine.last_point = self.current_point
                return f"Segmento desfeito. {self.prompt}"
            return f"Nenhum segmento. {self.prompt}"

        if s_upper in ("C", "CLOSE", "FECHAR", "F"):
            if len(self.created_segments) >= 1 and self.start_point is not None:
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
                return "LINE fechado."
            return "Requer pelo menos 1 segmento."

        next_pt = parse_coordinate_string(s, last_point=self.current_point)
        if next_pt is None:
            return f"Entrada inválida. {self.prompt}"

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
        self.prompt = "Próximo ponto ou [Desfazer/Fechar]:"
        return self.prompt


class PolylineCommand(CadCommand):
    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.vertices: list[tuple[float, float, float]] = []

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        return self.vertices[-1] if self.vertices else None

    def start(self) -> str:
        self.prompt = "PLINE Especifique o ponto inicial:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            if len(self.vertices) >= 2:
                self._commit(is_closed=False)
                self.is_finished = True
                return "PLINE finalizado."
            self.is_finished = True
            return "PLINE cancelado."

        if not self.vertices:
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Ponto inicial inválido:"
            self.vertices.append(pt)
            self.engine.last_point = pt
            self.prompt = "Próximo vértice:"
            return self.prompt

        s_upper = s.upper()
        if s_upper in ("U", "DESFAZER", "UNDO"):
            if len(self.vertices) > 1:
                self.vertices.pop()
                self.engine.last_point = self.vertices[-1]
                return f"Vértice desfeito. {self.prompt}"
            self.vertices.clear()
            self.prompt = "PLINE Ponto inicial:"
            return self.prompt

        if s_upper in ("C", "CLOSE", "FECHAR", "F"):
            if len(self.vertices) >= 2:
                self._commit(is_closed=True)
                self.is_finished = True
                return "PLINE fechada."
            return "Requer pelo menos 2 vértices para fechar."

        next_pt = parse_coordinate_string(s, last_point=self.vertices[-1])
        if next_pt is None:
            return f"Coordenada inválida. {self.prompt}"

        self.vertices.append(next_pt)
        self.engine.last_point = next_pt
        self.prompt = "Próximo vértice ou [Desfazer/Fechar]:"
        return self.prompt

    def _commit(self, is_closed: bool) -> None:
        poly = PolylineEntity(
            entity_id=self.drawing.generate_id("PLINE"),
            layer=self.drawing.active_layer,
            vertices=list(self.vertices),
            is_closed=is_closed,
        )
        self.drawing.add_entity(poly, record_undo=True)


class RectangleCommand(CadCommand):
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
                return "Primeiro canto inválido:"
            self.corner1 = pt
            self.engine.last_point = pt
            self.prompt = "Especifique o canto oposto:"
            return self.prompt

        pt2 = parse_coordinate_string(s, last_point=self.corner1)
        if pt2 is None:
            return "Canto oposto inválido:"

        x1, y1, z1 = self.corner1
        x2, y2, z2 = pt2
        vertices = [(x1, y1, z1), (x2, y1, z1), (x2, y2, z1), (x1, y2, z1)]
        poly = PolylineEntity(
            entity_id=self.drawing.generate_id("RECT"),
            layer=self.drawing.active_layer,
            vertices=vertices,
            is_closed=True,
        )
        self.drawing.add_entity(poly, record_undo=True)
        self.engine.last_point = pt2
        self.is_finished = True
        return "Retângulo criado."


class PointCommand(CadCommand):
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
            return "Ponto inválido:"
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
        return "Ponto criado."


class CircleCommand(CadCommand):
    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.center: tuple[float, float, float] | None = None
        self.mode: str = "RADIUS"  # RADIUS, DIAMETER, 2P, 3P
        self.points_3p: list[tuple[float, float, float]] = []
        self.points_2p: list[tuple[float, float, float]] = []

    @property
    def preview_base_point(self) -> tuple[float, float, float] | None:
        return self.center

    @property
    def preview_type(self) -> str:
        return "CIRCLE"

    def start(self) -> str:
        self.prompt = "CIRCLE Especifique o centro (ou [2P/3P]):"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "CIRCLE cancelado."

        s_upper = s.upper()

        if self.center is None and not self.points_2p and not self.points_3p:
            if s_upper == "2P":
                self.mode = "2P"
                self.prompt = "CIRCLE 2P: Especifique o primeiro ponto do diâmetro:"
                return self.prompt
            elif s_upper == "3P":
                self.mode = "3P"
                self.prompt = "CIRCLE 3P: Especifique o primeiro ponto:"
                return self.prompt

            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if pt is None:
                return "Centro inválido:"
            self.center = pt
            self.engine.last_point = pt
            self.prompt = "Especifique o raio (ou [Diâmetro/D]):"
            return self.prompt

        # Modo 2P
        if self.mode == "2P":
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if not pt:
                return "Ponto inválido:"
            self.points_2p.append(pt)
            if len(self.points_2p) == 1:
                self.prompt = "CIRCLE 2P: Especifique o segundo ponto do diâmetro:"
                return self.prompt
            elif len(self.points_2p) == 2:
                p1, p2 = self.points_2p[0], self.points_2p[1]
                cx = (p1[0] + p2[0]) * 0.5
                cy = (p1[1] + p2[1]) * 0.5
                cz = (p1[2] + p2[2]) * 0.5
                r = math.hypot(p2[0] - p1[0], p2[1] - p1[1]) * 0.5
                circ = CircleEntity(
                    entity_id=self.drawing.generate_id("CIRC"),
                    layer=self.drawing.active_layer,
                    center=(cx, cy, cz),
                    radius=r,
                )
                self.drawing.add_entity(circ, record_undo=True)
                self.is_finished = True
                return "Círculo 2P criado."

        # Modo 3P
        if self.mode == "3P":
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if not pt:
                return "Ponto inválido:"
            self.points_3p.append(pt)
            if len(self.points_3p) == 1:
                self.prompt = "CIRCLE 3P: Especifique o segundo ponto:"
                return self.prompt
            elif len(self.points_3p) == 2:
                self.prompt = "CIRCLE 3P: Especifique o terceiro ponto:"
                return self.prompt
            elif len(self.points_3p) == 3:
                p1, p2, p3 = self.points_3p[0], self.points_3p[1], self.points_3p[2]
                ax, ay = p1[0], p1[1]
                bx, by = p2[0], p2[1]
                cx, cy = p3[0], p3[1]
                d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
                if abs(d) < 1e-9:
                    self.is_finished = True
                    return "Pontos colineares. Círculo 3P inválido."
                ux = ((ax*ax + ay*ay) * (by - cy) + (bx*bx + by*by) * (cy - ay) + (cx*cx + cy*cy) * (ay - by)) / d
                uy = ((ax*ax + ay*ay) * (cx - bx) + (bx*bx + by*by) * (ax - cx) + (cx*cx + cy*cy) * (bx - ax)) / d
                r = math.hypot(ax - ux, ay - uy)
                circ = CircleEntity(
                    entity_id=self.drawing.generate_id("CIRC"),
                    layer=self.drawing.active_layer,
                    center=(ux, uy, p1[2]),
                    radius=r,
                )
                self.drawing.add_entity(circ, record_undo=True)
                self.is_finished = True
                return "Círculo 3P criado."

        # Modo normal (Centro + Raio ou Diâmetro)
        if s_upper in ("D", "DIAMETRO", "DIAMETER"):
            self.mode = "DIAMETER"
            self.prompt = "Especifique o diâmetro do círculo:"
            return self.prompt

        try:
            val = float(s)
        except ValueError:
            return "Raio ou diâmetro inválido:"

        r = abs(val * 0.5) if self.mode == "DIAMETER" else abs(val)

        circ = CircleEntity(
            entity_id=self.drawing.generate_id("CIRC"),
            layer=self.drawing.active_layer,
            center=self.center,  # type: ignore[arg-type]
            radius=r,
        )
        self.drawing.add_entity(circ, record_undo=True)
        self.is_finished = True
        return "Círculo criado."


class EraseCommand(CadCommand):
    def start(self) -> str:
        self.prompt = "ERASE Selecione objetos [ALL/LAST]:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "ERASE finalizado."
        s_upper = s.upper()
        if s_upper in ("ALL", "TUDO", "*"):
            self.drawing.clear(record_undo=True)
            self.is_finished = True
            return "Todos os objetos apagados."
        if s_upper in ("LAST", "L") and self.drawing.entities:
            last = self.drawing.entities[-1]
            self.drawing.remove_entity(last.entity_id, record_undo=True)
            self.is_finished = True
            return "Último objeto apagado."
        ent = self.drawing.get_entity_by_id(s)
        if ent:
            self.drawing.remove_entity(ent.entity_id, record_undo=True)
            self.is_finished = True
            return "Objeto apagado."
        self.is_finished = True
        return "Objeto não encontrado."


class MoveCommand(CadCommand):
    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.base_pt: tuple[float, float, float] | None = None

    def start(self) -> str:
        self.prompt = "MOVE Ponto base:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "MOVE cancelado."
        if self.base_pt is None:
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if not pt:
                return "Ponto base inválido:"
            self.base_pt = pt
            self.prompt = "Segundo ponto de deslocamento:"
            return self.prompt

        pt2 = parse_coordinate_string(s, last_point=self.base_pt)
        if not pt2:
            return "Ponto de destino inválido:"
        dx = pt2[0] - self.base_pt[0]
        dy = pt2[1] - self.base_pt[1]
        ids = list(self.engine.selected_entity_ids)
        if ids:
            move_entities(self.drawing, ids, dx, dy)
        self.is_finished = True
        return "Objetos movidos."


class CopyCommand(CadCommand):
    def __init__(self, engine: CadEngine) -> None:
        super().__init__(engine)
        self.base_pt: tuple[float, float, float] | None = None

    def start(self) -> str:
        self.prompt = "COPY Ponto base:"
        return self.prompt

    def feed(self, user_input: str) -> str:
        s = user_input.strip()
        if not s:
            self.is_finished = True
            return "COPY cancelado."
        if self.base_pt is None:
            pt = parse_coordinate_string(s, last_point=self.engine.last_point)
            if not pt:
                return "Ponto base inválido:"
            self.base_pt = pt
            self.prompt = "Ponto de destino:"
            return self.prompt

        pt2 = parse_coordinate_string(s, last_point=self.base_pt)
        if not pt2:
            return "Ponto de destino inválido:"
        dx = pt2[0] - self.base_pt[0]
        dy = pt2[1] - self.base_pt[1]
        ids = list(self.engine.selected_entity_ids)
        if ids:
            copy_entities(self.drawing, ids, dx, dy)
        self.is_finished = True
        return "Objetos copiados."


# =============================================================================
# MOTOR PRINCIPAL (CAD ENGINE)
# =============================================================================

class CadEngine:
    ALIASES = {
        "L": "LINE", "LINHA": "LINE",
        "PL": "POLYLINE", "PLINE": "POLYLINE", "POLILINHA": "POLYLINE",
        "REC": "RECTANGLE", "RECT": "RECTANGLE", "RETANGULO": "RECTANGLE",
        "PO": "POINT", "P": "POINT", "PONTO": "POINT",
        "C": "CIRCLE", "CIRCULO": "CIRCLE", "CIRCLE": "CIRCLE",
        "E": "ERASE", "APAGAR": "ERASE",
        "M": "MOVE", "MOVER": "MOVE",
        "CO": "COPY", "COPIAR": "COPY",
        "U": "UNDO", "DESFAZER": "UNDO",
        "REDO": "REDO", "REFAZER": "REDO",
        "VERTICES": "VERTICES",
        "DISTAZ": "DISTAZ",
        "AREA": "AREA",
        "POLIGONAL": "POLIGONAL",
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
        if not self.command_history:
            return ""
        if self.history_index == -1:
            self.history_index = len(self.command_history) - 1
        else:
            self.history_index = max(0, self.history_index - 1)
        return self.command_history[self.history_index]

    def get_next_history_command(self) -> str:
        if not self.command_history or self.history_index == -1:
            return ""
        self.history_index += 1
        if self.history_index >= len(self.command_history):
            self.history_index = -1
            return ""
        return self.command_history[self.history_index]

    def feed(self, user_input: str) -> str:
        raw_str = user_input.strip()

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

        if not raw_str:
            if self.last_command_name:
                return self._start_named_command(self.last_command_name)
            self.prompt = "Comando:"
            return "Nenhum comando anterior."

        if raw_str.upper() == "ESC":
            self.selected_entity_ids.clear()
            self.prompt = "Comando:"
            return "Seleção limpa."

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

        # Importa comandos topográficos
        from core.cad_commands_topo import VerticesCommand, DistAzCommand, AreaCommand, PoligonalCommand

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
            "VERTICES": VerticesCommand,
            "DISTAZ": DistAzCommand,
            "AREA": AreaCommand,
            "POLIGONAL": PoligonalCommand,
        }

        cmd_class = cmd_map.get(cmd_name)
        if cmd_class:
            self.active_command = cmd_class(self)
            self.prompt = self.active_command.start()
            return self.prompt

        self.prompt = "Comando:"
        return f"Comando '{cmd_name}' desconhecido."

    def cancel(self) -> str:
        return self.feed("ESC")

    def run(self, script: str) -> str:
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
