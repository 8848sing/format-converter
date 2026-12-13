# -*- coding: utf-8 -*-
"""format_ext.geo — 地理矢量数据互转。

GeoJSON / KML / GPX 三种格式互相转换，也可以导出成 CSV（点要素一行一条，
非点要素把完整几何写进 WKT 列）。内部统一成 GeoJSON 的 Feature 结构，
不依赖 GDAL，安装包里不用再塞几百 MB 的 GIS 依赖。
"""
from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .common import ConvertError, read_text, unique_out, write_text

GEO_EXTS = (".geojson", ".kml", ".gpx", ".json")
GEO_TARGETS = ("geojson", "kml", "gpx")


def _feature(geometry: dict, properties: dict | None = None) -> dict:
    return {"type": "Feature", "geometry": geometry, "properties": properties or {}}


def _coords_from_text(text: str) -> list:
    points = []
    for chunk in (text or "").replace("\n", " ").split():
        parts = chunk.split(",")
        if len(parts) >= 2:
            try:
                points.append([float(parts[0]), float(parts[1])])
            except ValueError:
                continue
    return points


def _close_ring(points: list) -> list:
    if len(points) >= 3 and points[0][:2] != points[-1][:2]:
        points = points + [list(points[0])]
    return points


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

def _flatten_geojson(node):
    if not isinstance(node, dict):
        return []
    kind = str(node.get("type", "")).lower()
    if kind == "featurecollection":
        result = []
        for item in node.get("features", []):
            result.extend(_flatten_geojson(item))
        return result
    if kind == "feature":
        geometry = node.get("geometry") or {}
        if str(geometry.get("type", "")).lower() == "geometrycollection":
            return [_feature(item, node.get("properties")) for item in geometry.get("geometries", [])]
        if geometry:
            return [_feature(geometry, node.get("properties") or {})]
        return []
    if kind == "geometrycollection":
        return [_feature(item) for item in node.get("geometries", [])]
    if kind:
        return [_feature(node)]
    return []


def load_geojson(path: Path) -> list[dict]:
    try:
        data = json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise ConvertError(f"{path.name} 不是有效的 GeoJSON：{exc}") from exc
    features = _flatten_geojson(data)
    if not features:
        raise ConvertError(f"{path.name} 里没有可读取的几何要素")
    return features


def _tag(node) -> str:
    return node.tag.split("}")[-1]


def _kml_geometry(node) -> dict | None:
    tag = _tag(node).lower()
    if tag == "point":
        for child in node.iter():
            if _tag(child).lower() == "coordinates":
                points = _coords_from_text(child.text or "")
                if points:
                    return {"type": "Point", "coordinates": points[0]}
        return None
    if tag == "linestring":
        for child in node.iter():
            if _tag(child).lower() == "coordinates":
                points = _coords_from_text(child.text or "")
                if points:
                    return {"type": "LineString", "coordinates": points}
        return None
    if tag == "polygon":
        rings = []
        for child in node.iter():
            if _tag(child).lower() in ("outerboundaryis", "innerboundaryis"):
                for inner in child.iter():
                    if _tag(inner).lower() == "coordinates":
                        ring = _coords_from_text(inner.text or "")
                        if len(ring) >= 3:
                            rings.append(_close_ring(ring))
        if rings:
            return {"type": "Polygon", "coordinates": rings}
        return None
    if tag == "multigeometry":
        items = [geom for geom in (_kml_geometry(child) for child in node) if geom]
        return _combine(items)
    return None


def _combine(geoms: list[dict]) -> dict | None:
    if not geoms:
        return None
    if len(geoms) == 1:
        return geoms[0]
    kinds = {geom["type"] for geom in geoms}
    if kinds == {"Point"}:
        return {"type": "MultiPoint", "coordinates": [geom["coordinates"] for geom in geoms]}
    if kinds == {"LineString"}:
        return {"type": "MultiLineString", "coordinates": [geom["coordinates"] for geom in geoms]}
    if kinds == {"Polygon"}:
        return {"type": "MultiPolygon", "coordinates": [geom["coordinates"] for geom in geoms]}
    return {"type": "GeometryCollection", "geometries": geoms}


def load_kml(path: Path) -> list[dict]:
    try:
        root = ET.fromstring(read_text(path).encode("utf-8"))
    except ET.ParseError as exc:
        raise ConvertError(f"{path.name} 不是有效的 KML：{exc}") from exc
    features: list[dict] = []
    for placemark in root.iter():
        if _tag(placemark).lower() != "placemark":
            continue
        properties: dict = {}
        geometry_nodes = []
        for child in placemark:
            tag = _tag(child).lower()
            if tag == "name":
                properties["name"] = (child.text or "").strip()
            elif tag == "description":
                properties["description"] = (child.text or "").strip()
            elif tag in ("point", "linestring", "polygon", "multigeometry"):
                geometry_nodes.append(child)
        geometry = _combine([geom for geom in (_kml_geometry(node) for node in geometry_nodes) if geom])
        if geometry:
            features.append(_feature(geometry, properties))
    if not features:
        raise ConvertError(f"{path.name} 里没有 Placemark 几何")
    return features


def _gpx_point(node) -> list | None:
    lat, lon = node.get("lat"), node.get("lon")
    if lat is None or lon is None:
        return None
    try:
        return [float(lon), float(lat)]
    except ValueError:
        return None


def load_gpx(path: Path) -> list[dict]:
    try:
        root = ET.fromstring(read_text(path).encode("utf-8"))
    except ET.ParseError as exc:
        raise ConvertError(f"{path.name} 不是有效的 GPX：{exc}") from exc
    features: list[dict] = []
    for node in root.iter():
        tag = _tag(node).lower()
        if tag == "wpt":
            point = _gpx_point(node)
            if point:
                props = {}
                for child in node:
                    name = _tag(child).lower()
                    if name in ("name", "desc", "ele", "time"):
                        props[name] = (child.text or "").strip()
                features.append(_feature({"type": "Point", "coordinates": point}, props))
        elif tag == "trk":
            for child in node:
                if _tag(child).lower() != "trkseg":
                    continue
                points = []
                for point_node in child:
                    if _tag(point_node).lower() == "trkpt":
                        point = _gpx_point(point_node)
                        if point:
                            points.append(point)
                if len(points) >= 2:
                    features.append(_feature({"type": "LineString", "coordinates": points}))
        elif tag == "rte":
            points = []
            for child in node:
                if _tag(child).lower() in ("rtept", "wpt"):
                    point = _gpx_point(child)
                    if point:
                        points.append(point)
            if len(points) >= 2:
                features.append(_feature({"type": "LineString", "coordinates": points}))
    features = [item for item in features if item.get("geometry")]
    if not features:
        raise ConvertError(f"{path.name} 里没有航点或轨迹")
    return features


def _parse_wkt(text: str) -> dict | None:
    text = text.strip()
    if not text or "(" not in text:
        return None
    upper = text.upper()
    groups = re.findall(r"\(([^()]*)\)", text)
    if not groups:
        return None

    def numbers(group: str) -> list:
        values = re.findall(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", group)
        return [
            [float(values[index]), float(values[index + 1])]
            for index in range(0, len(values) - 1, 2)
        ]

    if upper.startswith("POINT"):
        points = numbers(groups[0])
        return {"type": "Point", "coordinates": points[0]} if points else None
    if upper.startswith("LINESTRING"):
        points = numbers(groups[0])
        return {"type": "LineString", "coordinates": points} if len(points) >= 2 else None
    if upper.startswith("POLYGON"):
        rings = [_close_ring(numbers(group)) for group in groups]
        rings = [ring for ring in rings if len(ring) >= 3]
        return {"type": "Polygon", "coordinates": rings} if rings else None
    if upper.startswith("MULTIPOINT"):
        points = numbers(groups[0])
        return {"type": "MultiPoint", "coordinates": points} if points else None
    return None


def load_csv_geo(path: Path) -> list[dict]:
    text = read_text(path)
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ConvertError(f"{path.name} 没有表头")
    fields = {name.strip().lower(): name for name in reader.fieldnames}
    lon_key = next((fields[key] for key in ("lon", "lng", "longitude", "x", "经度") if key in fields), None)
    lat_key = next((fields[key] for key in ("lat", "latitude", "y", "纬度") if key in fields), None)
    wkt_key = next((fields[key] for key in ("wkt", "geometry", "geom") if key in fields), None)
    features: list[dict] = []
    for row in reader:
        properties = {key: value for key, value in row.items() if key and value not in (None, "")}
        geometry = None
        if lon_key and lat_key:
            try:
                geometry = {"type": "Point", "coordinates": [float(row[lon_key]), float(row[lat_key])]}
            except (TypeError, ValueError):
                geometry = None
        if geometry is None and wkt_key:
            try:
                geometry = _parse_wkt(str(row[wkt_key] or ""))
            except ValueError:
                geometry = None
        if geometry:
            features.append(_feature(geometry, properties))
    if not features:
        raise ConvertError(
            f"{path.name} 里没有经纬度列（需要 lon/lat 或 x/y），也没有可解析的 WKT 列"
        )
    return features


def load_geo(path: Path) -> list[dict]:
    suffix = path.suffix.lower()
    if suffix in (".geojson", ".json"):
        return load_geojson(path)
    if suffix == ".kml":
        return load_kml(path)
    if suffix == ".gpx":
        return load_gpx(path)
    if suffix == ".csv":
        return load_csv_geo(path)
    raise ConvertError(f"不支持的地理数据格式：{path.name}")


# ---------------------------------------------------------------------------
# 写出
# ---------------------------------------------------------------------------

def _coord_text(points: list) -> str:
    chunks = []
    for point in points:
        chunks.append(",".join(f"{float(value):.8f}".rstrip("0").rstrip(".") for value in point[:3]))
    return " ".join(chunks)


def _kml_geometry_xml(parent, geometry: dict) -> bool:
    kind = geometry.get("type")
    coords = geometry.get("coordinates")
    if kind == "Point":
        node = ET.SubElement(parent, "Point")
        ET.SubElement(node, "coordinates").text = _coord_text([coords])
        return True
    if kind == "MultiPoint":
        node = ET.SubElement(parent, "MultiGeometry")
        for point in coords:
            child = ET.SubElement(node, "Point")
            ET.SubElement(child, "coordinates").text = _coord_text([point])
        return True
    if kind == "LineString":
        node = ET.SubElement(parent, "LineString")
        ET.SubElement(node, "tessellate").text = "1"
        ET.SubElement(node, "coordinates").text = _coord_text(coords)
        return True
    if kind == "MultiLineString":
        node = ET.SubElement(parent, "MultiGeometry")
        for line in coords:
            child = ET.SubElement(node, "LineString")
            ET.SubElement(child, "coordinates").text = _coord_text(line)
        return True
    if kind == "Polygon":
        node = ET.SubElement(parent, "Polygon")
        for index, ring in enumerate(coords):
            boundary = ET.SubElement(node, "outerBoundaryIs" if index == 0 else "innerBoundaryIs")
            linear = ET.SubElement(boundary, "LinearRing")
            ET.SubElement(linear, "coordinates").text = _coord_text(_close_ring(ring))
        return True
    if kind == "MultiPolygon":
        node = ET.SubElement(parent, "MultiGeometry")
        for polygon in coords:
            child = ET.SubElement(node, "Polygon")
            for index, ring in enumerate(polygon):
                boundary = ET.SubElement(child, "outerBoundaryIs" if index == 0 else "innerBoundaryIs")
                linear = ET.SubElement(boundary, "LinearRing")
                ET.SubElement(linear, "coordinates").text = _coord_text(_close_ring(ring))
        return True
    if kind == "GeometryCollection":
        node = ET.SubElement(parent, "MultiGeometry")
        for item in geometry.get("geometries", []):
            _kml_geometry_xml(node, item)
        return True
    return False


def _dump_kml(features: list[dict]) -> str:
    root = ET.Element("kml", {"xmlns": "http://www.opengis.net/kml/2.2"})
    document = ET.SubElement(root, "Document")
    ET.SubElement(document, "name").text = "格式转换工具导出"
    for feature in features:
        placemark = ET.SubElement(document, "Placemark")
        properties = feature.get("properties") or {}
        name = properties.get("name") or properties.get("名称") or ""
        if name:
            ET.SubElement(placemark, "name").text = str(name)
        description = properties.get("description") or properties.get("描述") or ""
        if description:
            ET.SubElement(placemark, "description").text = str(description)
        geometry = feature.get("geometry") or {}
        _kml_geometry_xml(placemark, geometry)
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def _gpx_point_xml(parent, tag: str, point: list, properties: dict):
    node = ET.SubElement(parent, tag, {"lat": f"{float(point[1]):.8f}", "lon": f"{float(point[0]):.8f}"})
    name = properties.get("name") or properties.get("名称") or ""
    if name:
        ET.SubElement(node, "name").text = str(name)
    elevation = properties.get("ele") or properties.get("elevation") or ""
    if elevation not in ("", None):
        ET.SubElement(node, "ele").text = str(elevation)
    when = properties.get("time") or ""
    if when:
        ET.SubElement(node, "time").text = str(when)


def _dump_gpx(features: list[dict]) -> str:
    root = ET.Element(
        "gpx",
        {
            "version": "1.1",
            "creator": "格式转换工具",
            "xmlns": "http://www.topografix.com/GPX/1/1",
        },
    )
    tracks = 0
    for feature in features:
        geometry = feature.get("geometry") or {}
        properties = feature.get("properties") or {}
        kind = geometry.get("type")
        if kind == "Point":
            _gpx_point_xml(root, "wpt", geometry["coordinates"], properties)
        elif kind in ("LineString", "MultiLineString"):
            lines = [geometry["coordinates"]] if kind == "LineString" else geometry["coordinates"]
            for line in lines:
                track = ET.SubElement(root, "trk")
                name = properties.get("name") or properties.get("track_name") or ""
                if name:
                    ET.SubElement(track, "name").text = str(name)
                segment = ET.SubElement(track, "trkseg")
                for point in line:
                    _gpx_point_xml(segment, "trkpt", point, properties)
                tracks += 1
        elif kind in ("Polygon", "MultiPolygon"):
            polygons = [geometry["coordinates"]] if kind == "Polygon" else geometry["coordinates"]
            for polygon in polygons:
                if not polygon:
                    continue
                track = ET.SubElement(root, "trk")
                segment = ET.SubElement(track, "trkseg")
                for point in _close_ring(polygon[0]):
                    _gpx_point_xml(segment, "trkpt", point, properties)
                tracks += 1
    if len(root) == 0:
        raise ConvertError("没有可写入 GPX 的航点或轨迹")
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def _wkt(geometry: dict) -> str:
    kind = geometry.get("type")
    coords = geometry.get("coordinates")

    def point(value):
        return " ".join(f"{float(item):.8f}".rstrip("0").rstrip(".") for item in value[:3])

    if kind == "Point":
        return f"POINT ({point(coords)})"
    if kind == "MultiPoint":
        return "MULTIPOINT (" + ", ".join(f"({point(item)})" for item in coords) + ")"
    if kind == "LineString":
        return "LINESTRING (" + ", ".join(point(item) for item in coords) + ")"
    if kind == "MultiLineString":
        return "MULTILINESTRING (" + ", ".join(
            "(" + ", ".join(point(item) for item in line) + ")" for line in coords
        ) + ")"
    if kind == "Polygon":
        return "POLYGON (" + ", ".join(
            "(" + ", ".join(point(item) for item in ring) + ")" for ring in coords
        ) + ")"
    if kind == "MultiPolygon":
        return "MULTIPOLYGON (" + ", ".join(
            "(" + ", ".join(
                "(" + ", ".join(point(item) for item in ring) + ")" for ring in polygon
            ) + ")" for polygon in coords
        ) + ")"
    return ""


def _dump_csv(features: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["类型", "名称", "经度", "纬度", "WKT"])
    for feature in features:
        geometry = feature.get("geometry") or {}
        properties = feature.get("properties") or {}
        name = properties.get("name") or properties.get("名称") or ""
        longitude = latitude = ""
        if geometry.get("type") == "Point":
            longitude, latitude = geometry["coordinates"][0], geometry["coordinates"][1]
        writer.writerow([geometry.get("type", ""), name, longitude, latitude, _wkt(geometry)])
    return buffer.getvalue()


def _dump_geojson(features: list[dict]) -> str:
    return json.dumps(
        {"type": "FeatureCollection", "features": features},
        ensure_ascii=False,
        indent=2,
        default=str,
    )


def convert_geo(files, out_dir: Path, target: str = "geojson") -> list[Path]:
    target = (target or "geojson").lower().lstrip(".")
    if target not in GEO_TARGETS + ("csv",):
        raise ConvertError(f"不支持的地理数据目标格式：{target}")
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        features = load_geo(path)
        if target == "geojson":
            payload, extension = _dump_geojson(features), ".geojson"
        elif target == "kml":
            payload, extension = _dump_kml(features), ".kml"
        elif target == "gpx":
            payload, extension = _dump_gpx(features), ".gpx"
        else:
            payload, extension = _dump_csv(features), ".csv"
        out = unique_out(out_dir, path.stem, extension)
        write_text(out, payload, encoding="utf-8-sig" if target == "csv" else "utf-8")
        outs.append(out)
    return outs
