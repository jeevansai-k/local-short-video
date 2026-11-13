"""Read-only GGUF header/metadata reader (no external dependencies).

Only the header is read: magic, version, key/value metadata (large arrays are
skipped without loading them) and the tensor directory (names, shapes, types).
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

GGUF_MAGIC = b"GGUF"
MAX_KV = 1_000_000
MAX_TENSORS = 2_000_000
MAX_STR = 50 * 1024 * 1024

# value types
_SCALARS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
STRING, ARRAY = 8, 9

FILE_TYPES = {
    0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S",
    12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K",
    19: "IQ2_XXS", 20: "IQ2_XS", 21: "Q2_K_S", 22: "IQ3_XS", 23: "IQ3_XXS", 24: "IQ1_S", 25: "IQ4_NL",
    26: "IQ3_S", 27: "IQ3_M", 28: "IQ2_S", 29: "IQ2_M", 30: "IQ4_XS", 31: "IQ1_M", 32: "BF16", 36: "TQ1_0",
    37: "TQ2_0",
}
_QUANT_IN_NAME = re.compile(r"(?i)\b(I?Q\d_[A-Z0-9_]+|Q\d_\d|F16|BF16|F32|Q8_0)\b")


class GGUFError(ValueError):
    pass


@dataclass
class GGUFInfo:
    version: int
    tensor_count: int
    metadata: dict[str, Any] = field(default_factory=dict)
    tensors: dict[str, list[int]] = field(default_factory=dict)
    params: int = 0
    truncated_tensors: bool = False

    @property
    def architecture(self) -> str:
        return str(self.metadata.get("general.architecture", "") or "")

    @property
    def name(self) -> str:
        return str(self.metadata.get("general.name", "") or "")

    def quant(self, filename: str = "") -> str:
        ft = self.metadata.get("general.file_type")
        if isinstance(ft, int) and ft in FILE_TYPES:
            return FILE_TYPES[ft]
        m = _QUANT_IN_NAME.search(filename.replace("-", "_"))
        return m.group(1).upper() if m else ""

    def arch_value(self, key: str) -> Any:
        return self.metadata.get(f"{self.architecture}.{key}")


class _Reader:
    def __init__(self, f: BinaryIO, endian: str = "<") -> None:
        self.f = f
        self.e = endian

    def read(self, n: int) -> bytes:
        b = self.f.read(n)
        if len(b) != n:
            raise GGUFError("Unexpected end of file (header truncated)")
        return b

    def u32(self) -> int:
        return struct.unpack(self.e + "I", self.read(4))[0]

    def u64(self) -> int:
        return struct.unpack(self.e + "Q", self.read(8))[0]

    def string(self) -> str:
        n = self.u64()
        if n > MAX_STR:
            raise GGUFError("String too large")
        return self.read(n).decode("utf-8", errors="replace")

    def skip_string(self) -> None:
        n = self.u64()
        if n > MAX_STR:
            raise GGUFError("String too large")
        self.f.seek(n, 1)

    def scalar(self, vtype: int) -> Any:
        fmt = _SCALARS[vtype]
        fmt = self.e + fmt[1:]
        return struct.unpack(fmt, self.read(struct.calcsize(fmt)))[0]

    def value(self, vtype: int, keep_array: int = 64) -> Any:
        if vtype in _SCALARS:
            return self.scalar(vtype)
        if vtype == STRING:
            return self.string()
        if vtype == ARRAY:
            itype = self.u32()
            count = self.u64()
            if itype in _SCALARS:
                size = struct.calcsize(_SCALARS[itype])
                if count <= keep_array:
                    return [self.scalar(itype) for _ in range(count)]
                self.f.seek(size * count, 1)
                return {"array_of": itype, "count": count}
            if itype == STRING:
                if count <= keep_array:
                    return [self.string() for _ in range(count)]
                for _ in range(count):
                    self.skip_string()
                return {"array_of": "string", "count": count}
            if itype == ARRAY:
                for _ in range(count):
                    self.value(ARRAY, keep_array=0)
                return {"array_of": "array", "count": count}
            raise GGUFError(f"Unknown array item type {itype}")
        raise GGUFError(f"Unknown value type {vtype}")


def read_gguf(path: Path, *, read_tensors: bool = True, max_tensors: int = 4000) -> GGUFInfo:
    with open(path, "rb") as f:
        magic = f.read(4)
        if magic != GGUF_MAGIC:
            raise GGUFError("Not a GGUF file")
        raw_version = f.read(4)
        if len(raw_version) != 4:
            raise GGUFError("Truncated header")
        endian = "<"
        version = struct.unpack("<I", raw_version)[0]
        if version > 0xFFFF:  # big-endian file
            endian = ">"
            version = struct.unpack(">I", raw_version)[0]
        r = _Reader(f, endian)
        if version == 1:
            n_tensors, n_kv = r.u32(), r.u32()
            # v1 strings use u32 lengths; rare and obsolete - do not try further
            return GGUFInfo(version=1, tensor_count=n_tensors)
        n_tensors, n_kv = r.u64(), r.u64()
        if n_kv > MAX_KV or n_tensors > MAX_TENSORS:
            raise GGUFError("Implausible header counts")
        info = GGUFInfo(version=version, tensor_count=n_tensors)
        for _ in range(n_kv):
            key = r.string()
            vtype = r.u32()
            info.metadata[key] = r.value(vtype)
        if read_tensors:
            for i in range(n_tensors):
                name = r.string()
                ndims = r.u32()
                if ndims > 8:
                    raise GGUFError("Implausible tensor rank")
                dims = [r.u64() for _ in range(ndims)]
                r.u32()  # ggml type
                r.u64()  # offset
                n = 1
                for d in dims:
                    n *= d
                info.params += n
                if i < max_tensors:
                    info.tensors[name] = dims
                else:
                    info.truncated_tensors = True
        return info


def is_gguf(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == GGUF_MAGIC
    except OSError:
        return False
