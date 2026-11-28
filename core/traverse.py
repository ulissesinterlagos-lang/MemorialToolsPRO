"""Modulo de calculo e ajustamento de poligonais topograficas (ABNT NBR 13133).

Suporta:
1. Tipos de poligonal:
   - Poligonal Fechada (Closed Traverse)
   - Poligonal Enquadrada (Framed / Enclosed Traverse)
   - Poligonal Aberta (Open Traverse)
2. Tipos de angulo observado:
   - Angulos Internos / Externos
   - Angulos a Direita / Esquerda (a partir da Re)
   - Deflexoes a Direita / Esquerda
   - Azimute direto transmitido
3. Verificacao de Tolerancias Normativas (ABNT NBR 13133):
   - Classe 1 (Alta Precisao)
   - Classe 2 (Media Precisao)
   - Classe 3 (Baixa Precisao)
   - Tolerancias customizadas
4. Metodos de Compensacao / Ajustamento Linear:
   - Regra de Bowditch (Proporcional a distancia dos lados)
   - Regra do Transito (Proporcional às projeçoes absolutas dE/dN)
   - Sem compensacao (Nenhum)
5. Calculo de Irradiacoes vinculadas às estacoes da poligonal.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Sequence

import numpy as np

from core.geodesy import calculate_azimuth
from core.importers_points import RawObservation, StationOccupation, TopoPoint, reduce_tacheometry


class TraverseType(str, Enum):
    """Tipo de poligonal topografica."""
    CLOSED = "CLOSED"     # Fechada (parte de E1 e fecha em E1)
    FRAMED = "FRAMED"     # Enquadrada (parte de ponto conhecido A e fecha em ponto conhecido B)
    OPEN = "OPEN"         # Aberta (sem fechamento angular ou linear)


class AngleType(str, Enum):
    """Tipo de angulo medido nas estacoes da poligonal."""
    INTERNAL = "INTERNAL"                 # Angulo interno do poligono
    EXTERNAL = "EXTERNAL"                 # Angulo externo do poligono
    RIGHT_ANGLE = "RIGHT_ANGLE"           # Angulo a direita (medido a partir da re no sentido horario)
    LEFT_ANGLE = "LEFT_ANGLE"             # Angulo a esquerda (medido a partir da re no sentido anti-horario)
    DEFLECTION_RIGHT = "DEFLECTION_RIGHT" # Deflexao a direita
    DEFLECTION_LEFT = "DEFLECTION_LEFT"   # Deflexao a esquerda
    AZIMUTH = "AZIMUTH"                   # Azimute direto do segmento


class TraversePrecisionClass(str, Enum):
    """Classes de precisao de poligonais topograficas segundo ABNT NBR 13133."""
    CLASSE_1_ALTA = "CLASSE_1_ALTA"   # Tol. Angular: 15" * sqrt(N), Tol. Linear: 1 : 10.000
    CLASSE_2_MEDIA = "CLASSE_2_MEDIA"  # Tol. Angular: 30" * sqrt(N), Tol. Linear: 1 : 5.000
    CLASSE_3_BAIXA = "CLASSE_3_BAIXA"  # Tol. Angular: 60" * sqrt(N), Tol. Linear: 1 : 2.000
    CUSTOM = "CUSTOM"                 # Tolerancias fornecidas pelo usuario


class AdjustmentMethod(str, Enum):
    """Metodo de compensacao/ajustamento dos erros lineares."""
    BOWDITCH = "BOWDITCH"  # Regra de Bowditch / Bssell (proporcional à distancia dos lados)
    TRANSIT = "TRANSIT"    # Regra do Transito (proporcional às projecoes dE e dN absolutas)
    NONE = "NONE"          # Sem ajustamento linear (projecoes brutas)


@dataclass
class StationObservation:
    """Registro de observacao de estacao da poligonal."""
    station_name: str
    obs_angle_deg: float                  # Angulo lido na estacao (graus decimais)
    horizontal_distance: float = 0.0      # Distancia horizontal ate a proxima estacao (m)
    slope_distance: float | None = None   # Distancia inclinada (se distancia horizontal nao informada)
    vz_deg: float = 90.0                  # Angulo zenital (graus decimais, padrao 90 deg)
    hi: float = 0.0                       # Altura do instrumento (m)
    hr: float = 0.0                       # Altura do alvo/prisma (m)
    angle_type: AngleType = AngleType.INTERNAL
    description: str = ""
    radiations: list[RawObservation] = field(default_factory=list)

    def get_effective_horizontal_distance(self) -> float:
        """Retorna a distancia horizontal efetiva (calculada via SD * sin(Vz) se SD estiver presente)."""
        if self.slope_distance is not None and self.slope_distance > 0:
            vz_rad = math.radians(self.vz_deg)
            return float(self.slope_distance * math.sin(vz_rad))
        return float(self.horizontal_distance)

    def get_height_difference(self) -> float:
        """Calcula a diferenca de nivel no segmento (SD * cos(Vz) + hi - hr)."""
        if self.slope_distance is not None and self.slope_distance > 0:
            vz_rad = math.radians(self.vz_deg)
            return float(self.slope_distance * math.cos(vz_rad) + self.hi - self.hr)
        return float(self.hi - self.hr)


@dataclass
class TraverseSetup:
    """Configuracao de entrada para o calculo da poligonal topografica."""
    traverse_type: TraverseType
    start_station_name: str
    start_easting: float
    start_northing: float
    start_elevation: float = 0.0
    initial_azimuth: float = 0.0          # Azimute inicial de partida (RE -> E1 ou E1 -> E2)
    end_station_name: str | None = None   # Obrigatorio para Poligonal Enquadrada
    end_easting: float | None = None     # Obrigatorio para Poligonal Enquadrada
    end_northing: float | None = None    # Obrigatorio para Poligonal Enquadrada
    end_elevation: float | None = None   # Opcional para Poligonal Enquadrada
    final_azimuth: float | None = None   # Azimute de fechamento (para Enquadrada)
    observations: list[StationObservation] = field(default_factory=list)
    precision_class: TraversePrecisionClass = TraversePrecisionClass.CLASSE_2_MEDIA
    custom_angular_tol_sec: float | None = None   # Tolerancia angular em segundos (a * sqrt(N))
    custom_linear_ratio: float | None = None      # Tolerancia linear (ex: 5000.0 para 1:5000)
    is_clockwise_traversal: bool = True           # Sentido de percurso dos angulos internos (horario)


@dataclass
class TraverseSegmentResult:
    """Resultado detalhado do calculo de um segmento da poligonal."""
    from_station: str
    to_station: str
    observed_angle_deg: float
    corrected_angle_deg: float
    azimuth_deg: float
    distance: float
    delta_e_raw: float
    delta_n_raw: float
    delta_z_raw: float
    corr_e: float
    corr_n: float
    delta_e_adj: float
    delta_n_adj: float


@dataclass
class TraverseResult:
    """Resultado completo do calculo, tolerancias e ajustamento da poligonal."""
    traverse_type: TraverseType
    num_stations: int
    perimeter: float
    sum_observed_angles_deg: float
    sum_theoretical_angles_deg: float
    angular_misclosure_sec: float          # Erro angular em segundos
    angular_tolerance_sec: float           # Tolerancia angular em segundos
    is_angular_acceptable: bool
    linear_misclosure_e: float             # Erro de fechamento em Este (dE em metros)
    linear_misclosure_n: float             # Erro de fechamento em Norte (dN em metros)
    linear_misclosure_total: float         # Erro linear absoluto e_l = sqrt(dE^2 + dN^2)
    relative_precision_ratio: float        # K na proporcao 1 : K (K = Perimetro / e_l)
    linear_tolerance_m: float              # Tolerancia linear em metros
    is_linear_acceptable: bool
    adjustment_method: AdjustmentMethod
    segments: list[TraverseSegmentResult]
    adjusted_stations: list[TopoPoint]
    adjusted_radiations: list[TopoPoint]
    warnings: list[str] = field(default_factory=list)


# =============================================================================
# HELPER FUNCTIONS - TOLERÂNCIAS NORMATIVAS (ABNT NBR 13133)
# =============================================================================

def get_angular_tolerance_sec(
    num_stations: int,
    precision_class: TraversePrecisionClass,
    custom_sec: float | None = None,
) -> float:
    """Calcula a tolerancia angular maxima em segundos conforme ABNT NBR 13133.

    Formula: T_a = a * sqrt(N)
    - Classe 1: a = 15"
    - Classe 2: a = 30"
    - Classe 3: a = 60"
    """
    if num_stations <= 0:
        return 0.0

    if precision_class == TraversePrecisionClass.CUSTOM:
        factor = custom_sec if custom_sec is not None else 30.0
    elif precision_class == TraversePrecisionClass.CLASSE_1_ALTA:
        factor = 15.0
    elif precision_class == TraversePrecisionClass.CLASSE_3_BAIXA:
        factor = 60.0
    else:  # CLASSE_2_MEDIA (padrao)
        factor = 30.0

    return float(factor * math.sqrt(num_stations))


def get_linear_tolerance_ratio(
    precision_class: TraversePrecisionClass,
    custom_ratio: float | None = None,
) -> float:
    """Retorna o divisor K da precisao relativa minima 1 : K segundo ABNT NBR 13133.

    - Classe 1: K = 10.000 (1 : 10.000)
    - Classe 2: K = 5.000  (1 : 5.000)
    - Classe 3: K = 2.000  (1 : 2.000)
    """
    if precision_class == TraversePrecisionClass.CUSTOM:
        return custom_ratio if custom_ratio is not None else 5000.0
    elif precision_class == TraversePrecisionClass.CLASSE_1_ALTA:
        return 10000.0
    elif precision_class == TraversePrecisionClass.CLASSE_3_BAIXA:
        return 2000.0
    else:  # CLASSE_2_MEDIA
        return 5000.0


def normalize_angle_360(angle_deg: float) -> float:
    """Normaliza angulo para a faixa [0, 360) graus."""
    return angle_deg % 360.0


def normalize_angle_180(angle_deg: float) -> float:
    """Normaliza angulo para a faixa (-180, 180] graus."""
    ang = angle_deg % 360.0
    if ang > 180.0:
        ang -= 360.0
    elif ang <= -180.0:
        ang += 360.0
    return ang


# =============================================================================
# MOTOR PRINCIPAL DE CÁLCULO E AJUSTAMENTO
# =============================================================================

def calculate_traverse(
    setup: TraverseSetup,
    adjustment_method: AdjustmentMethod = AdjustmentMethod.BOWDITCH,
) -> TraverseResult:
    """Executa o calculo, distribuicao de erro angular e compensacao linear de uma poligonal.

    Atende rigorosamente às prescricoes da norma ABNT NBR 13133.
    """
    obs_list = setup.observations
    n_obs = len(obs_list)
    warnings: list[str] = []

    if n_obs == 0:
        raise ValueError("A poligonal deve possuir pelo menos uma observacao de estacao.")

    if setup.traverse_type == TraverseType.CLOSED and n_obs < 3:
        raise ValueError("Uma poligonal fechada requer no minimo 3 estacoes.")

    if setup.traverse_type == TraverseType.FRAMED:
        if setup.end_easting is None or setup.end_northing is None:
            raise ValueError("Poligonal enquadrada exige coordenadas finais (end_easting, end_northing).")
        if setup.final_azimuth is None:
            warnings.append("Azimute final de fechamento nao informado para poligonal enquadrada; fechamento angular omitido.")

    # 1. PERÍMETRO E DISTÂNCIAS HORIZONTAIS
    distances = [obs.get_effective_horizontal_distance() for obs in obs_list]
    perimeter = float(sum(distances))

    if perimeter <= 1e-6:
        raise ValueError("O perimetro total da poligonal nao pode ser nulo.")

    # 2. VERIFICAÇÃO E DISTRIBUIÇÃO DO ERRO ANGULAR
    sum_obs_angles = float(sum(obs.obs_angle_deg for obs in obs_list))
    sum_theo_angles = 0.0
    angular_error_sec = 0.0
    corr_angle_per_station_deg = 0.0

    angular_tol_sec = get_angular_tolerance_sec(
        num_stations=n_obs,
        precision_class=setup.precision_class,
        custom_sec=setup.custom_angular_tol_sec,
    )

    if setup.traverse_type == TraverseType.CLOSED:
        first_angle_type = obs_list[0].angle_type
        if first_angle_type == AngleType.INTERNAL:
            sum_theo_angles = (n_obs - 2) * 180.0
            angular_error_deg = sum_obs_angles - sum_theo_angles
            angular_error_sec = angular_error_deg * 3600.0
            corr_angle_per_station_deg = - (angular_error_deg / n_obs)
        elif first_angle_type == AngleType.EXTERNAL:
            sum_theo_angles = (n_obs + 2) * 180.0
            angular_error_deg = sum_obs_angles - sum_theo_angles
            angular_error_sec = angular_error_deg * 3600.0
            corr_angle_per_station_deg = - (angular_error_deg / n_obs)
        else:
            # Para angulos a direita/esquerda ou deflexoes, propaga o azimute bruto e compara com o inicial
            az_tmp = setup.initial_azimuth
            for obs in obs_list:
                az_tmp = _propagate_single_azimuth(
                    current_az=az_tmp,
                    angle_deg=obs.obs_angle_deg,
                    angle_type=obs.angle_type,
                    is_clockwise=setup.is_clockwise_traversal,
                )
            diff_az = normalize_angle_180(az_tmp - setup.initial_azimuth)
            angular_error_sec = diff_az * 3600.0
            corr_angle_per_station_deg = - (diff_az / n_obs)
            sum_theo_angles = sum_obs_angles - diff_az

    elif setup.traverse_type == TraverseType.FRAMED:
        if setup.final_azimuth is not None:
            az_tmp = setup.initial_azimuth
            for obs in obs_list:
                az_tmp = _propagate_single_azimuth(
                    current_az=az_tmp,
                    angle_deg=obs.obs_angle_deg,
                    angle_type=obs.angle_type,
                    is_clockwise=setup.is_clockwise_traversal,
                )
            diff_az = normalize_angle_180(az_tmp - setup.final_azimuth)
            angular_error_sec = diff_az * 3600.0
            corr_angle_per_station_deg = - (diff_az / n_obs)
            sum_theo_angles = sum_obs_angles - diff_az
        else:
            sum_theo_angles = sum_obs_angles

    else:  # OPEN
        sum_theo_angles = sum_obs_angles
        angular_error_sec = 0.0
        corr_angle_per_station_deg = 0.0

    is_angular_acceptable = abs(angular_error_sec) <= angular_tol_sec if setup.traverse_type != TraverseType.OPEN else True

    if not is_angular_acceptable:
        warnings.append(
            f"Erro de fechamento angular ({angular_error_sec:.1f}\") excede a tolerancia normativa "
            f"({angular_tol_sec:.1f}\") da NBR 13133."
        )

    # 3. PROPAGAÇÃO DE AZIMUTES E CÁLCULO DAS PROJEÇÕES BRUTAS (dE, dN)
    corrected_angles: list[float] = []
    azimuths: list[float] = []
    delta_e_raw_list: list[float] = []
    delta_n_raw_list: list[float] = []
    delta_z_raw_list: list[float] = []

    current_az = setup.initial_azimuth

    for idx, obs in enumerate(obs_list):
        c_angle = obs.obs_angle_deg + corr_angle_per_station_deg
        corrected_angles.append(c_angle)

        if idx == 0 and obs.angle_type == AngleType.AZIMUTH:
            current_az = c_angle
        elif idx == 0 and setup.traverse_type in (TraverseType.CLOSED, TraverseType.OPEN) and obs.angle_type in (AngleType.INTERNAL, AngleType.EXTERNAL):
            # No primeiro trecho de angulo interno, a partida e dada por initial_azimuth
            current_az = setup.initial_azimuth
        else:
            current_az = _propagate_single_azimuth(
                current_az=current_az,
                angle_deg=c_angle,
                angle_type=obs.angle_type,
                is_clockwise=setup.is_clockwise_traversal,
            )

        azimuths.append(current_az)

        dist = obs.get_effective_horizontal_distance()
        az_rad = math.radians(current_az)

        de = dist * math.sin(az_rad)
        dn = dist * math.cos(az_rad)
        dz = obs.get_height_difference()

        delta_e_raw_list.append(de)
        delta_n_raw_list.append(dn)
        delta_z_raw_list.append(dz)

    # 4. CÁLCULO DOS ERROS DE FECHAMENTO LINEAR (dE, dN, e_l)
    sum_de_raw = float(sum(delta_e_raw_list))
    sum_dn_raw = float(sum(delta_n_raw_list))

    if setup.traverse_type == TraverseType.CLOSED:
        target_de = 0.0
        target_dn = 0.0
    elif setup.traverse_type == TraverseType.FRAMED:
        target_de = setup.end_easting - setup.start_easting
        target_dn = setup.end_northing - setup.start_northing
    else:  # OPEN
        target_de = sum_de_raw
        target_dn = sum_dn_raw

    misclosure_e = sum_de_raw - target_de
    misclosure_n = sum_dn_raw - target_dn
    misclosure_total = math.hypot(misclosure_e, misclosure_n)

    if misclosure_total > 1e-9:
        rel_precision_ratio = float(perimeter / misclosure_total)
    else:
        rel_precision_ratio = 999999.0  # Precisao perfeita sem erro

    min_required_ratio = get_linear_tolerance_ratio(
        precision_class=setup.precision_class,
        custom_ratio=setup.custom_linear_ratio,
    )

    linear_tolerance_m = perimeter / min_required_ratio
    is_linear_acceptable = misclosure_total <= linear_tolerance_m if setup.traverse_type != TraverseType.OPEN else True

    if not is_linear_acceptable and setup.traverse_type != TraverseType.OPEN:
        warnings.append(
            f"Erro linear de fechamento ({misclosure_total:.3f} m, 1:{rel_precision_ratio:.0f}) excede a tolerancia "
            f"normativa da NBR 13133 (1:{min_required_ratio:.0f}, max {linear_tolerance_m:.3f} m)."
        )

    # 5. COMPENSAÇÃO LINEAR (BOWDITCH / TRANSIT / NONE)
    corr_e_list = [0.0] * n_obs
    corr_n_list = [0.0] * n_obs

    if setup.traverse_type != TraverseType.OPEN and adjustment_method != AdjustmentMethod.NONE and misclosure_total > 1e-9:
        if adjustment_method == AdjustmentMethod.BOWDITCH:
            for i in range(n_obs):
                corr_e_list[i] = - misclosure_e * (distances[i] / perimeter)
                corr_n_list[i] = - misclosure_n * (distances[i] / perimeter)

        elif adjustment_method == AdjustmentMethod.TRANSIT:
            abs_de_sum = float(sum(abs(de) for de in delta_e_raw_list))
            abs_dn_sum = float(sum(abs(dn) for dn in delta_n_raw_list))

            for i in range(n_obs):
                if abs_de_sum > 1e-9:
                    corr_e_list[i] = - misclosure_e * (abs(delta_e_raw_list[i]) / abs_de_sum)
                if abs_dn_sum > 1e-9:
                    corr_n_list[i] = - misclosure_n * (abs(delta_n_raw_list[i]) / abs_dn_sum)

    # 6. MONTAGEM DAS ESTAÇÕES E IRRADIAÇÕES AJUSTADAS
    segments_result: list[TraverseSegmentResult] = []
    adjusted_stations: list[TopoPoint] = []

    # Primeira estacao de partida
    st_curr_name = obs_list[0].station_name
    curr_e = setup.start_easting
    curr_n = setup.start_northing
    curr_z = setup.start_elevation

    adjusted_stations.append(
        TopoPoint(
            name=st_curr_name,
            easting=curr_e,
            northing=curr_n,
            elevation=curr_z,
            description=obs_list[0].description or "Estacao Inicial Poligonal",
            code_type="EST",
            source="TRAVERSE",
        )
    )

    adjusted_radiations: list[TopoPoint] = []

    for i in range(n_obs):
        obs = obs_list[i]
        next_st_name = obs_list[(i + 1) % n_obs].station_name if i < n_obs - 1 else (
            setup.end_station_name or (obs_list[0].station_name if setup.traverse_type == TraverseType.CLOSED else f"E_{n_obs+1}")
        )

        de_adj = delta_e_raw_list[i] + corr_e_list[i]
        dn_adj = delta_n_raw_list[i] + corr_n_list[i]

        seg = TraverseSegmentResult(
            from_station=obs.station_name,
            to_station=next_st_name,
            observed_angle_deg=obs.obs_angle_deg,
            corrected_angle_deg=corrected_angles[i],
            azimuth_deg=azimuths[i],
            distance=distances[i],
            delta_e_raw=delta_e_raw_list[i],
            delta_n_raw=delta_n_raw_list[i],
            delta_z_raw=delta_z_raw_list[i],
            corr_e=corr_e_list[i],
            corr_n=corr_n_list[i],
            delta_e_adj=de_adj,
            delta_n_adj=dn_adj,
        )
        segments_result.append(seg)

        # Atualiza coordenada da proxima estacao
        curr_e += de_adj
        curr_n += dn_adj
        curr_z += delta_z_raw_list[i]

        # Nao adiciona repetida a primeira estacao na volta da poligonal fechada
        if i < n_obs - 1 or setup.traverse_type != TraverseType.CLOSED:
            adjusted_stations.append(
                TopoPoint(
                    name=next_st_name,
                    easting=curr_e,
                    northing=curr_n,
                    elevation=curr_z,
                    description=obs.description or f"Estacao {next_st_name}",
                    code_type="EST",
                    source="TRAVERSE",
                )
            )

        # Processa irradiacoes da estacao atual
        if obs.radiations:
            if obs.angle_type == AngleType.AZIMUTH:
                bs_az = 0.0
                bs_circ = 0.0
            else:
                if i == 0:
                    bs_az = (setup.initial_azimuth + 180.0) % 360.0 if setup.traverse_type != TraverseType.CLOSED else (azimuths[-1] + 180.0) % 360.0
                else:
                    bs_az = (azimuths[i - 1] + 180.0) % 360.0
                bs_circ = 0.0

            st_occ = StationOccupation(
                station_name=obs.station_name,
                easting=adjusted_stations[i].easting,
                northing=adjusted_stations[i].northing,
                elevation=adjusted_stations[i].elevation,
                hi=obs.hi,
                backsight_name="",
                backsight_azimuth=bs_az,
                backsight_circle=bs_circ,
            )
            for rad_obs in obs.radiations:
                rad_pt = reduce_tacheometry(st_occ, rad_obs)
                rad_pt.source = "TRAVERSE_RADIATION"
                adjusted_radiations.append(rad_pt)

    return TraverseResult(
        traverse_type=setup.traverse_type,
        num_stations=n_obs,
        perimeter=perimeter,
        sum_observed_angles_deg=sum_obs_angles,
        sum_theoretical_angles_deg=sum_theo_angles,
        angular_misclosure_sec=angular_error_sec,
        angular_tolerance_sec=angular_tol_sec,
        is_angular_acceptable=is_angular_acceptable,
        linear_misclosure_e=misclosure_e,
        linear_misclosure_n=misclosure_n,
        linear_misclosure_total=misclosure_total,
        relative_precision_ratio=rel_precision_ratio,
        linear_tolerance_m=linear_tolerance_m,
        is_linear_acceptable=is_linear_acceptable,
        adjustment_method=adjustment_method,
        segments=segments_result,
        adjusted_stations=adjusted_stations,
        adjusted_radiations=adjusted_radiations,
        warnings=warnings,
    )


def _propagate_single_azimuth(
    current_az: float,
    angle_deg: float,
    angle_type: AngleType,
    is_clockwise: bool = True,
) -> float:
    """Calcula o proximo azimute a partir do azimute atual e do angulo observado na estacao."""
    if angle_type == AngleType.AZIMUTH:
        return normalize_angle_360(angle_deg)

    elif angle_type == AngleType.DEFLECTION_RIGHT:
        return normalize_angle_360(current_az + angle_deg)

    elif angle_type == AngleType.DEFLECTION_LEFT:
        return normalize_angle_360(current_az - angle_deg)

    elif angle_type == AngleType.RIGHT_ANGLE:
        # Angulo medido no sentido horario a partir da re (Visando a re = Az - 180)
        re_az = current_az + 180.0
        return normalize_angle_360(re_az + angle_deg)

    elif angle_type == AngleType.LEFT_ANGLE:
        # Angulo medido no sentido anti-horario a partir da re
        re_az = current_az + 180.0
        return normalize_angle_360(re_az - angle_deg)

    elif angle_type == AngleType.INTERNAL:
        if is_clockwise:
            return normalize_angle_360(current_az + 180.0 - angle_deg)
        else:
            return normalize_angle_360(current_az - 180.0 + angle_deg)

    elif angle_type == AngleType.EXTERNAL:
        if is_clockwise:
            return normalize_angle_360(current_az - 180.0 + angle_deg)
        else:
            return normalize_angle_360(current_az + 180.0 - angle_deg)

    return normalize_angle_360(current_az)
