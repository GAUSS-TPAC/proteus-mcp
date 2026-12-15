"""Part records and clean empty-database helper for ROOT.CDB.

For annotated parts (U1, U2 ...) Proteus caches properties in ROOT.CDB. When ROOT.CDB is reset to
EMPTY_CDB (valid v5 header with Master Sheet + Root sheet 1 and 0 cached part entries), Proteus 8.6
opens directly onto Root sheet 1 and reads every component's value and properties cleanly from ROOT.DSN.
"""
from __future__ import annotations

import struct

EMPTY_CDB = bytes.fromhex(
    "05000000010000000100000000000000"
    "04524f4f540000000000010000000100"
    "00000200000001000000020000000000"
    "00000c4d61737465722053686565740a"
    "00000000000000020000000300000001"
    "000000000a0000000000000000000000"
    "01000000010000000100000000000000"
    "00000000"
)



def empty_cdb(dsn_data: bytes) -> bytes:
    """Empty ROOT.CDB matching the ROOT.DSN's Proteus version: header v5 for 8.6, v3 for 8.4 and older."""
    from .dsn import FILEVER_86, file_version
    if file_version(dsn_data) >= FILEVER_86:
        return EMPTY_CDB
    return struct.pack("<I", 3) + EMPTY_CDB[4:]


class CdbError(Exception):
    pass


def _find(cdb: bytes, ref: str, device: str) -> list[int]:
    key = bytes([len(ref)]) + ref.encode("latin-1") + bytes([len(device)]) + device.encode("latin-1")
    hits, start = [], 0
    while True:
        i = cdb.find(key, start)
        if i < 0:
            return hits
        hits.append(i)
        start = i + 1


def read_part(cdb: bytes, ref: str, device: str) -> dict | None:
    hits = _find(cdb, ref, device)
    if not hits:
        return None
    if len(hits) > 1:
        raise CdbError(f"{ref} appears {len(hits)} times in ROOT.CDB")
    pos = hits[0]
    fields = []
    for _ in range(4):
        n = cdb[pos]
        fields.append(cdb[pos + 1 : pos + 1 + n].decode("latin-1"))
        pos += 1 + n
    n = struct.unpack_from("<I", cdb, pos)[0]
    if n > len(cdb) - pos:
        raise CdbError(f"implausible property length for {ref}")
    return {
        "start": hits[0],
        "props_at": pos,
        "end": pos + 4 + n,
        "ref": fields[0],
        "device": fields[1],
        "value": fields[2],
        "package": fields[3],
        "props": cdb[pos + 4 : pos + 4 + n].decode("latin-1"),
    }
