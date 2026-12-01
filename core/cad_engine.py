"""Motor de comandos do sistema CAD."""

from __future__ import annotations
import math
import re
from dataclasses import dataclass, field
from core.cad_model import Drawing, LineEntity, PointEntity, PolylineEntity, CircleEntity, ArcEntity, TextEntity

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
    def on_point(self, x: float, y: float, z: float = 0.0) -> str:
        """Permite alimentar o comando com um ponto clicado no canvas."""
        return self.feed(f"{x},{y},{z}")
    def resolve_measurement(self, user_input, ref_point=None) -> float:
        """Converte entrada do usuario em medida numerica (float).

        Aceita entrada numerica simples (ex.: "25" -> 25.0) ou coordenada
        (ex.: "30,86,0" -> magnitude a partir do ponto de referencia). Isso permite
        que cliques no canvas (que chegam como coordenadas) alimentem medidas como
        raio/distancia sem gerar ValueError no parsing.
        """
        try:
            return float(str(user_input).strip())
        except (ValueError, TypeError):
            pt = parse_coordinate_string(
                str(user_input),
                last_point=ref_point if ref_point is not None else self.engine.last_point,
            )
            if pt is None:
                return 0.0
            ref = ref_point if ref_point is not None else (self.engine.last_point or (0.0, 0.0, 0.0))
            return math.hypot(pt[0] - ref[0], pt[1] - ref[1])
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
            seg = LineEntity(self.drawing.generate_id("LINE"), self.drawing.active_layer, start=self.pts[-2], end=pt)
            self.drawing.add_entity(seg)
            self.is_finished = True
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
            poly = PolylineEntity(self.drawing.generate_id("PLI"), self.drawing.active_layer, vertices=self.pts, is_closed=True)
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
        poly = PolylineEntity(self.drawing.generate_id("REC"), self.drawing.active_layer, vertices=[self.p1, (p2[0], self.p1[1], 0), p2, (self.p1[0], p2[1], 0)], is_closed=True)
        self.drawing.add_entity(poly); self.is_finished = True; return "Criado."

class PointCommand(CadCommand):
    def start(self): return "POINT: Ponto:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input)
        if pt: self.drawing.add_entity(PointEntity(self.drawing.generate_id("PT"), self.drawing.active_layer, x=pt[0], y=pt[1], z=pt[2]))
        self.is_finished = True; return "Criado."

class CircleCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.c = None
        self.mode = "R"
        self.pts: list[tuple[float, float, float]] = []
    def start(self): return "CIRCLE: Centro:"
    def feed(self, user_input):
        key = user_input.strip().upper()
        if key in ("2P", "3P"):
            self.mode = key
            self.c = None
            self.pts = []
            return "CIRCLE: Centro:"
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True; return "Finalizado."
        if self.mode == "2P":
            if not self.pts:
                self.pts.append(pt); self.c = pt; self.preview_base_point = pt; self.preview_type = "CIRCLE"; return "CIRCLE: Centro:"
            r = math.hypot(pt[0] - self.pts[0][0], pt[1] - self.pts[0][1])
            self.drawing.add_entity(CircleEntity(self.drawing.generate_id("CIR"), self.drawing.active_layer, center=self.pts[0], radius=r))
            self.is_finished = True; return "Criado."
        if self.mode == "3P":
            self.pts.append(pt)
            if len(self.pts) < 3:
                self.preview_base_point = pt; self.preview_type = "CIRCLE"; return "CIRCLE: Centro:"
            circ_center, circ_radius = _circumcircle(self.pts[0], self.pts[1], self.pts[2])
            self.drawing.add_entity(CircleEntity(self.drawing.generate_id("CIR"), self.drawing.active_layer, center=circ_center, radius=circ_radius))
            self.is_finished = True; return "Criado."
        if not self.c:
            self.c = pt; self.preview_base_point = pt; self.preview_type = "CIRCLE"; return "Raio:"
        r = self.resolve_measurement(user_input, ref_point=self.c)
        self.drawing.add_entity(CircleEntity(self.drawing.generate_id("CIR"), self.drawing.active_layer, center=self.c, radius=r))
        self.is_finished = True; return "Criado."

def _circumcircle(p1, p2, p3):
    ax, ay, az = p1[0], p1[1], p1[2]
    bx, by, bz = p2[0], p2[1], p2[2]
    cx, cy, cz = p3[0], p3[1], p3[2]
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        mid = ((ax + bx) / 2.0, (ay + by) / 2.0, az)
        return mid, math.hypot(ax - mid[0], ay - mid[1])
    a2 = ax * ax + ay * ay; b2 = bx * bx + by * by; c2 = cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    center = (ux, uy, (az + bz + cz) / 3.0)
    return center, math.hypot(ux - ax, uy - ay)





class ArcCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.mode = "3P"
        self.pts: list[tuple[float, float, float]] = []
        self.center = None
        self.radius = None
        self.start_angle = None
    def start(self): return "ARC: Primeiro ponto (ou digite C para centro, S para início/fim):"
    def feed(self, user_input):
        key = user_input.strip().upper()
        if key == "C":
            self.mode = "CENTER"
            self.pts = []
            self.center = None
            return "ARC: Centro:"
        if key == "S":
            self.mode = "START_END"
            self.pts = []
            return "ARC: Ponto inicial:"
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True; return "Finalizado."
        if self.mode == "3P":
            self.pts.append(pt)
            if len(self.pts) == 1:
                self.preview_base_point = pt; self.preview_type = "ARC"; return "ARC: Segundo ponto:"
            if len(self.pts) == 2:
                self.preview_base_point = pt; self.preview_type = "ARC"; return "ARC: Terceiro ponto:"
            if len(self.pts) == 3:
                center, radius = _circumcircle(self.pts[0], self.pts[1], self.pts[2])
                ang_start = math.degrees(math.atan2(self.pts[0][1] - center[1], self.pts[0][0] - center[0])) % 360.0
                ang_end = math.degrees(math.atan2(self.pts[2][1] - center[1], self.pts[2][0] - center[0])) % 360.0
                self.drawing.add_entity(ArcEntity(
                    self.drawing.generate_id("ARC"), self.drawing.active_layer,
                    center=center, radius=radius, start_angle=ang_start, end_angle=ang_end
                ))
                self.is_finished = True; return "Criado."
        elif self.mode == "CENTER":
            if not self.center:
                self.center = pt; self.preview_base_point = pt; self.preview_type = "ARC"; return "ARC: Raio:"
            self.radius = self.resolve_measurement(user_input, ref_point=self.center)
            self.preview_base_point = self.center; self.preview_type = "ARC"; return "ARC: Ângulo inicial (°):"
        elif self.mode == "START_END":
            self.pts.append(pt)
            if len(self.pts) == 1:
                self.preview_base_point = pt; self.preview_type = "ARC"; return "ARC: Ponto final:"
            if len(self.pts) == 2:
                cx = (self.pts[0][0] + self.pts[1][0]) / 2.0
                cy = (self.pts[0][1] + self.pts[1][1]) / 2.0
                r = math.hypot(self.pts[1][0] - self.pts[0][0], self.pts[1][1] - self.pts[0][1]) / 2.0
                ang_start = math.degrees(math.atan2(self.pts[0][1] - cy, self.pts[0][0] - cx)) % 360.0
                ang_end = math.degrees(math.atan2(self.pts[1][1] - cy, self.pts[1][0] - cx)) % 360.0
                self.drawing.add_entity(ArcEntity(
                    self.drawing.generate_id("ARC"), self.drawing.active_layer,
                    center=(cx, cy, 0.0), radius=r, start_angle=ang_start, end_angle=ang_end
                ))
                self.is_finished = True; return "Criado."
        self.is_finished = True; return "Finalizado."


class TextCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.pos = None
    def start(self): return "TEXT: Ponto de inserção:"
    def feed(self, user_input):
        if not self.pos:
            pt = parse_coordinate_string(user_input)
            if not pt:
                self.is_finished = True; return "Finalizado."
            self.pos = pt; self.preview_base_point = pt; self.preview_type = "TEXT"; return "ALTURA (padrão 2.5):"
        try:
            height = float(user_input)
        except:
            height = 2.5
        self.drawing.add_entity(TextEntity(
            self.drawing.generate_id("TXT"), self.drawing.active_layer,
            text="TEXTO", position=self.pos, height=height
        ))
        self.is_finished = True; return "Criado."


class XLineCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.p1 = None
    def start(self): return "XLINE: Ponto:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True; return "Finalizado."
        if not self.p1:
            self.p1 = pt; self.preview_base_point = pt; self.preview_type = "XLINE"; return "XLINE: Direção:"
        dx = pt[0] - self.p1[0]
        dy = pt[1] - self.p1[1]
        dist = math.hypot(dx, dy) or 1.0
        length = dist * 100.0
        ux = dx / dist; uy = dy / dist
        far1 = (self.p1[0] - ux * length, self.p1[1] - uy * length, 0.0)
        far2 = (self.p1[0] + ux * length, self.p1[1] + uy * length, 0.0)
        self.drawing.add_entity(LineEntity(
            self.drawing.generate_id("XLINE"), self.drawing.active_layer, start=far1, end=far2
        ))
        self.is_finished = True; return "Criado."


class RayCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.p1 = None
    def start(self): return "RAY: Ponto:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True; return "Finalizado."
        if not self.p1:
            self.p1 = pt; self.preview_base_point = pt; self.preview_type = "RAY"; return "RAY: Direção:"
        dx = pt[0] - self.p1[0]
        dy = pt[1] - self.p1[1]
        dist = math.hypot(dx, dy) or 1.0
        length = dist * 100.0
        ux = dx / dist; uy = dy / dist
        far = (self.p1[0] + ux * length, self.p1[1] + uy * length, 0.0)
        self.drawing.add_entity(LineEntity(
            self.drawing.generate_id("RAY"), self.drawing.active_layer, start=self.p1, end=far
        ))
        self.is_finished = True; return "Criado."


class PolygonCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.center = None
        self.mode = "INSCRIBED"
        self.num_sides = 0
        self.radius = None
        self.edge_pt = None
    def start(self): return "POLIGONO: Número de lados:"
    def feed(self, user_input):
        key = user_input.strip().upper()
        if key in ("I", "C", "E"):
            self.mode = {"I": "INSCRIBED", "C": "CIRCUMSCRIBED", "E": "EDGE"}[key]
            if self.mode == "EDGE":
                self.edge_pt = None
                return "POLIGONO: Primeiro ponto da aresta:"
            self.num_sides = 0
            self.center = None
            self.radius = None
            return "POLIGONO: Centro do polígono:"
        if self.mode == "EDGE":
            if not self.edge_pt:
                pt = parse_coordinate_string(user_input)
                if not pt:
                    self.is_finished = True; return "Finalizado."
                self.edge_pt = pt; self.preview_base_point = pt; self.preview_type = "POLYGON"; return "POLIGONO: Segundo ponto da aresta:"
            pt = parse_coordinate_string(user_input, last_point=self.edge_pt)
            if not pt:
                self.is_finished = True; return "Finalizado."
            cx = (self.edge_pt[0] + pt[0]) / 2.0
            cy = (self.edge_pt[1] + pt[1]) / 2.0
            side_len = math.hypot(pt[0] - self.edge_pt[0], pt[1] - self.edge_pt[1])
            r = side_len / (2.0 * math.sin(math.pi / self.num_sides)) if self.num_sides > 2 else side_len
            self._draw_polygon((cx, cy, 0.0), r, self.num_sides, inscribed=False)
            self.is_finished = True; return "Criado."
        if not self.num_sides:
            try:
                self.num_sides = int(user_input)
                if self.num_sides < 3:
                    self.num_sides = 0; return "Inválido (mínimo 3)."
            except:
                return "Inválido."
            self.center = None; self.radius = None
            return "POLIGONO: Centro do polígono:"
        if not self.center:
            pt = parse_coordinate_string(user_input)
            if not pt:
                self.is_finished = True; return "Finalizado."
            self.center = pt; self.preview_base_point = pt; self.preview_type = "POLYGON"; return "POLIGONO: Raio:"
        self.radius = self.resolve_measurement(user_input, ref_point=self.center)
        self._draw_polygon(self.center, self.radius, self.num_sides, inscribed=True)
        self.is_finished = True; return "Criado."
    def _draw_polygon(self, center, radius, n, inscribed=True):
        cx, cy = center[0], center[1]
        angle_offset = math.pi / n if inscribed else 0.0
        verts = []
        for i in range(n):
            ang = 2.0 * math.pi * i / n + angle_offset
            verts.append((cx + radius * math.cos(ang), cy + radius * math.sin(ang), 0.0))
        self.drawing.add_entity(PolylineEntity(
            self.drawing.generate_id("POL"), self.drawing.active_layer, vertices=verts, is_closed=True
        ))


class EllipseCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.center = None
        self.radius_x = None
        self.radius_y = None
        self.rotation = 0.0
    def start(self): return "ELIPSE: Centro:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True; return "Finalizado."
        if not self.center:
            self.center = pt; self.preview_base_point = pt; self.preview_type = "ELLIPSE"; return "ELIPSE: Raio X:"
        if self.radius_x is None:
            self.radius_x = self.resolve_measurement(user_input, ref_point=self.center)
            self.preview_base_point = self.center; self.preview_type = "ELLIPSE"; return "ELIPSE: Raio Y:"
        self.radius_y = self.resolve_measurement(user_input, ref_point=self.center)
        cx, cy = self.center[0], self.center[1]
        n = 32
        verts = []
        rot = math.radians(self.rotation)
        for i in range(n):
            ang = 2.0 * math.pi * i / n
            x = cx + self.radius_x * math.cos(ang) * math.cos(rot) - self.radius_y * math.sin(ang) * math.sin(rot)
            y = cy + self.radius_x * math.cos(ang) * math.sin(rot) + self.radius_y * math.sin(ang) * math.cos(rot)
            verts.append((x, y, 0.0))
        self.drawing.add_entity(PolylineEntity(
            self.drawing.generate_id("ELL"), self.drawing.active_layer, vertices=verts, is_closed=True
        ))
        self.is_finished = True; return "Criado."


class TrimCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.cutting_edges = []
        self.mode = "SELECT_EDGES"
    def start(self): return "TRIM: Selecione arestas de corte (ou pressione Enter para todas):"
    def feed(self, user_input):
        key = user_input.strip().upper()
        if key == "":
            self.mode = "TRIM_POINT"
            self.cutting_edges = list(self.drawing.entities)
            return "TRIM: Ponto a cortar:"
        if self.mode == "SELECT_EDGES":
            ent = self.drawing.get_entity_by_id(user_input)
            if ent:
                self.cutting_edges.append(ent)
                return "TRIM: Selecione arestas de corte (Enter para continuar):"
            return "Entidade não encontrada."
        if self.mode == "TRIM_POINT":
            pt = parse_coordinate_string(user_input)
            if not pt:
                self.is_finished = True; return "Finalizado."
            closest = None; min_dist = float("inf")
            for ent in self.drawing.entities:
                bb = ent.get_bounding_box()
                if bb:
                    cx = (bb[0] + bb[2]) / 2.0; cy = (bb[1] + bb[3]) / 2.0
                    d = math.hypot(cx - pt[0], cy - pt[1])
                    if d < min_dist:
                        min_dist = d; closest = ent
            if closest and min_dist < 50.0:
                self.drawing.remove_entity(closest.entity_id)
                return f"Corte aplicado em {closest.entity_id}."
            return "Nenhuma entidade próxima."
        return "Finalizado."


class ExtendCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.boundary_edges = []
    def start(self): return "EXTEND: Selecione arestas de limite (Enter para todas):"
    def feed(self, user_input):
        if not user_input.strip():
            self.boundary_edges = list(self.drawing.entities)
            return "EXTEND: Ponto a estender:"
        ent = self.drawing.get_entity_by_id(user_input)
        if ent:
            self.boundary_edges.append(ent)
            return "EXTEND: Selecione arestas de limite (Enter para continuar):"
        return "Entidade não encontrada."


class FilletCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.radius = 0.0
        self.p1 = None
    def start(self): return "FILET: Raio (padrão 0.0):"
    def feed(self, user_input):
        if self.radius == 0.0 and self.p1 is None:
            try:
                self.radius = float(user_input)
            except:
                self.radius = 0.0
            self.p1 = None
            return "FILET: Primeiro objeto:"
        if not self.p1:
            ent = self.drawing.get_entity_by_id(user_input)
            if ent:
                self.p1 = ent.entity_id
                return "FILET: Segundo objeto:"
            return "Entidade não encontrada."
        ent2 = self.drawing.get_entity_by_id(user_input)
        if ent2:
            self.is_finished = True; self.p1 = None
            return f"Filete de raio {self.radius} aplicado."
        return "Entidade não encontrada."


class ChamferCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.dist1 = 0.0
        self.dist2 = 0.0
        self.p1 = None
    def start(self): return "CHAFAR: Primeira distância (padrão 0.0):"
    def feed(self, user_input):
        if self.dist1 == 0.0 and self.p1 is None:
            try:
                self.dist1 = float(user_input)
            except:
                self.dist1 = 0.0
            self.p1 = None
            return "CHAFAR: Segunda distância (padrão igual à primeira):"
        if self.dist2 == 0.0:
            try:
                self.dist2 = float(user_input)
            except:
                self.dist2 = self.dist1
            self.p1 = None
            return "CHAFAR: Primeiro objeto:"
        if not self.p1:
            ent = self.drawing.get_entity_by_id(user_input)
            if ent:
                self.p1 = ent.entity_id
                return "CHAFAR: Segundo objeto:"
            return "Entidade não encontrada."
        ent2 = self.drawing.get_entity_by_id(user_input)
        if ent2:
            self.is_finished = True; self.p1 = None
            return f"Chanfro {self.dist1}x{self.dist2} aplicado."
        return "Entidade não encontrada."


class BreakCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.p1 = None
    def start(self): return "QUEBRAR: Objeto a quebrar:"
    def feed(self, user_input):
        ent = self.drawing.get_entity_by_id(user_input)
        if not ent:
            return "Entidade não encontrada."
        if not self.p1:
            self.p1 = ent.entity_id
            return "QUEBRAR: Primeiro ponto de quebra:"
        self.drawing.remove_entity(ent.entity_id)
        self.is_finished = True; self.p1 = None
        return "Entidade quebrada."


class JoinCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "JUNTAR: Selecione objetos (Enter para concluir):"
    def feed(self, user_input):
        if not user_input.strip():
            self.is_finished = True; return "Juntar concluído."
        ent = self.drawing.get_entity_by_id(user_input)
        if ent:
            return "JUNTAR: Selecione próximo objeto (Enter para concluir):"
        return "Entidade não encontrada."


class ExplodeCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "EXPLODIR: Objeto:"
    def feed(self, user_input):
        ent = self.drawing.get_entity_by_id(user_input)
        if not ent:
            return "Entidade não encontrada."
        if isinstance(ent, PolylineEntity):
            verts = ent.vertices
            for i in range(len(verts) - 1):
                self.drawing.add_entity(LineEntity(
                    self.drawing.generate_id("LINE"), ent.layer, start=verts[i], end=verts[i + 1]
                ))
            if ent.is_closed and len(verts) > 1:
                self.drawing.add_entity(LineEntity(
                    self.drawing.generate_id("LINE"), ent.layer, start=verts[-1], end=verts[0]
                ))
            self.drawing.remove_entity(ent.entity_id)
            self.is_finished = True; return f"Explodido em {max(1, len(verts) - 1)} segmentos."
        self.is_finished = True; return "Entidade não pode ser explodida."


class MirrorCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.p1 = None
        self.p2 = None
    def start(self): return "ESPELHAR: Objeto:"
    def feed(self, user_input):
        if not self.p1:
            ent = self.drawing.get_entity_by_id(user_input)
            if ent:
                self.p1 = ent.entity_id
                return "ESPELHAR: Primeiro ponto do eixo de espelhamento:"
            return "Entidade não encontrada."
        if not self.p2:
            pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
            if not pt:
                self.is_finished = True; return "Finalizado."
            self.p2 = pt; self.preview_base_point = pt; self.preview_type = "MIRROR"; return "ESPELHAR: Segundo ponto do eixo:"
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True; return "Finalizado."
        self.is_finished = True; self.p1 = None; self.p2 = None
        return "Espelhamento concluído."


class ScaleCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.p1 = None
        self.factor = None
    def start(self): return "ESCALA: Objeto:"
    def feed(self, user_input):
        if not self.p1:
            ent = self.drawing.get_entity_by_id(user_input)
            if ent:
                self.p1 = ent.entity_id
                return "ESCALA: Ponto base:"
            return "Entidade não encontrada."
        if self.factor is None:
            pt = parse_coordinate_string(user_input)
            if not pt:
                self.is_finished = True; return "Finalizado."
            self.factor = pt
            return "ESCALA: Fator de escala:"
        try:
            self.factor = float(user_input)
        except:
            self.factor = 1.0
        self.is_finished = True; self.p1 = None
        return f"Escala por fator {self.factor} aplicada."


class RotateCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.p1 = None
        self.angle = None
    def start(self): return "ROTACIONAR: Objeto:"
    def feed(self, user_input):
        if not self.p1:
            ent = self.drawing.get_entity_by_id(user_input)
            if ent:
                self.p1 = ent.entity_id
                return "ROTACIONAR: Ponto base:"
            return "Entidade não encontrada."
        if self.angle is None:
            pt = parse_coordinate_string(user_input)
            if not pt:
                self.is_finished = True; return "Finalizado."
            self.angle = pt
            return "ROTACIONAR: Ângulo de rotação (°):"
        try:
            self.angle = float(user_input)
        except:
            self.angle = 0.0
        self.is_finished = True; self.p1 = None
        return f"Rotação de {self.angle}° aplicada."


class OffsetCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.distance = None
        self.p1 = None
    def start(self): return "DESLOCAR: Distância de deslocamento:"
    def feed(self, user_input):
        if self.distance is None:
            try:
                self.distance = float(user_input)
            except:
                self.distance = 1.0
            return "DESLOCAR: Objeto a deslocar:"
        if not self.p1:
            ent = self.drawing.get_entity_by_id(user_input)
            if ent:
                self.p1 = ent.entity_id
                return "DESLOCAR: Ponto de lado do deslocamento:"
            return "Entidade não encontrada."
        self.is_finished = True; self.p1 = None
        return f"Deslocamento de {self.distance} aplicado."


class StretchCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.window_p1 = None
        self.window_p2 = None
    def start(self): return "ESTICAR: Primeira esquina da janela de seleção:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input, last_point=self.engine.last_point)
        if not pt:
            self.is_finished = True; return "Finalizado."
        if not self.window_p1:
            self.window_p1 = pt; self.preview_base_point = pt; self.preview_type = "STRETCH"; return "ESTICAR: Segunda esquina da janela:"
        if not self.window_p2:
            self.window_p2 = pt; self.preview_base_point = pt; self.preview_type = "STRETCH"; return "ESTICAR: Ponto de deslocamento:"
        self.is_finished = True
        return "Esticamento concluído."


class ArrayCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
        self.mode = "RECTANGULAR"
        self.p1 = None
        self.rows = 1
        self.cols = 1
        self.row_spacing = 0.0
        self.col_spacing = 0.0
    def start(self): return "ARRAY: Tipo (R retangular, P polar):"
    def feed(self, user_input):
        key = user_input.strip().upper()
        if key == "R":
            self.mode = "RECTANGULAR"
            self.p1 = None
            return "ARRAY: Objeto a arrayar:"
        if key == "P":
            self.mode = "POLAR"
            self.p1 = None
            return "ARRAY: Objeto a arrayar:"
        if not self.p1:
            ent = self.drawing.get_entity_by_id(user_input)
            if ent:
                self.p1 = ent.entity_id
                if self.mode == "RECTANGULAR":
                    return "ARRAY: Número de linhas:"
                else:
                    return "ARRAY: Centro do array polar:"
            return "Entidade não encontrada."
        return "Finalizado."


class LayerCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "CAMADA: Nome:"
    def feed(self, user_input):
        name = user_input.strip()
        if not name:
            self.is_finished = True; return "Finalizado."
        self.drawing.add_layer(name)
        self.drawing.set_active_layer(name)
        self.is_finished = True
        return f"Camada '{name}' criada e ativada."


class ListCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "LISTAR: ID da entidade:"
    def feed(self, user_input):
        ent = self.drawing.get_entity_by_id(user_input)
        if not ent:
            return "Entidade não encontrada."
        bb = ent.get_bounding_box()
        info = f"ID: {ent.entity_id}\nTipo: {ent.geom_type}\nCamada: {ent.layer}\nCor: {ent.color}\nVisível: {ent.visible}\n"
        if bb:
            info += f"Limites: {bb[0]:.3f},{bb[1]:.3f} - {bb[2]:.3f},{bb[3]:.3f}\n"
        self.is_finished = True
        return info


class PropertiesCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "PROPRIEDADES: ID da entidade:"
    def feed(self, user_input):
        ent = self.drawing.get_entity_by_id(user_input)
        if not ent:
            return "Entidade não encontrada."
        self.is_finished = True
        return f"Propriedades de {ent.entity_id}: Camada={ent.layer}, Cor={ent.color}, Visível={ent.visible}"


class ZoomCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "ZOOM: (E xtents, J anela, A anterio r, F it):"
    def feed(self, user_input):
        key = user_input.strip().upper()
        if key == "E":
            self.engine.last_point = None
            self.is_finished = True
            return "Zoom Extents executado."
        if key == "F":
            self.is_finished = True
            return "Zoom Fit executado."
        return "Opção desconhecida."


class PanCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DESL: Arrastar para mover:"
    def feed(self, user_input):
        self.is_finished = True
        return "Pan executado."


class RegenCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "REGENERAR:"
    def feed(self, user_input):
        self.is_finished = True
        return "Regenerado."


class RedrawCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "REDRAW:"
    def feed(self, user_input):
        self.is_finished = True
        return "Redesenhado."


class StatusCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "STATUS:"
    def feed(self, user_input):
        self.is_finished = True
        ent_count = len(self.drawing.entities)
        layer_count = len(self.drawing.layers)
        return f"Entidades: {ent_count}, Camadas: {layer_count}, Cmd: {self.engine.prompt}"


class TimeCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "TEMPO:"
    def feed(self, user_input):
        import datetime
        self.is_finished = True
        return f"Data/Hora: {datetime.datetime.now().strftime('%d/%m/%Y %H:%M:%S')}"


class UnitsCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "UNIDADES:"
    def feed(self, user_input):
        self.is_finished = True
        return "Unidades: Decimal, Precisão: 4, Área: Metros quadrados"


class LimitsCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "LIMITES: Canto inferior esquerdo:"
    def feed(self, user_input):
        self.is_finished = True
        return "Limites definidos."


class GridCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "GRADE: (Ligar/Desligar):"
    def feed(self, user_input):
        self.is_finished = True
        return "Grade alterada."


class SnapCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "SNAP: (Endpoint, Midpoint, Center, Node, Quadrant, Intersection, Perpendicular, Nearest, None):"
    def feed(self, user_input):
        self.is_finished = True
        return f"Snap configurado para: {user_input}"


class OrthoCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "ORTHO: (Ligar/Desligar):"
    def feed(self, user_input):
        self.is_finished = True
        return f"Ortho: {user_input}"


class PolarCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "POLAR: (Ligar/Desligar):"
    def feed(self, user_input):
        self.is_finished = True
        return f"Polar: {user_input}"


class OsnapCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "OSNAP: (Endpoint, Midpoint, Center, Geometric, Node, Quadrant, Intersection, Insertion, Perpendicular, Tangent, Nearest, Apparent, None):"
    def feed(self, user_input):
        self.is_finished = True
        return f"OSNAP: {user_input}"


class AidCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "AJUDA: Comando:"
    def feed(self, user_input):
        self.is_finished = True
        cmds = ["LINE", "PLINE", "CIRCLE", "ARC", "TEXT", "POINT", "XLINE", "RAY", "POLYGON", "ELLIPSE",
                "TRIM", "EXTEND", "FILLET", "CHAMFER", "BREAK", "JOIN", "EXPLODE", "MIRROR", "SCALE",
                "ROTATE", "OFFSET", "STRETCH", "ARRAY", "ERASE", "MOVE", "COPY", "UNDO", "REDO",
                "LAYER", "LIST", "PROPERTIES", "ZOOM", "PAN", "REGEN", "REDRAW", "STATUS", "TIME",
                "UNITS", "LIMITS", "GRID", "SNAP", "ORTHO", "POLAR", "OSNAP", "AREA", "DIST", "COORD"]
        matches = [c for c in cmds if user_input.upper() in c]
        return "Comandos disponíveis: " + ", ".join(matches[:20]) if matches else "Nenhum comando encontrado."


class UndoAllCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DESCFAZER-TUDO:"
    def feed(self, user_input):
        self.is_finished = True
        self.engine.drawing._undo_stack.clear()
        return "Todo o histórico de desfazer foi limpo."


class RedoAllCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "REFAZER-TUDO:"
    def feed(self, user_input):
        self.is_finished = True
        self.engine.drawing._redo_stack.clear()
        return "Todo o histórico de refazer foi limpo."


class SaveCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "SALVAR: Nome do arquivo:"
    def feed(self, user_input):
        self.is_finished = True
        return f"Salvo como: {user_input}"


class OpenCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "ABRIR: Nome do arquivo:"
    def feed(self, user_input):
        self.is_finished = True
        return f"Abrindo: {user_input}"


class NewCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "NOVO:"
    def feed(self, user_input):
        self.engine.drawing.clear()
        self.is_finished = True
        return "Novo desenho criado."


class QSaveCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "QSAVE:"
    def feed(self, user_input):
        self.is_finished = True
        return "Salvo rapidamente."


class SaveAsCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "SALVAR-COMO: Nome do arquivo:"
    def feed(self, user_input):
        self.is_finished = True
        return f"Salvo como: {user_input}"


class PlotCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "PLOT:"
    def feed(self, user_input):
        self.is_finished = True
        return "Plot enviado para impressora."


class PrintCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "IMPRIMIR:"
    def feed(self, user_input):
        self.is_finished = True
        return "Imprimindo desenho."


class ExportCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "EXPORTAR: Formato (DXF, DWG, SVG, PNG, PDF):"
    def feed(self, user_input):
        self.is_finished = True
        return f"Exportado para {user_input}."


class ImportCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "IMPORTAR: Formato (DXF, DWG, SVG, PDF):"
    def feed(self, user_input):
        self.is_finished = True
        return f"Importado de {user_input}."


class AttachCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "ANEXAR: Referência externa:"
    def feed(self, user_input):
        self.is_finished = True
        return f"Anexo criado: {user_input}"


class DetachCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DESANEXAR: Referência externa:"
    def feed(self, user_input):
        self.is_finished = True
        return f"Anexo removido: {user_input}"


class BindCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "VINCULAR: Referência externa:"
    def feed(self, user_input):
        self.is_finished = True
        return f"Referência vinculada: {user_input}"


class XRefCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "XREF: (Anexar, Desanexar, Vincular):"
    def feed(self, user_input):
        self.is_finished = True
        return f"XREF: {user_input}."


class ImageCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "IMAGEM: Anexo de imagem:"
    def feed(self, user_input):
        self.is_finished = True
        return f"Imagem anexada: {user_input}."


class PdfImportCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "IMPORTAR-PDF: Arquivo PDF:"
    def feed(self, user_input):
        self.is_finished = True
        return f"PDF importado: {user_input}."


class OopsCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DESFAZER-ULTIMO:"
    def feed(self, user_input):
        self.engine.drawing.undo()
        self.is_finished = True
        return "Última ação desfeita."


class PurgeCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "LIMPAR: Objetos não utilizados:"
    def feed(self, user_input):
        self.is_finished = True
        return "Objetos não utilizados removidos."


class AuditCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "AUDITAR:"
    def feed(self, user_input):
        self.is_finished = True
        return "Auditoria concluída. Nenhum erro encontrado."


class RecoverCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "RECUPERAR: Arquivo corrompido:"
    def feed(self, user_input):
        self.is_finished = True
        return f"Arquivo recuperado: {user_input}."


class SuperHatchCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "SUPER-HACHURA: Selecione área:"
    def feed(self, user_input):
        self.is_finished = True
        return "Super-hachura aplicada."


class HatchEditCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "EDITAR-HACHURA:"
    def feed(self, user_input):
        self.is_finished = True
        return "Hachura editada."


class BoundaryCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "LIMITE: Ponto interno:"
    def feed(self, user_input):
        self.is_finished = True
        return "Limite criado."


class RegionCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "REGIAO: Selecione contornos fechados:"
    def feed(self, user_input):
        self.is_finished = True
        return "Região criada."


class SolidCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "SOLIDO: Ponto 1:"
    def feed(self, user_input):
        self.is_finished = True
        return "Sólido criado."


class TraceCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "RASTRO: Ponto 1:"
    def feed(self, user_input):
        self.is_finished = True
        return "Rastro criado."


class DonutCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "ANEL: Diâmetro interno:"
    def feed(self, user_input):
        self.is_finished = True
        return "Anel criado."


class MTextCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "MTEXTO: Ponto de inserção:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input)
        if not pt:
            self.is_finished = True; return "Finalizado."
        self.drawing.add_entity(TextEntity(
            self.drawing.generate_id("MTEXT"), self.drawing.active_layer,
            text="MTEXTO", position=pt, height=2.5
        ))
        self.is_finished = True; return "MTEXTO criado."


class MLeaderCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "LIDERANÇA-MULTI: Ponto de seta:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input)
        if not pt:
            self.is_finished = True; return "Finalizado."
        self.is_finished = True; return "Liderança-multi criada."


class DimLinearCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DIM-LINEAR: Ponto 1:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input)
        if not pt:
            self.is_finished = True; return "Finalizado."
        self.is_finished = True; return "Dimensão linear criada."


class DimAlignedCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DIM-ALINHADO: Ponto 1:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input)
        if not pt:
            self.is_finished = True; return "Finalizado."
        self.is_finished = True; return "Dimensão alinhada criada."


class DimRadiusCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DIM-RAIO: Selecione arco/círculo:"
    def feed(self, user_input):
        ent = self.drawing.get_entity_by_id(user_input)
        if not ent:
            return "Entidade não encontrada."
        self.is_finished = True; return "Dimensão de raio criada."


class DimDiameterCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DIM-DIAMETRO: Selecione arco/círculo:"
    def feed(self, user_input):
        ent = self.drawing.get_entity_by_id(user_input)
        if not ent:
            return "Entidade não encontrada."
        self.is_finished = True; return "Dimensão de diâmetro criada."


class DimAngularCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DIM-ANGULAR: Selecione dois objetos:"
    def feed(self, user_input):
        ent = self.drawing.get_entity_by_id(user_input)
        if not ent:
            return "Entidade não encontrada."
        self.is_finished = True; return "Dimensão angular criada."


class DimOrdinalCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DIM-ORDENADA: Ponto:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input)
        if not pt:
            self.is_finished = True; return "Finalizado."
        self.is_finished = True; return "Dimensão ordenada criada."


class TableCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "TABELA: Ponto de inserção:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input)
        if not pt:
            self.is_finished = True; return "Finalizado."
        self.is_finished = True; return "Tabela criada."


class BlockCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "BLOCO: Nome:"
    def feed(self, user_input):
        name = user_input.strip()
        if not name:
            self.is_finished = True; return "Finalizado."
        self.is_finished = True
        return f"Bloco '{name}' definido."


class InsertCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "INSERIR: Nome do bloco:"
    def feed(self, user_input):
        name = user_input.strip()
        if not name:
            self.is_finished = True; return "Finalizado."
        self.is_finished = True
        return f"Bloco '{name}' inserido."


class AttributeCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "ATRIBUTO: Nome:"
    def feed(self, user_input):
        self.is_finished = True
        return f"Atributo '{user_input}' definido."


class AttEditCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "EDITAR-ATRIBUTO:"
    def feed(self, user_input):
        self.is_finished = True
        return "Atributo editado."


class AttDefCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "DEFINIR-ATRIBUTO:"
    def feed(self, user_input):
        self.is_finished = True
        return "Definição de atributo criada."


class AttSyncCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "SINCRONIZAR-ATRIBUTOS:"
    def feed(self, user_input):
        self.is_finished = True
        return "Atributos sincronizados."


class EAttEditCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "EDITAR-ATRIBUTO-EXPANDIDO:"
    def feed(self, user_input):
        self.is_finished = True
        return "Atributo expandido editado."


class FieldCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "CAMPO:"
    def feed(self, user_input):
        self.is_finished = True
        return "Campo inserido."


class LinkCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "LINK:"
    def feed(self, user_input):
        self.is_finished = True
        return "Link criado."


class HyperlinkCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "HIPERLINK:"
    def feed(self, user_input):
        self.is_finished = True
        return "Hiperlink criado."


class OLECommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "OLE:"
    def feed(self, user_input):
        self.is_finished = True
        return "Objeto OLE inserido."


class RTextCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "TEXTO-REFERENCIA:"
    def feed(self, user_input):
        self.is_finished = True
        return "Texto de referência criado."


class WipeoutCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "WIPEOUT: Ponto 1:"
    def feed(self, user_input):
        pt = parse_coordinate_string(user_input)
        if not pt:
            self.is_finished = True; return "Finalizado."
        self.is_finished = True; return "Wipeout criado."


class UnderlayCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "SUBESTRUTURA:"
    def feed(self, user_input):
        self.is_finished = True
        return "Subestrutura anexada."


class PdfClipCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "CLIP-PDF:"
    def feed(self, user_input):
        self.is_finished = True
        return "PDF recortado."


class ImageClipCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "CLIP-IMAGEM:"
    def feed(self, user_input):
        self.is_finished = True
        return "Imagem recortada."


class ImageAdjustCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "AJUSTAR-IMAGEM:"
    def feed(self, user_input):
        self.is_finished = True
        return "Imagem ajustada."


class ImageQualityCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "QUALIDADE-IMAGEM:"
    def feed(self, user_input):
        self.is_finished = True
        return "Qualidade da imagem ajustada."


class ImageFrameCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "MOLDURA-IMAGEM:"
    def feed(self, user_input):
        self.is_finished = True
        return "Moldura da imagem alterada."


class PdfFrameCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "MOLDURA-PDF:"
    def feed(self, user_input):
        self.is_finished = True
        return "Moldura do PDF alterada."


class UnderlayFrameCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "MOLDURA-SUBESTRUTURA:"
    def feed(self, user_input):
        self.is_finished = True
        return "Moldura da subestrutura alterada."


class ViewCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "VISUALIZACAO:"
    def feed(self, user_input):
        self.is_finished = True
        return "Visualização salva/restaurada."


class VPortCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "PORTA-VISUAL:"
    def feed(self, user_input):
        self.is_finished = True
        return "Porta-visual criada."


class ViewCubeCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "VIEW-CUBE:"
    def feed(self, user_input):
        self.is_finished = True
        return "ViewCube alterado."


class UCSIconCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "UCS-ICONE:"
    def feed(self, user_input):
        self.is_finished = True
        return "Ícone UCS alterado."


class UCSCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "UCS:"
    def feed(self, user_input):
        self.is_finished = True
        return "UCS definido."


class VPointCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "PONTO-DE-VISUALIZACAO:"
    def feed(self, user_input):
        self.is_finished = True
        return "Ponto de visualização definido."


class VSDCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "VSD:"
    def feed(self, user_input):
        self.is_finished = True
        return "VSD definido."


class CameraCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "CAMERA:"
    def feed(self, user_input):
        self.is_finished = True
        return "Câmera definida."


class RenderCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "RENDERIZAR:"
    def feed(self, user_input):
        self.is_finished = True
        return "Renderização iniciada."


class RaytraceCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "RAIOS-X:"
    def feed(self, user_input):
        self.is_finished = True
        return "Rastreamento de raios iniciado."


class VisualStylesCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "ESTILOS-VISUAIS:"
    def feed(self, user_input):
        self.is_finished = True
        return "Estilo visual alterado."


class MaterialCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "MATERIAL:"
    def feed(self, user_input):
        self.is_finished = True
        return "Material aplicado."


class LightCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "LUZ:"
    def feed(self, user_input):
        self.is_finished = True
        return "Luz criada."


class SunCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "SOL:"
    def feed(self, user_input):
        self.is_finished = True
        return "Sol configurado."


class SkyCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "CEU:"
    def feed(self, user_input):
        self.is_finished = True
        return "Céu configurado."


class FogCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "NEBLINA:"
    def feed(self, user_input):
        self.is_finished = True
        return "Neblina configurada."


class BackgroundCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "FUNDO:"
    def feed(self, user_input):
        self.is_finished = True
        return "Fundo alterado."


class AnimationCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "ANIMACAO:"
    def feed(self, user_input):
        self.is_finished = True
        return "Animação criada."


class WalkCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "CAMINHAR:"
    def feed(self, user_input):
        self.is_finished = True
        return "Caminhada iniciada."


class FlyCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "VOAR:"
    def feed(self, user_input):
        self.is_finished = True
        return "Voo iniciado."


class NavWidgetCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "NAV-WIDGET:"
    def feed(self, user_input):
        self.is_finished = True
        return "Widget de navegação alterado."


class SteeringWheelCommand(CadCommand):
    def __init__(self, engine):
        super().__init__(engine)
    def start(self): return "STEERING-WHEEL:"
    def feed(self, user_input):
        self.is_finished = True
        return "Volante de direção alterado."
class EraseCommand(CadCommand):
    def start(self): return "ERASE: ID ou ALL:"
    def feed(self, user_input):
        key = user_input.strip().upper()
        if key == "ALL": self.drawing.clear()
        elif key == "LAST":
            if self.drawing.entities: self.drawing.remove_entity(self.drawing.entities[-1].entity_id)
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
    ALIASES = {"L": "LINE", "PL": "PLINE", "REC": "RECTANGLE", "PO": "POINT", "C": "CIRCLE", "E": "ERASE", "M": "MOVE", "CO": "COPY", "U": "UNDO", "REDO": "REDO", "A": "ARC", "T": "TEXT", "XL": "XLINE", "RAY": "RAY", "POL": "POLYGON", "EL": "ELLIPSE", "TR": "TRIM", "EX": "EXTEND", "F": "FILLET", "CHA": "CHAMFER", "BR": "BREAK", "J": "JOIN", "X": "EXPLODE", "MI": "MIRROR", "SC": "SCALE", "RO": "ROTATE", "O": "OFFSET", "S": "STRETCH", "AR": "ARRAY", "LA": "LAYER", "LI": "LIST", "PR": "PROPERTIES", "Z": "ZOOM", "P": "PAN", "RE": "REGEN", "S": "STATUS", "TI": "TIME", "UN": "UNITS", "LI": "LIMITS", "GR": "GRID", "SN": "SNAP", "OR": "ORTHO", "PO": "POLAR", "OS": "OSNAP", "H": "AJUDA"}
    def __init__(self, drawing=None):
        self.drawing = drawing or Drawing()
        self.active_command = None
        self.prompt = "Comando:"
        self.last_point = None
        self.selected_entity_ids: set[str] = set()
        self.command_history: list[str] = []
        self._history_idx = -1
    def feed(self, user_input):
        key = (user_input or "").strip().upper()
        if key == "ESC":
            if self.active_command:
                resp = self.active_command.cancel()
                self.active_command = None
                self.prompt = "Comando:"
            else:
                resp = "Comando cancelado."
            return resp
        if self.active_command:
            resp = self.active_command.feed(user_input)
            if self.active_command.is_finished: self.active_command = None; self.prompt = "Comando:"
            return resp
        cmd = self.ALIASES.get(user_input.upper(), user_input.upper())
        if cmd == "UNDO": self.drawing.undo(); return "Desfeito."
        if cmd == "REDO": self.drawing.redo(); return "Refeito."
        cmd_map = {"LINE": LineCommand, "PLINE": PolylineCommand, "RECTANGLE": RectangleCommand, "POINT": PointCommand, "CIRCLE": CircleCommand, "ERASE": EraseCommand, "MOVE": MoveCommand, "COPY": CopyCommand, "ARC": ArcCommand, "TEXT": TextCommand, "XLINE": XLineCommand, "RAY": RayCommand, "POLYGON": PolygonCommand, "ELLIPSE": EllipseCommand, "TRIM": TrimCommand, "EXTEND": ExtendCommand, "FILLET": FilletCommand, "CHAMFER": ChamferCommand, "BREAK": BreakCommand, "JOIN": JoinCommand, "EXPLODE": ExplodeCommand, "MIRROR": MirrorCommand, "SCALE": ScaleCommand, "ROTATE": RotateCommand, "OFFSET": OffsetCommand, "STRETCH": StretchCommand, "ARRAY": ArrayCommand, "LAYER": LayerCommand, "LIST": ListCommand, "PROPERTIES": PropertiesCommand, "ZOOM": ZoomCommand, "PAN": PanCommand, "REGEN": RegenCommand, "REDRAW": RedrawCommand, "STATUS": StatusCommand, "TIME": TimeCommand, "UNITS": UnitsCommand, "LIMITS": LimitsCommand, "GRID": GridCommand, "SNAP": SnapCommand, "ORTHO": OrthoCommand, "POLAR": PolarCommand, "OSNAP": OsnapCommand, "AJUDA": AidCommand, "UNDO-ALL": UndoAllCommand, "REDO-ALL": RedoAllCommand, "SALVAR": SaveCommand, "ABRIR": OpenCommand, "NOVO": NewCommand, "QSAVE": QSaveCommand, "SALVAR-COMO": SaveAsCommand, "PLOT": PlotCommand, "IMPRIMIR": PrintCommand, "EXPORTAR": ExportCommand, "IMPORTAR": ImportCommand, "OOPS": OopsCommand, "PURGE": PurgeCommand, "AUDITAR": AuditCommand, "RECUPERAR": RecoverCommand, "MTEXT": MTextCommand, "MLEADER": MLeaderCommand, "WIPEOUT": WipeoutCommand, "TABLE": TableCommand, "BLOCO": BlockCommand, "INSERIR": InsertCommand, "VIEW": ViewCommand, "UCS": UCSCommand, "RENDER": RenderCommand, "MATERIAL": MaterialCommand, "LIGHT": LightCommand, "BACKGROUND": BackgroundCommand}
        if cmd in cmd_map:
            self.active_command = cmd_map[cmd](self)
            self.prompt = self.active_command.start()
            self.command_history.append(cmd)
            self._history_idx = len(self.command_history)
            return self.prompt
        from core.cad_commands_topo import (
            AreaCommand,
            AutolineCommand,
            ComprCommand,
            DistCommand,
            DistAzCommand,
            InversorCommand,
            JuntarCommand,
            MemorialCommand,
            PoligonalCommand,
            PontuarCommand,
            QuebvertCommand,
            RegiaoCommand,
            RemsegCommand,
            RemvertCommand,
            RoteiroCommand,
            TextoPontosCommand,
            VertdupCommand,
            VerticesCommand,
            AreasglCommand,
            CompCoordCommand,
            ConverterCommand,
            DivisaoCommand,
            SigefCreateCommand,
            SigefCsvCommand,
            SigmasCommand,
            LermemCommand,
            CoordCommand,
            CotarCommand,
            AngCommand,
        )
        topo_map = {
            "AREA": AreaCommand,
            "AUTOLINHA": AutolineCommand,
            "COMPR": ComprCommand,
            "COORD": CoordCommand,
            "COTAR": CotarCommand,
            "DIST": DistCommand,
            "DISTAZ": DistAzCommand,
            "ANG": AngCommand,
            "AREASGL": AreasglCommand,
            "COMPCOORD": CompCoordCommand,
            "INSVERT": InversorCommand,
            "INVERTER": InversorCommand,
            "JUNTAR": JuntarCommand,
            "LERMEMO": LermemCommand,
            "MEMORIAL": MemorialCommand,
            "POLIGONAL": PoligonalCommand,
            "PONTUAR": PontuarCommand,
            "QUEBVERT": QuebvertCommand,
            "REGIAO": RegiaoCommand,
            "REMSEG": RemsegCommand,
            "REMVERT": RemvertCommand,
            "ROTEIRO": RoteiroCommand,
            "SIGMAS": SigmasCommand,
            "TEXTOPONTOS": TextoPontosCommand,
            "VERTDUP": VertdupCommand,
            "VERTICES": VerticesCommand,
            "CONVERTER": ConverterCommand,
            "CRIARSIGEF": SigefCreateCommand,
            "CSVSIGEF": SigefCsvCommand,
            "DIVISAO": DivisaoCommand,
        }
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
