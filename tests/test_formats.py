"""Offline checks of the .pdsprj formats (Proteus 8.4 and 8.6): no Proteus window is opened.

    python -m unittest discover -s tests -v

Tests that place parts need the Proteus libraries (installed Proteus) and are skipped without them.
Set PROTEUS_SAMPLES to a folder of real projects to also check that each one is read and rewritten
byte for byte.  To open a file in Proteus itself, see tests/check_in_proteus.py.
"""
from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import env  # noqa: E402
from proteus_lib import cdb, dsn  # noqa: E402

FILEVER_84 = 805
CLOCK_1HZ = b"{PRIMITIVE=DIGITAL,DIGITAL!}\n{CLOCK=1Hz}\n{INIT=0}\n"          # 50 bytes
CLOCK_10HZ = b"{PRIMITIVE=DIGITAL,DIGITAL!}\n{CLOCK=10Hz}\n{INIT=0}\n"        # 51 bytes


def _component(label_text: str = "", props: bytes = b"", inline: bool = False) -> dict:
    return {"labels": [{"text": ""}, {"text": ""}, {"text": ""}, {"text": label_text}],
            "props": props, "props_n": len(props), "props_inline": inline}


def _reader(filever: int, payload: bytes) -> dsn.Reader:
    header = bytearray(dsn.FILEVER_AT + 2)
    struct.pack_into("<H", header, dsn.FILEVER_AT, filever)
    return dsn.Reader(bytes(header) + payload, len(header))


def _dsn(path: Path) -> bytes:
    return zipfile.ZipFile(path).read("ROOT.DSN")


def _libraries_available() -> bool:
    try:
        from lib_index import get_index
        get_index().resolve("7490")
        return True
    except Exception:
        return False


class PlacePropsTest(unittest.TestCase):
    """Where property text goes, measured in Proteus 8.4: <= 50 bytes in the PROPERTIES label, more after
    the length (any other layout: "Device '...' used but not in library")."""

    def test_84_short_text_goes_in_the_label(self):
        o = _component()
        dsn.place_props(o, CLOCK_1HZ, FILEVER_84)
        self.assertTrue(o["props_inline"])
        self.assertEqual(o["labels"][3]["text"].encode("latin-1"), CLOCK_1HZ)
        self.assertEqual(o["props_n"], 50)

    def test_84_long_text_goes_after_the_length(self):
        o = _component(label_text=CLOCK_1HZ.decode(), props=CLOCK_1HZ, inline=True)
        dsn.place_props(o, CLOCK_10HZ, FILEVER_84)
        self.assertFalse(o["props_inline"])
        self.assertEqual(o["labels"][3]["text"], "")
        self.assertEqual((o["props"], o["props_n"]), (CLOCK_10HZ, 51))

    def test_86_keeps_the_block_form(self):
        o = _component(props=CLOCK_1HZ)
        dsn.place_props(o, CLOCK_1HZ, dsn.FILEVER_86)
        self.assertFalse(o["props_inline"])
        self.assertEqual(o["labels"][3]["text"], "")


class ReaderRuleTest(unittest.TestCase):
    def test_84_short_length_reads_nothing(self):
        r = _reader(FILEVER_84, struct.pack("<I", 50) + b"\x01\x00")
        n, props, inline = dsn._component_props(r, "")
        self.assertEqual((n, props, inline), (50, b"", True))     # library defaults
        self.assertEqual(r.u16(), 1)                              # the pin count follows directly

    def test_84_long_length_reads_the_text(self):
        r = _reader(FILEVER_84, struct.pack("<I", 51) + CLOCK_10HZ)
        self.assertEqual(dsn._component_props(r, ""), (51, CLOCK_10HZ, False))

    def test_86_reads_the_text_whatever_its_length(self):
        r = _reader(dsn.FILEVER_86, struct.pack("<I", 50) + CLOCK_1HZ)
        self.assertEqual(dsn._component_props(r, ""), (50, CLOCK_1HZ, False))


class TemplateTest(unittest.TestCase):
    def test_templates_versions(self):
        for path, filever, cdb_version in ((env.BLANK_TEMPLATE_84, FILEVER_84, 3), (env.BLANK_TEMPLATE, dsn.FILEVER_86, 5)):
            with self.subTest(template=path.name):
                data = _dsn(path)
                self.assertEqual(dsn.file_version(data), filever)
                self.assertEqual(dsn.parse(data).build(), data)
                self.assertEqual(struct.unpack_from("<I", zipfile.ZipFile(path).read("ROOT.CDB"))[0], cdb_version)
                self.assertEqual(struct.unpack_from("<I", cdb.empty_cdb(data))[0], cdb_version)


@unittest.skipUnless(_libraries_available(), "Proteus libraries not found")
class GeneratedProjectTest(unittest.TestCase):
    """A BCD counter (CLOCK -> 7490 -> 7448 -> 7SEG-DIGITAL) built in both formats."""

    SPEC = dict(
        components=[{"device": "CLOCK", "x": -34, "y": 7, "ref": "CLK1"},
                    {"device": "7490", "x": -25, "y": 8, "ref": "U1"},
                    {"device": "7448", "x": -3, "y": 8, "ref": "U2"},
                    {"device": "7SEG-DIGITAL", "x": 20, "y": 8, "ref": "AFF1", "show_ref": True}],
        connections=[{"from": "CLK1.*", "to": "U1.CKA"}, {"from": "U1.Q0", "to": "U1.CKB", "via_y": 12}]
        + [{"from": f"U1.Q{i}", "to": f"U2.{c}"} for i, c in enumerate("ABCD")]
        + [{"from": f"U2.Q{c}", "to": f"AFF1.D{i}"} for i, c in enumerate("ABCDEFG")],
        terminals=[{"pin": f"U1.{p}", "net": "GND"} for p in ("R0(1)", "R0(2)", "R9(1)", "R9(2)")]
        + [{"pin": f"U2.{p}", "net": "POWER"} for p in ("BI/RBO", "RBI", "LT")],
    )

    def _build(self, template: Path) -> bytes:
        import builder
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "bcd.pdsprj"
            builder.build_schematic(dest, source=template, overwrite=True, **self.SPEC)
            return _dsn(dest)

    def test_84(self):
        data = self._build(env.BLANK_TEMPLATE_84)
        sheet = dsn.parse(data)
        self.assertEqual(dsn.file_version(data), FILEVER_84)
        self.assertEqual(sheet.build(), data)
        layout = {o["device"]: o["props_inline"] for o in sheet.components()}
        # 7490: 90 bytes of properties, after the length; the others fit in the label.
        self.assertEqual(layout, {"CLOCK": True, "7490": False, "7448": True, "7SEG-DIGITAL": True})
        for o in sheet.components():
            self.assertEqual(len(o["pin_header"]), 5)
            if o["props_inline"]:
                self.assertEqual(o["labels"][3]["text"].encode("latin-1"), o["props"])

    def test_86(self):
        data = self._build(env.BLANK_TEMPLATE)
        sheet = dsn.parse(data)
        self.assertEqual(dsn.file_version(data), dsn.FILEVER_86)
        self.assertEqual(sheet.build(), data)
        self.assertTrue(all(len(o["pin_header"]) == 9 for o in sheet.components()))


@unittest.skipUnless(os.environ.get("PROTEUS_SAMPLES"), "set PROTEUS_SAMPLES to a folder of .pdsprj files")
class SamplesRoundTripTest(unittest.TestCase):
    def test_read_and_rewrite_identical(self):
        files = sorted(Path(os.environ["PROTEUS_SAMPLES"]).glob("*.pdsprj"))
        self.assertTrue(files, "no .pdsprj in PROTEUS_SAMPLES")
        for path in files:
            with self.subTest(project=path.name):
                data = _dsn(path)
                self.assertEqual(dsn.parse(data).build(), data)


if __name__ == "__main__":
    unittest.main()
