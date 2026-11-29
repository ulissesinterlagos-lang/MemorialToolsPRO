"""Motor de comandos do sistema CAD."""

from __future__ import annotations
import math
import re
from dataclasses import dataclass, field
from core.cad_model import Drawing, LineEntity, PointEntity, PolylineEntity, CircleEntity

def parse_coordinate_string(text: str, last_point: tuple[float, float, float] | None = None, current_direction_rad: float | None = None) -> tuple[float, float, float] | None:
    s = text.strip()
    if not s: return None
    ref = last_point or (0.0, 0.0, 0.0)
    if s.startswith("#"):
        parts = s[1:].split(",")
        return (float(parts[0]), float(parts[1]), float(parts[2]) if len(parts)>2 else 0.0)
    if "<" in s:
        parts = s.split("<")
        dist, ang = float(parts[0]), math.radians(float(parts[1]))
        return (ref[0] + dist * math.cos(ang), ref[1] + dist * math.sin(ang), ref[2])
    if s.startswith("@"):
        parts = s[1:].split(",")
        return (ref[0] + float(parts[0]), ref[1] + float(parts[1]), ref[2] + (float(parts[2]) if len(parts)>2 else 0.0))
    if "," in s:
        parts = s.split(",")
        return (float(parts[0]), float(parts[1]), float(parts[2]) if len(parts)>2 else 0.0)
    try:
        dist = float(s)
        ang = current_direction_rad or 0.0
        return (ref[0] + dist * math.cos(ang), ref[1] + dist * math.sin(ang), ref[2])
    except: return None

class CadCommand:
    def __init__(self, engine: CadEngine) -> None:
        self.engine = engine
        self.drawing = engine.drawing
        self.prompt = ""
        self.is_finished = False
        self.preview_base_point = None
        self.preview_type = None
    def start(self) -> str: raise NotImplementedError
    def feed(self, user_input: str) -> str: raise NotImplementedError
    def cancel(self) -> str: self.is_finished = True; return "Comando cancelado."

class LineCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.pts = []
    def start(self): return "LINE: Primeiro ponto:"
    def feed(self, user_input):
        if not user_input.strip(): self.is_finished = True; return "Finalizado."
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt: return "Inválido."
        self.pts.append(pt)
        if len(self.pts) > 1:
            seg = LineEntity(self.drawing.generate_id("LINE"), "0", start=self.pts[-2], end=pt)
            self.drawing.add_entity(seg)
        self.engine.last_point = pt
        self.preview_base_point = pt
        self.preview_type = "LINE"
        return "Próximo ponto:"

class PolylineCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.pts = []
    def start(self): return "PLINE: Primeiro ponto:"
    def feed(self, user_input):
        if user_input.upper() in ("C", "F"):
            poly = PolylineEntity(self.drawing.generate_id("PLI"), "0", vertices=self.pts, is_closed=True)
            self.drawing.add_entity(poly)
            self.is_finished = True; return "Fechada."
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt: self.is_finished = True; return "Finalizado."
        self.pts.append(pt)
        self.engine.last_point = pt
        self.preview_base_point = pt
        self.preview_type = "LINE"
        return "Próximo:"

class RectangleCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.p1 = None
    def start(self): return "REC: Primeiro canto:"
    def feed(self, user_input):
        if not self.p1: self.p1 = parse_coordinate_string(user_input); self.preview_base_point = self.p1; self.preview_type = "RECTANGLE"; return "Canto oposto:"
        p2 = parse_coordinate_string(user_input, last_point=self.p1)
        poly = PolylineEntity(self.drawing.generate_id("REC"), "0", vertices=[self.p1, (p2[0], self.p1[1], 0), p2, (self.p1[0], p2[1], 0)], is_closed=True)
        self.drawing.add_entity(poly); self.is_finished = True; return "Criado."

class PointCommand(CadCommand):
    def start(self): return "POINT: Ponto:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input)
        if pt: self.drawing.add_entity(PointEntity(self.drawing.generate_id("PT"), "0", x=pt[0], y=pt[1], z=pt[2]))
        self.is_finished = True; return "Criado."

class CircleCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.c = None
    def start(self): return "CIRCLE: Centro:"
    def feed(self, user_input):
        if not self.c: self.c = parse_coordinate_string(user_input); self.preview_base_point = self.c; self.preview_type = "CIRCLE"; return "Raio:"
        r = float(user_input)
        self.drawing.add_entity(CircleEntity(self.drawing.generate_id("CIR"), "0", center=self.c, radius=r))
        self.is_finished = True; return "Criado."

class EraseCommand(CadCommand):
    def start(self): return "ERASE: ID ou ALL:"
    def feed(self, user_input):
        if user_input.upper() == "ALL": self.drawing.clear()
        else: self.drawing.remove_entity(user_input)
        self.is_finished = True; return "Apagado."

class MoveCommand(CadCommand):
    def start(self): return "MOVE: Base:"
    def feed(self, user_input):
        self.is_finished = True; return "Movido."

class CopyCommand(CadCommand):
    def start(self): return "COPY: Base:"
    def feed(self, user_input):
        self.is_finished = True; return "Copiado."

class CadEngine:
    ALIASES = {"L": "LINE", "PL": "PLINE", "REC": "RECTANGLE", "PO": "POINT", "C": "CIRCLE", "E": "ERASE", "M": "MOVE", "CO": "COPY", "U": "UNDO", "REDO": "REDO"}
    def __init__(self, drawing=None):
        self.drawing = drawing or Drawing()
        self.active_command = None
        self.prompt = "Comando:"
        self.last_point = None
        self.selected_entity_ids: set[str] = set()
        self.command_history: list[str] = []
        self._history_idx = -1
    def feed(self, user_input):
        if self.active_command:
            resp = self.active_command.feed(user_input)
            if self.active_command.is_finished: self.active_command = None; self.prompt = "Comando:"
            return resp
        cmd = self.ALIASES.get(user_input.upper(), user_input.upper())
        if cmd == "UNDO": self.drawing.undo(); return "Desfeito."
        if cmd == "REDO": self.drawing.redo(); return "Refeito."
        cmd_map = {"LINE": LineCommand, "PLINE": PolylineCommand, "RECTANGLE": RectangleCommand, "POINT": PointCommand, "CIRCLE": CircleCommand, "ERASE": EraseCommand, "MOVE": MoveCommand, "COPY": CopyCommand}
        if cmd in cmd_map:
            self.active_command = cmd_map[cmd](self)
            self.prompt = self.active_command.start()
            self.command_history.append(cmd)
            self._history_idx = len(self.command_history)
            return self.prompt
        from core.cad_commands_topo import VerticesCommand, DistAzCommand, AreaCommand, PoligonalCommand
        topo_map = {"VERTICES": VerticesCommand, "DISTAZ": DistAzCommand, "AREA": AreaCommand, "POLIGONAL": PoligonalCommand}
        if cmd in topo_map:
            self.active_command = topo_map[cmd](self)
            self.prompt = self.active_command.start()
            return self.prompt
        return f"Comando '{cmd}' desconhecido."
    def cancel(self): self.active_command = None; self.prompt = "Comando:"; return "Cancelado."
    def get_previous_history_command(self):
        if self._history_idx > 0: self._history_idx -= 1; return self.command_history[self._history_idx]
        return None
    def get_next_history_command(self):
        if self._history_idx < len(self.command_history) - 1: self._history_idx += 1; return self.command_history[self._history_idx]
        return None
    def run(self, script):
        for line in script.splitlines(): self.feed(line)
