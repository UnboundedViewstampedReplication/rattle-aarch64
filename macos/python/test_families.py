"""Each family of values through the bridge, and what is refused before it.

Needs RATTLE_PY_NATIVE, a native bootstrap installation or the Mac kit.
"""
import math
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rattle_py
from rattle_py import runtime


@unittest.skipUnless(os.getenv("RATTLE_PY_NATIVE"), "set RATTLE_PY_NATIVE")
class Families(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = rattle_py.load(HERE / "families.rt", timeout=30)

    def test_scalars_round_trip(self):
        m = self.m
        for function, values in [
            (m.echo_bool, [False, True]),
            (m.echo_i8, [-128, 0, 127]),
            (m.echo_u8, [0, 255]),
            (m.echo_i16, [-2**15, 2**15 - 1]),
            (m.echo_u16, [0, 2**16 - 1]),
            (m.echo_i32, [-2**31, 2**31 - 1]),
            (m.echo_u32, [0, 2**32 - 1]),
            (m.echo_u64, [0, 2**64 - 1]),
            (m.echo_i64, [-2**63, 2**63 - 1]),
            (m.echo_f64, [0.0, -0.0, 1.5, -1e308, 5e-324, math.inf, -math.inf]),
            (m.echo_f32, [0.0, -0.0, 0.5, 2**-149, 3.4028234663852886e38, -math.inf]),
            (m.echo_char, ["a", "\0", " ", "\n", "é", "\ud7ff", "\ue000", "\U0010ffff"]),
        ]:
            for value in values:
                got = function(value)
                self.assertEqual((type(got), got), (type(value), value), function.__name__)
                if type(value) is float:
                    self.assertEqual(struct.pack("<d", got), struct.pack("<d", value))
        self.assertTrue(math.isnan(m.echo_f64(math.nan)))
        self.assertEqual(m.next_char("a"), "b")
        self.assertEqual(m.halve(3.0), 1.5)

    def test_records_and_optional_references(self):
        m = self.m
        one = m.Reading(flag=True, mark="é", channel=65534, value=-2.25, gain=0.5, offset=12)
        self.assertEqual(m.echo_reading(one), one)
        self.assertEqual(m.advance(one), m.Reading(False, "é", 65535, -4.5, 0.5, -12))
        self.assertEqual(m.total(m.Pair(left=255, right=2**32 - 1)), 2**32 + 254)
        self.assertEqual((m.or_seven(None), m.or_seven(41)), (7, 41))
        self.assertEqual((m.channel_of(None, 3), m.channel_of(one, 3)), (3, 65534))

    def test_refused_before_native_code(self):
        m = self.m
        good = m.Reading(True, "a", 1, 1.0, 1.0, 1)

        def reading(**change):
            return m.Reading(**{**good.__dict__, **change})

        class Other:
            flag, mark, channel, value, gain, offset = True, "a", 1, 1.0, 1.0, 1

        refused = [
            # bool as int, int as bool, int as float
            (TypeError, m.echo_i8, True), (TypeError, m.echo_u64, False),
            (TypeError, m.echo_bool, 1), (TypeError, m.echo_f64, 1),
            (TypeError, m.or_seven, True),
            (TypeError, m.echo_reading, reading(channel=True)),
            # out of range
            (OverflowError, m.echo_i8, 128), (OverflowError, m.echo_u64, -1),
            (OverflowError, m.echo_u64, 2**64), (OverflowError, m.echo_f32, 1e39),
            (OverflowError, m.echo_char, "\ud800"), (TypeError, m.echo_char, "ab"),
            (OverflowError, m.echo_reading, reading(channel=65536)),
            (OverflowError, m.total, m.Pair(left=256, right=0)),
            (OverflowError, m.or_seven, 2**32),
            # another layout
            (TypeError, m.echo_reading, Other()), (TypeError, m.total, (1, 2)),
            (TypeError, m.total, good), (TypeError, m.channel_of, m.Pair(1, 2)),
        ]
        with patch.object(runtime, "execute", side_effect=AssertionError("native code was entered")):
            for error, function, value in refused:
                with self.subTest(function=function.__name__, value=value), self.assertRaises(error):
                    function(value, 0) if function is m.channel_of else function(value)

    def test_program_with_another_layout_is_refused(self):
        path, raw, api = rattle_py._read(HERE / "families.rt")
        changed = raw.replace(b"pub left: u8,\n    pub right: u32,", b"pub right: u32,\n    pub left: u8,")
        self.assertNotEqual(changed, raw)
        with tempfile.TemporaryDirectory() as folder:
            program = rattle_py._build(changed, api, Path(folder), None, None)
            with self.assertRaisesRegex(runtime.ProtocolError, "layouts do not match"):
                rattle_py.load(HERE / "families.rt", executable=program)


if __name__ == "__main__":
    unittest.main()
