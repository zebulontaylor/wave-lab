"""Check automatic gate vectors against independent arithmetic on every launch."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest

from wave_inputs import GATES, adapter, check_wave, prepare_inputs

LAB = Path(__file__).resolve().parents[1]
ARRAY = LAB.parent / "wave-array/rtl"


def hamming(word):
    differences = word ^ (word >> 12)
    return sum(((differences >> shift) & 7).bit_count() << (2 * (shift // 3))
               for shift in range(0, 12, 3))


def dot4(word):
    return sum(((word >> i) & 15) * ((word >> (i + 16)) & 15) for i in range(0, 16, 4))


@unittest.skipUnless(shutil.which("yosys"), "requires Yosys")
class WaveInputsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.rtl = self.out / "test design.sv"

    def test_example_answers_and_packing(self):
        examples = [
            (ARRAY / "small_hd.sv", "launch a:12 b:12", "capture result:8", hamming),
            (LAB / "examples/binary_dot/binary_dot.sv", "launch a:8 b:8 bias:3", "capture result:4",
             lambda word: 8 - ((word ^ (word >> 8)) & 255).bit_count() + (word >> 16)),
            (ARRAY / "dot4csa.sv", "launch a:16 b:16", "capture sum:10", dot4),
            (ARRAY / "parity.sv", "launch data:64", "capture result:1", lambda word: word.bit_count() & 1),
            (LAB.parent / "wave-rv32/rtl/sll.sv", "launch data:32 shamt:5", "capture result:32",
             lambda word: (word << (word >> 32)) & 0xffffffff),
        ]
        for rtl, launch, capture, expected in examples:
            with self.subTest(rtl=rtl):
                manifest, vectors = prepare_inputs(rtl, self.out / rtl.stem)
                top = rtl.stem + "_wave"
                self.assertEqual(json.loads(manifest.read_text())["top"], top)
                lines = vectors.read_text().splitlines()
                self.assertEqual(lines[:2], [launch, capture])
                self.assertEqual(len(lines), 10_002)
                pairs = [tuple(int(field, 16) for field in row.split()) for row in lines[2:]]
                self.assertNotEqual(pairs[0][1], pairs[1][1])
                self.assertEqual(pairs[:2], pairs[2:4])
                spec, packed = adapter.read(top, manifest, vectors)
                n, _ = adapter.widths(spec)
                self.assertEqual([word for word, _ in pairs[4:8]], [0, (1 << n) - 1] * 2)
                self.assertEqual([answer for _, answer in pairs], [expected(word) for word, _ in pairs])
                self.assertEqual([int(row, 16) for row in packed.splitlines()],
                                 [(expected(word) << n) | word for word, _ in pairs])

    def test_choose_top_and_keep_port_order(self):
        self.rtl.write_text("""
            module other_wave(input clk, input a, output logic y);
                logic q;
                always_ff @(posedge clk) begin q <= a; y <= ~q; end
            endmodule
            module mixed_wave(input z, output logic [2:0] result, input clk,
                              input [2:0] a, output logic flag);
                logic zq;
                logic [2:0] aq;
                always_ff @(posedge clk) begin
                    zq <= z;
                    aq <= a;
                    result <= zq ? ~aq : aq + 3'd1;
                    flag <= zq ^ ^aq;
                end
            endmodule
        """)
        with self.assertRaisesRegex(ValueError, "ambiguous wave tops.*--top"):
            prepare_inputs(self.rtl, self.out)
        manifest, vectors = prepare_inputs(self.rtl, self.out, top="mixed_wave")
        self.assertEqual(json.loads(manifest.read_text()), dict(
            top="mixed_wave", clock="clk", launch=["z", "a"], capture=["result", "flag"]))
        lines = vectors.read_text().splitlines()
        self.assertEqual(lines[:2], ["launch z:1 a:3", "capture result:3 flag:1"])
        for row in lines[2:]:
            word, actual = (int(field, 16) for field in row.split())
            z, a = word & 1, word >> 1
            result = (~a if z else a + 1) & 7
            self.assertEqual(actual, result | ((word.bit_count() & 1) << 3))
        _, repeat = prepare_inputs(self.rtl, self.out / "repeat", top="mixed_wave")
        self.assertEqual(vectors.read_bytes(), repeat.read_bytes())
        _, different = prepare_inputs(self.rtl, self.out / "different", top="mixed_wave", seed=2)
        self.assertNotEqual(vectors.read_bytes(), different.read_bytes())
        with self.assertRaises(FileExistsError):
            prepare_inputs(self.rtl, self.out, top="other_wave")
        self.assertEqual(vectors.read_bytes(), repeat.read_bytes())

    def test_reject_unsupported_boundaries_before_export(self):
        rtl = """
            module test_wave(input clk, input [1:0] x, output logic y);
                logic [1:0] q;
                always_ff @(posedge clk) begin q <= x; y <= ^q; end
            endmodule
        """
        for before, after, reason in [
            ("test_wave", "test_pipe", "ending in _wave"),
            ("clk", "clock", "clock clk"),
            ("[1:0]", "[0:1]", "bit 0 least significant"),
            ("[1:0]", "[64:0]", "64 launch bits"),
            ("y <= ^q", "y <= q[0]", "direct register bypass"),
            ("y <= ^q", "y <= ^x", "raw input"),
        ]:
            with self.subTest(reason=reason):
                self.rtl.write_text(rtl.replace(before, after))
                with self.assertRaisesRegex(ValueError, reason):
                    prepare_inputs(self.rtl, self.out)
                self.assertFalse((self.out / "manifest.json").exists())
                self.assertFalse((self.out / "vectors.txt").exists())

    def test_reference_gate_coverage(self):
        self.assertEqual(GATES.keys(), check_wave.GATES)
