# -*- coding: utf-8 -*-
"""format_ext.mesh — 3D 网格模型互转。

支持 OBJ / STL（ASCII + 二进制）/ PLY（ASCII + 二进制小端）/ glTF / GLB，
全部用标准库实现：OBJ 与 STL、PLY 直接解析文本或二进制记录，glTF/GLB
按规范读取 accessor / bufferView（含 base64 内嵌缓冲），并应用节点变换。
写出一律合并成一个网格（多对象场景会合并为一个模型）。
"""
from __future__ import annotations

import base64
import json
import math
import struct
from pathlib import Path

from .common import ConvertError, read_text, unique_out, write_bytes

MESH_EXTS = (".obj", ".stl", ".ply", ".gltf", ".glb")
MESH_TARGETS = ("obj", "stl", "ply", "gltf", "glb")


class Mesh:
    def __init__(self):
        self.vertices: list[tuple[float, float, float]] = []
        self.faces: list[tuple[int, int, int]] = []
        self.name = "mesh"

    def add_vertex(self, x: float, y: float, z: float) -> int:
        self.vertices.append((float(x), float(y), float(z)))
        return len(self.vertices) - 1

    def add_face(self, indices) -> None:
        valid = [index for index in indices if 0 <= index < len(self.vertices)]
        if len(valid) < 3:
            return
        for i in range(1, len(valid) - 1):
            self.faces.append((valid[0], valid[i], valid[i + 1]))

    def stats(self) -> dict:
        return {"vertices": len(self.vertices), "faces": len(self.faces)}


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

def _load_obj(path: Path) -> Mesh:
    mesh = Mesh()
    for line in read_text(path).splitlines():
        parts = line.strip().split()
        if not parts:
            continue
        head = parts[0]
        try:
            if head == "v" and len(parts) >= 4:
                mesh.add_vertex(float(parts[1]), float(parts[2]), float(parts[3]))
            elif head == "f" and len(parts) >= 4:
                indices = []
                for token in parts[1:]:
                    raw = token.split("/")[0]
                    if not raw:
                        continue
                    value = int(raw)
                    indices.append(value - 1 if value > 0 else len(mesh.vertices) + value)
                mesh.add_face(indices)
        except ValueError:
            continue
    if not mesh.vertices:
        raise ConvertError(f"{path.name} 里没有顶点数据")
    return mesh


def _stl_is_binary(data: bytes) -> bool:
    if len(data) < 84:
        return False
    count = struct.unpack_from("<I", data, 80)[0]
    if 84 + count * 50 == len(data):
        return True
    return not data[:5].lower().startswith(b"solid")


def _load_stl(path: Path) -> Mesh:
    data = path.read_bytes()
    if not _stl_is_binary(data):
        return _load_stl_ascii(path)
    if len(data) < 84:
        raise ConvertError(f"{path.name} 不是有效的 STL 文件")
    count = struct.unpack_from("<I", data, 80)[0]
    mesh = Mesh()
    cache: dict[tuple, int] = {}
    offset = 84
    for _ in range(count):
        if offset + 50 > len(data):
            break
        values = struct.unpack_from("<12f", data, offset)
        offset += 50
        indices = []
        for i in range(3):
            key = tuple(round(values[3 + i * 3 + k], 6) for k in range(3))
            index = cache.get(key)
            if index is None:
                index = mesh.add_vertex(*key)
                cache[key] = index
            indices.append(index)
        mesh.add_face(indices)
    if not mesh.faces:
        raise ConvertError(f"{path.name} 里没有三角面")
    return mesh


def _load_stl_ascii(path: Path) -> Mesh:
    mesh = Mesh()
    cache: dict[tuple, int] = {}
    current: list[int] = []
    for line in read_text(path).splitlines():
        parts = line.strip().split()
        if not parts:
            continue
        if parts[0].lower() == "vertex" and len(parts) >= 4:
            key = tuple(round(float(parts[i]), 6) for i in (1, 2, 3))
            index = cache.get(key)
            if index is None:
                index = mesh.add_vertex(*key)
                cache[key] = index
            current.append(index)
        elif parts[0].lower() == "endfacet":
            mesh.add_face(current)
            current = []
    if not mesh.faces:
        raise ConvertError(f"{path.name} 里没有三角面")
    return mesh


def _load_ply(path: Path) -> Mesh:
    data = path.read_bytes()
    marker = data.find(b"end_header")
    if marker < 0:
        raise ConvertError(f"{path.name} 不是有效的 PLY 文件")
    header_end = data.find(b"\n", marker) + 1
    header = data[:header_end].decode("ascii", errors="replace").splitlines()
    binary = False
    elements: list[dict] = []
    current = None
    for line in header:
        tokens = line.split()
        if not tokens:
            continue
        if tokens[0] == "format":
            binary = len(tokens) > 1 and tokens[1].startswith("binary")
            if binary and "little" not in tokens[1]:
                raise ConvertError(f"{path.name}：只支持小端二进制 PLY")
        elif tokens[0] == "element":
            current = {"name": tokens[1], "count": int(tokens[2]), "props": []}
            elements.append(current)
        elif tokens[0] == "property" and current is not None:
            if tokens[1] == "list":
                current["props"].append(("list", tokens[2], tokens[3], tokens[4]))
            else:
                current["props"].append(("scalar", tokens[1], tokens[2], None))
    mesh = Mesh()
    if binary:
        _ply_binary(mesh, data, header_end, elements)
    else:
        body = data[header_end:].decode("ascii", errors="replace").splitlines()
        _ply_ascii(mesh, body, elements)
    if not mesh.vertices:
        raise ConvertError(f"{path.name} 里没有顶点数据")
    return mesh


_PLY_TYPES = {
    "char": ("b", 1), "int8": ("b", 1), "uchar": ("B", 1), "uint8": ("B", 1),
    "short": ("h", 2), "int16": ("h", 2), "ushort": ("H", 2), "uint16": ("H", 2),
    "int": ("i", 4), "int32": ("i", 4), "uint": ("I", 4), "uint32": ("I", 4),
    "float": ("f", 4), "float32": ("f", 4), "double": ("d", 8), "float64": ("d", 8),
}


def _ply_ascii(mesh: Mesh, lines: list[str], elements: list[dict]):
    index = 0
    for element in elements:
        for _ in range(element["count"]):
            if index >= len(lines):
                return
            tokens = lines[index].split()
            index += 1
            if element["name"] == "vertex":
                values = {}
                for token, spec in zip(tokens, element["props"]):
                    if spec[0] == "scalar":
                        values[spec[2]] = float(token)
                if all(axis in values for axis in ("x", "y", "z")):
                    mesh.add_vertex(values["x"], values["y"], values["z"])
            elif element["name"] == "face":
                numbers = [int(float(token)) for token in tokens]
                if element["props"] and element["props"][0][0] == "list":
                    count = numbers[0] if numbers else 0
                    mesh.add_face(numbers[1 : 1 + count])


def _ply_binary(mesh: Mesh, data: bytes, offset: int, elements: list[dict]):
    for element in elements:
        for _ in range(element["count"]):
            values = {}
            face: list[int] = []
            for spec in element["props"]:
                if spec[0] == "scalar":
                    fmt, size = _PLY_TYPES.get(spec[1], ("f", 4))
                    raw = struct.unpack_from("<" + fmt, data, offset)[0]
                    offset += size
                    values[spec[2]] = raw
                else:
                    fmt, size = _PLY_TYPES.get(spec[2], ("B", 1))
                    count = struct.unpack_from("<" + fmt, data, offset)[0]
                    offset += size
                    item_fmt, item_size = _PLY_TYPES.get(spec[3], ("i", 4))
                    for _ in range(count):
                        face.append(struct.unpack_from("<" + item_fmt, data, offset)[0])
                        offset += item_size
            if element["name"] == "vertex":
                if all(axis in values for axis in ("x", "y", "z")):
                    mesh.add_vertex(values["x"], values["y"], values["z"])
            elif element["name"] == "face":
                mesh.add_face(face)


_COMPONENT = {
    5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2),
    5125: ("I", 4), 5126: ("f", 4),
}
_COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


def _read_accessor(doc: dict, buffers: list[bytes], accessor_index: int) -> list:
    accessor = doc["accessors"][accessor_index]
    view = doc["bufferViews"][accessor["bufferView"]]
    buffer = buffers[view.get("buffer", 0)]
    fmt, size = _COMPONENT[accessor["componentType"]]
    count = accessor["count"]
    components = _COMPONENTS[accessor["type"]]
    stride = view.get("byteStride") or size * components
    offset = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    values = []
    for index in range(count):
        base = offset + index * stride
        if base + size * components > len(buffer):
            break
        values.append(struct.unpack_from("<" + fmt * components, buffer, base))
    return values


def _mat_mul(a, b):
    result = [0.0] * 16
    for row in range(4):
        for col in range(4):
            result[col * 4 + row] = sum(a[k * 4 + row] * b[col * 4 + k] for k in range(4))
    return result


def _quat_matrix(q):
    x, y, z, w = q
    return [
        1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w), 0.0,
        2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w), 0.0,
        2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y), 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]


def _node_matrix(node: dict):
    if "matrix" in node:
        return [float(value) for value in node["matrix"]]
    translation = node.get("translation", [0.0, 0.0, 0.0])
    rotation = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
    scale = node.get("scale", [1.0, 1.0, 1.0])
    matrix = _quat_matrix(rotation)
    for row in range(3):
        for col in range(3):
            matrix[col * 4 + row] *= scale[col]
        matrix[12 + row] = translation[row]
    return matrix


def _apply(matrix, point):
    x, y, z = point
    return (
        matrix[0] * x + matrix[4] * y + matrix[8] * z + matrix[12],
        matrix[1] * x + matrix[5] * y + matrix[9] * z + matrix[13],
        matrix[2] * x + matrix[6] * y + matrix[10] * z + matrix[14],
    )


def _load_gltf_bytes(doc: dict, root: Path, binary_chunk: bytes | None) -> Mesh:
    buffers: list[bytes] = []
    for entry in doc.get("buffers", []):
        uri = entry.get("uri", "")
        if not uri:
            if binary_chunk is None:
                raise ConvertError("glTF 缺少二进制缓冲")
            buffers.append(binary_chunk)
        elif uri.startswith("data:"):
            _, _, payload = uri.partition(",")
            try:
                buffers.append(base64.b64decode(payload))
            except Exception as exc:  # noqa: BLE001
                raise ConvertError(f"glTF 内嵌缓冲解码失败：{exc}") from exc
        else:
            candidate = (root / uri).resolve()
            try:
                buffers.append(candidate.read_bytes())
            except OSError as exc:
                raise ConvertError(f"glTF 引用的外部文件读取失败：{uri}") from exc
    mesh = Mesh()
    nodes = doc.get("nodes", [])
    scene = doc.get("scene", 0)
    scenes = doc.get("scenes", [])
    roots = scenes[scene].get("nodes", []) if scene < len(scenes) else list(range(len(nodes)))
    visited: set[int] = set()

    def walk(node_index: int, parent, depth: int = 0):
        if depth > 64 or node_index in visited:
            return
        visited.add(node_index)
        node = nodes[node_index]
        world = _mat_mul(parent, _node_matrix(node)) if parent else _node_matrix(node)
        if "mesh" in node:
            for primitive in doc["meshes"][node["mesh"]].get("primitives", []):
                if primitive.get("mode", 4) != 4:
                    continue
                attributes = primitive.get("attributes", {})
                if "POSITION" not in attributes:
                    continue
                positions = _read_accessor(doc, buffers, attributes["POSITION"])
                base = len(mesh.vertices)
                for position in positions:
                    mesh.add_vertex(*_apply(world, position))
                if "indices" in primitive:
                    indices = [item[0] for item in _read_accessor(doc, buffers, primitive["indices"])]
                    for i in range(0, len(indices) - 2, 3):
                        mesh.add_face([base + indices[i], base + indices[i + 1], base + indices[i + 2]])
                else:
                    for i in range(0, len(positions) - 2, 3):
                        mesh.add_face([base + i, base + i + 1, base + i + 2])
        for child in node.get("children", []):
            walk(child, world, depth + 1)

    identity = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    for node_index in roots:
        if 0 <= node_index < len(nodes):
            walk(node_index, identity)
    if not mesh.vertices:
        raise ConvertError("glTF 里没有可读取的三角形网格")
    return mesh


def _load_gltf(path: Path) -> Mesh:
    try:
        doc = json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise ConvertError(f"{path.name} 不是有效的 glTF JSON：{exc}") from exc
    return _load_gltf_bytes(doc, path.parent, None)


def _load_glb(path: Path) -> Mesh:
    data = path.read_bytes()
    if len(data) < 12 or data[:4] != b"glTF":
        raise ConvertError(f"{path.name} 不是有效的 GLB 文件")
    offset = 12
    doc = None
    binary = None
    while offset + 8 <= len(data):
        length, kind = struct.unpack_from("<I4s", data, offset)
        offset += 8
        chunk = data[offset : offset + length]
        offset += length
        if kind == b"JSON":
            doc = json.loads(chunk.decode("utf-8", errors="replace"))
        elif kind == b"BIN\x00":
            binary = chunk
    if doc is None:
        raise ConvertError(f"{path.name} 缺少 JSON 块")
    return _load_gltf_bytes(doc, path.parent, binary)


def load_mesh(path: Path) -> Mesh:
    suffix = path.suffix.lower()
    if suffix == ".obj":
        mesh = _load_obj(path)
    elif suffix == ".stl":
        mesh = _load_stl(path)
    elif suffix == ".ply":
        mesh = _load_ply(path)
    elif suffix == ".gltf":
        mesh = _load_gltf(path)
    elif suffix == ".glb":
        mesh = _load_glb(path)
    else:
        raise ConvertError(f"不支持的 3D 模型格式：{path.name}")
    mesh.name = path.stem
    return mesh


# ---------------------------------------------------------------------------
# 写出
# ---------------------------------------------------------------------------

def _normal(a, b, c):
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length < 1e-12:
        return 0.0, 0.0, 0.0
    return nx / length, ny / length, nz / length


def _dump_obj(mesh: Mesh) -> bytes:
    lines = [f"# {mesh.name} — 由格式转换工具生成"]
    lines.extend(f"v {x:.6f} {y:.6f} {z:.6f}" for x, y, z in mesh.vertices)
    lines.extend(f"f {a + 1} {b + 1} {c + 1}" for a, b, c in mesh.faces)
    return ("\n".join(lines) + "\n").encode("utf-8")


def _dump_stl(mesh: Mesh) -> bytes:
    if not mesh.faces:
        raise ConvertError("这个网格没有三角面，无法写成 STL（可改选 PLY / OBJ）")
    header = b"Binary STL generated by format converter".ljust(80, b"\x00")
    out = bytearray(header)
    out.extend(struct.pack("<I", len(mesh.faces)))
    for a, b, c in mesh.faces:
        va, vb, vc = mesh.vertices[a], mesh.vertices[b], mesh.vertices[c]
        out.extend(struct.pack("<3f", *_normal(va, vb, vc)))
        for vertex in (va, vb, vc):
            out.extend(struct.pack("<3f", *vertex))
        out.extend(b"\x00\x00")
    return bytes(out)


def _dump_ply(mesh: Mesh) -> bytes:
    lines = [
        "ply",
        "format ascii 1.0",
        f"comment {mesh.name} generated by format converter",
        f"element vertex {len(mesh.vertices)}",
        "property float x",
        "property float y",
        "property float z",
        f"element face {len(mesh.faces)}",
        "property list uchar int vertex_indices",
        "end_header",
    ]
    lines.extend(f"{x:.6f} {y:.6f} {z:.6f}" for x, y, z in mesh.vertices)
    lines.extend(f"3 {a} {b} {c}" for a, b, c in mesh.faces)
    return ("\n".join(lines) + "\n").encode("utf-8")


def _gltf_payload(mesh: Mesh) -> tuple[dict, bytes]:
    positions = b"".join(struct.pack("<3f", *vertex) for vertex in mesh.vertices)
    indices = b"".join(struct.pack("<3I", a, b, c) for a, b, c in mesh.faces)
    while len(positions) % 4:
        positions += b"\x00"
    while len(indices) % 4:
        indices += b"\x00"
    binary = positions + indices
    xs = [vertex[0] for vertex in mesh.vertices] or [0.0]
    ys = [vertex[1] for vertex in mesh.vertices] or [0.0]
    zs = [vertex[2] for vertex in mesh.vertices] or [0.0]
    doc = {
        "asset": {"version": "2.0", "generator": "格式转换工具"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": mesh.name}],
        "meshes": [{
            "name": mesh.name,
            "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}],
        }],
        "buffers": [{"byteLength": len(binary), "uri": "data:application/octet-stream;base64," + base64.b64encode(binary).decode("ascii")}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(positions), "target": 34962},
            {"buffer": 0, "byteOffset": len(positions), "byteLength": len(indices), "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0, "componentType": 5126, "count": len(mesh.vertices),
                "type": "VEC3", "min": [min(xs), min(ys), min(zs)],
                "max": [max(xs), max(ys), max(zs)],
            },
            {
                "bufferView": 1, "componentType": 5125, "count": len(mesh.faces) * 3,
                "type": "SCALAR",
            },
        ],
    }
    return doc, binary


def _dump_gltf(mesh: Mesh) -> bytes:
    doc, _binary = _gltf_payload(mesh)
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _dump_glb(mesh: Mesh) -> bytes:
    doc, binary = _gltf_payload(mesh)
    json_chunk = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    while len(json_chunk) % 4:
        json_chunk += b" "
    while len(binary) % 4:
        binary += b"\x00"
    total = 12 + 8 + len(json_chunk) + (8 + len(binary) if binary else 0)
    out = bytearray()
    out.extend(struct.pack("<4sII", b"glTF", 2, total))
    out.extend(struct.pack("<I4s", len(json_chunk), b"JSON"))
    out.extend(json_chunk)
    if binary:
        out.extend(struct.pack("<I4s", len(binary), b"BIN\x00"))
        out.extend(binary)
    return bytes(out)


_DUMPERS = {
    "obj": (_dump_obj, ".obj"),
    "stl": (_dump_stl, ".stl"),
    "ply": (_dump_ply, ".ply"),
    "gltf": (_dump_gltf, ".gltf"),
    "glb": (_dump_glb, ".glb"),
}


def convert_mesh(files, out_dir: Path, target: str = "stl") -> list[Path]:
    target = (target or "stl").lower().lstrip(".")
    if target not in MESH_TARGETS:
        raise ConvertError(f"不支持的 3D 目标格式：{target}")
    dumper, extension = _DUMPERS[target]
    outs: list[Path] = []
    for item in files:
        path = Path(item)
        try:
            mesh = load_mesh(path)
            payload = dumper(mesh)
        except ConvertError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"{path.name} 3D 转换失败：{exc}") from exc
        out = unique_out(out_dir, path.stem, extension)
        write_bytes(out, payload)
        outs.append(out)
    return outs
