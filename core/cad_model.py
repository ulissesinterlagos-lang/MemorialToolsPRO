"""Modelo de dados de entidades e documento de desenho CAD (core/cad_model.py).

Fornece a representacao orientada a objetos de entidades geometricas (Point, Line,
Polyline, Circle, Arc, Text) e a estrutura Drawing com gerenciamento de camadas,
selecao e controle de historico Undo/Redo atraves de copia profunda de estado.
Totalmente desacoplado de qualquer biblioteca de interface grafica.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence


# =============================================================================
# ENTIDADES CAD
# =============================================================================

@dataclass
class CadEntity:
    """Classe base para todas as entidades geometricas do CAD."""
    entity_id: str
    layer: str = "0"
    color: tuple[int, int, int] | None = None  # None = ByLayer
    visible: bool = True

    def clone(self) -> CadEntity:
        """Retorna uma copia independente da entidade."""
        return copy.deepcopy(self)

    def get_bounding_box(self) -> tuple[float, float, float, float] | None:
        """Retorna (min_x, min_y, max_x, max_y) ou None se sem extensao."""
        raise NotImplementedError

    @property
    def geom_type(self) -> str:
        """Retorna o tipo de geometria para fins de filtragem."""
        return type(self).__name__.replace("Entity", "").upper()


@dataclass
class PointEntity(CadEntity):
    """Entidade PONTO (Point)."""
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def get_bounding_box(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.x, self.y)


@dataclass
class LineEntity(CadEntity):
    """Entidade LINHA (Segmento de reta entre dois pontos)."""
    start: tuple[float, float, float] = (0.0, 0.0, 0.0)
    end: tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def length_2d(self) -> float:
        return math.hypot(self.end[0] - self.start[0], self.end[1] - self.start[1])

    @property
    def length_3d(self) -> float:
        return math.sqrt(
            (self.end[0] - self.start[0]) ** 2 +
            (self.end[1] - self.start[1]) ** 2 +
            (self.end[2] - self.start[2]) ** 2
        )

    def get_bounding_box(self) -> tuple[float, float, float, float]:
        xs = [self.start[0], self.end[0]]
        ys = [self.start[1], self.end[1]]
        return (min(xs), min(ys), max(xs), max(ys))


@dataclass
class PolylineEntity(CadEntity):
    """Entidade POLILINHA (Sequencia continua de vertices 2D/3D)."""
    vertices: list[tuple[float, float, float]] = field(default_factory=list)
    is_closed: bool = False

    @property
    def num_vertices(self) -> int:
        return len(self.vertices)

    @property
    def length_2d(self) -> float:
        if len(self.vertices) < 2:
            return 0.0
        tot = 0.0
        n = len(self.vertices)
        limit = n if self.is_closed else n - 1
        for i in range(limit):
            p1 = self.vertices[i]
            p2 = self.vertices[(i + 1) % n]
            tot += math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        return tot

    def get_bounding_box(self) -> tuple[float, float, float, float] | None:
        if not self.vertices:
            return None
        xs = [v[0] for v in self.vertices]
        ys = [v[1] for v in self.vertices]
        return (min(xs), min(ys), max(xs), max(ys))


@dataclass
class CircleEntity(CadEntity):
    """Entidade CIRCULO (Centro e raio)."""
    center: tuple[float, float, float] = (0.0, 0.0, 0.0)
    radius: float = 1.0

    @property
    def diameter(self) -> float:
        return self.radius * 2.0

    @property
    def circumference(self) -> float:
        return 2.0 * math.pi * self.radius

    @property
    def area(self) -> float:
        return math.pi * (self.radius ** 2)

    def get_bounding_box(self) -> tuple[float, float, float, float]:
        cx, cy = self.center[0], self.center[1]
        r = abs(self.radius)
        return (cx - r, cy - r, cx + r, cy + r)


@dataclass
class ArcEntity(CadEntity):
    """Entidade ARCO (Centro, raio, angulo inicial e angulo final em graus)."""
    center: tuple[float, float, float] = (0.0, 0.0, 0.0)
    radius: float = 1.0
    start_angle_deg: float = 0.0
    end_angle_deg: float = 90.0

    def get_bounding_box(self) -> tuple[float, float, float, float]:
        cx, cy = self.center[0], self.center[1]
        r = abs(self.radius)
        return (cx - r, cy - r, cx + r, cy + r)


@dataclass
class TextEntity(CadEntity):
    """Entidade TEXTO."""
    text: str = ""
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    height: float = 2.5
    rotation_deg: float = 0.0

    def get_bounding_box(self) -> tuple[float, float, float, float]:
        px, py = self.position[0], self.position[1]
        approx_w = max(1.0, len(self.text) * self.height * 0.6)
        return (px, py, px + approx_w, py + self.height)


# =============================================================================
# CAMADAS E DOCUMENTO DE DESENHO
# =============================================================================

@dataclass
class CadLayerDef:
    """Definicao de propriedades de uma camada (Layer)."""
    name: str
    color_rgb: tuple[int, int, int] = (255, 255, 255)
    line_thickness: float = 1.0
    visible: bool = True
    locked: bool = False


class Drawing:
    """Documento de desenho CAD mantendo entidades, camadas e pilha de Undo/Redo."""

    def __init__(self) -> None:
        self.layers: dict[str, CadLayerDef] = {
            "0": CadLayerDef(name="0", color_rgb=(255, 255, 255), line_thickness=1.0)
        }
        self.active_layer: str = "0"
        self.entities: list[CadEntity] = []
        self._entity_counter: int = 0

        # Pilhas de histórico com snapshots profundos
        self._undo_stack: list[list[CadEntity]] = []
        self._redo_stack: list[list[CadEntity]] = []
        self.max_undo_levels: int = 100

    def generate_id(self, prefix: str = "ENT") -> str:
        """Gera um identificador sequencial unico no desenho."""
        self._entity_counter += 1
        return f"{prefix}_{self._entity_counter}"

    def add_layer(
        self,
        name: str,
        color_rgb: tuple[int, int, int] = (255, 255, 255),
        line_thickness: float = 1.0,
    ) -> CadLayerDef:
        """Cria ou atualiza uma camada."""
        lay = CadLayerDef(name=name, color_rgb=color_rgb, line_thickness=line_thickness)
        self.layers[name] = lay
        return lay

    def set_active_layer(self, name: str) -> None:
        """Define a camada atual de trabalho, criando-a se necessario."""
        if name not in self.layers:
            self.add_layer(name)
        self.active_layer = name

    def push_undo_state(self) -> None:
        """Salva uma foto do estado atual das entidades antes de uma operacao de edicao."""
        snapshot = [e.clone() for e in self.entities]
        self._undo_stack.append(snapshot)
        if len(self._undo_stack) > self.max_undo_levels:
            self._undo_stack.pop(0)
        # Qualquer nova acao limpa a pilha de redo
        self._redo_stack.clear()

    def undo(self) -> bool:
        """Desfaz a ultima acao de desenho ou modificacao."""
        if not self._undo_stack:
            return False

        # Guarda estado atual no redo
        current_state = [e.clone() for e in self.entities]
        self._redo_stack.append(current_state)

        # Restaura estado anterior
        previous_state = self._undo_stack.pop()
        self.entities = previous_state
        return True

    def redo(self) -> bool:
        """Refaz a acao desfeita anteriormente."""
        if not self._redo_stack:
            return False

        # Guarda estado atual no undo
        current_state = [e.clone() for e in self.entities]
        self._undo_stack.append(current_state)

        # Restaura estado do redo
        next_state = self._redo_stack.pop()
        self.entities = next_state
        return True

    def add_entity(self, entity: CadEntity, record_undo: bool = True) -> CadEntity:
        """Adiciona uma entidade ao desenho."""
        if record_undo:
            self.push_undo_state()
        if not entity.layer:
            entity.layer = self.active_layer
        self.entities.append(entity)
        return entity

    def remove_entity(self, entity_id: str, record_undo: bool = True) -> bool:
        """Remove entidade do desenho por ID."""
        target_idx = -1
        for idx, ent in enumerate(self.entities):
            if ent.entity_id == entity_id:
                target_idx = idx
                break

        if target_idx >= 0:
            if record_undo:
                self.push_undo_state()
            self.entities.pop(target_idx)
            return True
        return False

    def remove_entities(self, entity_ids: Sequence[str], record_undo: bool = True) -> int:
        """Remove multiplas entidades por seus IDs."""
        id_set = set(entity_ids)
        to_remove = [e for e in self.entities if e.entity_id in id_set]
        if not to_remove:
            return 0

        if record_undo:
            self.push_undo_state()

        self.entities = [e for e in self.entities if e.entity_id not in id_set]
        return len(to_remove)

    def get_entity_by_id(self, entity_id: str) -> CadEntity | None:
        """Busca entidade por seu identificador unico."""
        for ent in self.entities:
            if ent.entity_id == entity_id:
                return ent
        return None

    def clear(self, record_undo: bool = True) -> None:
        """Limpa todas as entidades do desenho."""
        if not self.entities:
            return
        if record_undo:
            self.push_undo_state()
        self.entities.clear()

    def get_bounding_box(self) -> tuple[float, float, float, float] | None:
        """Calcula o envelope global (bounding box) de todas as entidades visiveis."""
        min_x, min_y, max_x, max_y = float("inf"), float("inf"), float("-inf"), float("-inf")
        has_geom = False

        for ent in self.entities:
            lay = self.layers.get(ent.layer)
            if (lay and not lay.visible) or not ent.visible:
                continue

            bb = ent.get_bounding_box()
            if bb is not None:
                has_geom = True
                min_x = min(min_x, bb[0])
                min_y = min(min_y, bb[1])
                max_x = max(max_x, bb[2])
                max_y = max(max_y, bb[3])

        return (min_x, min_y, max_x, max_y) if has_geom else None
