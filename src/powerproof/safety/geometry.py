"""PCB geometry conversion and distance helpers.

We use Shapely for robust 2-D distances between copper shapes.  The checker
does not need a live EDA session; it consumes a portable ``PcbSnapshot``.
"""

from __future__ import annotations

from math import cos, radians, sin
from typing import Iterable

from shapely.geometry import LineString, Point as ShapelyPoint, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely import affinity

from ..models import PcbObject, PcbSnapshot, PadGeometry, Point, TrackGeometry, ViaGeometry


UNIT_TO_MM = {"mm": 1.0, "mil": 0.0254}


def _scale(value: float, units: str) -> float:
    return float(value) * UNIT_TO_MM[units]


def _rect_geometry(geom: PadGeometry, units: str) -> BaseGeometry:
    w = _scale(geom.w or 0.0, units)
    h = _scale(geom.h or 0.0, units)
    if w <= 0 or h <= 0:
        raise ValueError("rect pad requires positive w and h")
    shape = box(-w / 2.0, -h / 2.0, w / 2.0, h / 2.0)
    if geom.rotation_deg:
        shape = affinity.rotate(shape, -geom.rotation_deg, origin=(0, 0))
    return affinity.translate(shape, _scale(geom.x, units), _scale(geom.y, units))


def _polygon_geometry(geom: PadGeometry, units: str) -> BaseGeometry:
    if not geom.points or len(geom.points) < 3:
        raise ValueError("polygon pad requires at least three points")
    points = [(_scale(p.x, units), _scale(p.y, units)) for p in geom.points]
    return Polygon(points)


def object_geometry(obj: PcbObject, units: str) -> BaseGeometry:
    geom = obj.geometry
    if isinstance(geom, PadGeometry):
        if geom.kind == "circle":
            if geom.r is None or geom.r <= 0:
                raise ValueError("circle pad requires positive r")
            return ShapelyPoint(_scale(geom.x, units), _scale(geom.y, units)).buffer(
                _scale(geom.r, units)
            )
        if geom.kind == "rect":
            return _rect_geometry(geom, units)
        if geom.kind == "polygon":
            return _polygon_geometry(geom, units)
        raise ValueError(f"unsupported pad geometry: {geom.kind}")
    if isinstance(geom, TrackGeometry):
        if len(geom.points) < 2:
            raise ValueError("track requires at least two points")
        line = LineString([(_scale(p.x, units), _scale(p.y, units)) for p in geom.points])
        return line.buffer(_scale(geom.width, units) / 2.0, cap_style="round", join_style="round")
    if isinstance(geom, ViaGeometry):
        return ShapelyPoint(_scale(geom.x, units), _scale(geom.y, units)).buffer(
            _scale(geom.diameter, units) / 2.0
        )
    raise ValueError(f"unsupported PCB geometry: {type(geom).__name__}")


def board_polygon(snapshot: PcbSnapshot) -> BaseGeometry | None:
    if len(snapshot.board_outline) < 3:
        return None
    points = [
        (_scale(p.x, snapshot.units), _scale(p.y, snapshot.units))
        for p in snapshot.board_outline
    ]
    return Polygon(points)


def ready_objects(snapshot: PcbSnapshot) -> list[tuple[PcbObject, BaseGeometry]]:
    result: list[tuple[PcbObject, BaseGeometry]] = []
    for obj in snapshot.objects:
        if obj.kind == "slot":
            continue
        try:
            geom = object_geometry(obj, snapshot.units)
        except ValueError:
            continue
        if not geom.is_empty:
            result.append((obj, geom))
    return result


def distance_mm(a: BaseGeometry, b: BaseGeometry) -> float:
    return float(a.distance(b))


def points_mm(points: Iterable[Point], units: str) -> list[tuple[float, float]]:
    return [(_scale(p.x, units), _scale(p.y, units)) for p in points]

