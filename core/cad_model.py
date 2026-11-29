"""Modelo de dados de entidades e documento de desenho CAD."""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

@dataclass
class CadEntity:
    entity_id: str
    layer: str = "0"
    color: tuple[int, int, int] | None = None
    visible: bool = True

    def clone(self) -> CadEntity:
        return copy.deepcopy(self)

    def get_bounding_box(self) -> tuple[float, float, float, float] | None:
        raise NotImplementedError

    @property
    def geom_type(self) -> str:
        return type(self).__name__.replace("Entity", "").upper()

@dataclass
class PointEntity(CadEntity):
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def get_bounding_box(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.x, self.y)

@dataclass
class LineEntity(CadEntity):
    start: tuple[float, float, float] = (0.0, 0.0, 0.0)
    end: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def get_bounding_box(self) -> tuple[float, float, float, float]:
        xs = [self.start[0], self.end[0]]
        ys = [self.start[1], self.end[1]]
        return (min(xs), min(ys), max(xs), max(ys))

@dataclass
class PolylineEntity(CadEntity):
    vertices: list[tuple[float, float, float]] = field(default_factory=list)
    is_closed: bool = False

    @property
    def num_vertices(self) -> int:
        return len(self.vertices)

    def get_bounding_box(self) -> tuple[float, float, float, float] | None:
        if not self.vertices: return None
        xs = [v[0] for v in self.vertices]
        ys = [v[1] for v in self.vertices]
        return (min(xs), min(ys), max(xs), max(ys))

@dataclass
class CircleEntity(CadEntity):
    center: tuple[float, float, float] = (0.0, 0.0, 0.0)
    radius: float = 1.0

    def get_bounding_box(self) -> tuple[float, float, float, float]:
        cx, cy = self.center[0], self.center[1]
        r = abs(self.radius)
        return (cx - r, cy - r, cx + r, cy + r)

@dataclass
class ArcEntity(CadEntity):
    center: tuple[float, float, float] = (0.0, 0.0, 0.0)
    radius: float = 1.0
    start_angle: float = 0.0
    end_angle: float = 90.0

    def get_bounding_box(self) -> tuple[float, float, float, float]:
        cx, cy = self.center[0], self.center[1]
        r = abs(self.radius)
        return (cx - r, cy - r, cx + r, cy + r)

@dataclass
class TextEntity(CadEntity):
    text: str = ""
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    height: float = 2.5
    rotation_deg: float = 0.0

    def get_bounding_box(self) -> tuple[float, float, float, float]:
        px, py = self.position[0], self.position[1]
        approx_w = max(1.0, len(self.text) * self.height * 0.6)
        return (px, py, px + approx_w, py + self.height)

@dataclass
class CadLayerDef:
    name: str
    color_rgb: tuple[int, int, int] = (255, 255, 255)
    line_thickness: float = 1.0
    visible: bool = True
    locked: bool = False

class Drawing:
    def __init__(self) -> None:
        self.layers: dict[str, CadLayerDef] = {"0": CadLayerDef(name="0")}
        self.active_layer: str = "0"
        self.entities: list[CadEntity] = []
        self._entity_counter: int = 0
        self._undo_stack: list[list[CadEntity]] = []
        self._redo_stack: list[list[CadEntity]] = []
        self.max_undo_levels: int = 100

    def generate_id(self, prefix: str = "ENT") -> str:
        self._entity_counter += 1
        return f"{prefix}_{self._entity_counter}"

    def add_layer(self, name: str, color_rgb: tuple[int, int, int] = (255, 255, 255), line_thickness: float = 1.0) -> CadLayerDef:
        lay = CadLayerDef(name=name, color_rgb=color_rgb, line_thickness=line_thickness)
        self.layers[name] = lay
        return lay

    def set_active_layer(self, name: str) -> None:
        if name not in self.layers: self.add_layer(name)
        self.active_layer = name

    def push_undo_state(self) -> None:
        snapshot = [e.clone() for e in self.entities]
        self._undo_stack.append(snapshot)
        if len(self._undo_stack) > self.max_undo_levels: self._undo_stack.pop(0)
        self._redo_stack.clear()

    def undo(self) -> bool:
        if not self._undo_stack: return False
        self._redo_stack.append([e.clone() for e in self.entities])
        self.entities = self._undo_stack.pop()
        return True

    def redo(self) -> bool:
        if not self._redo_stack: return False
        self._undo_stack.append([e.clone() for e in self.entities])
        self.entities = self._redo_stack.pop()
        return True

    def add_entity(self, entity: CadEntity, record_undo: bool = True) -> CadEntity:
        if record_undo: self.push_undo_state()
        if not entity.layer: entity.layer = self.active_layer
        self.entities.append(entity)
        return entity

    def remove_entity(self, entity_id: str, record_undo: bool = True) -> bool:
        for idx, ent in enumerate(self.entities):
            if ent.entity_id == entity_id:
                if record_undo: self.push_undo_state()
                self.entities.pop(idx)
                return True
        return False

    def get_entity_by_id(self, entity_id: str) -> CadEntity | None:
        for ent in self.entities:
            if ent.entity_id == entity_id: return ent
        return None

    def clear(self, record_undo: bool = True) -> None:
        if not self.entities: return
        if record_undo: self.push_undo_state()
        self.entities.clear()

    def get_bounding_box(self) -> tuple[float, float, float, float] | None:
        min_x, min_y, max_x, max_y = float("inf"), float("inf"), float("-inf"), float("-inf")
        has_geom = False
        for ent in self.entities:
            if not ent.visible: continue
            bb = ent.get_bounding_box()
            if bb:
                has_geom = True
                min_x, min_y, max_x, max_y = min(min_x, bb[0]), min(min_y, bb[1]), max(max_x, bb[2]), max(max_y, bb[3])
        return (min_x, min_y, max_x, max_y) if has_geom else None
