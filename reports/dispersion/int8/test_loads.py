"""Check the isolated load controls against the schedule and the array traces."""

import csv
import unittest

import loads


def data(filename):
    with (loads.HERE / filename).open() as stream:
        return list(csv.DictReader(stream))


class LoadControl(unittest.TestCase):
    def test_pin_identity_and_interpolation(self):
        pins={r["relay"]:r for r in loads.relays()}
        expected=156
        measured=data("loads.csv")
        self.assertEqual(len(pins),expected)
        self.assertEqual(len(measured),expected)
        self.assertEqual(len(set(r["samples_sha256"] for r in measured)),expected)
        self.assertEqual(sum(r["extrapolated"]=="True" for r in measured),90)
        for row in measured:
            pin=pins.pop(row["relay"])
            load=float(row["load_ff"])
            self.assertEqual(pin["load_ff"],row["load_ff"])
            self.assertEqual(row["extrapolated"]=="True",load<5 or load>15)
            self.assertLess(float(row["zero_peak_v"]),.18)
            for kind,prediction in zip(loads.QUANTITIES,loads.relay_timing(load),strict=True):
                self.assertAlmostEqual(float(row[kind+"_ps"])-prediction,
                                       float(row[kind+"_error_ps"]),delta=.000051)
        self.assertEqual(max(abs(float(r["rise_error_ps"])) for r in measured),.2639)

    def test_bit_one_of_pe_one(self):
        load,=[r for r in data("loads.csv") if r["relay"]=="pe1_l1_19"]
        pulses=[r for r in data("array_pulses.csv") if r["relay"]=="pe1_l1_19"]
        self.assertEqual(len(pulses),3)
        self.assertAlmostEqual(float(load["rise_ps"]),130.355,places=3)
        for pulse in pulses:
            self.assertEqual(float(load["load_ff"]),float(pulse["load_ff"]))
            self.assertGreater(float(pulse["e_to_x50_ps"])-float(load["rise_ps"]),11)
            self.assertLess(abs(float(load["rise_ps"])-float(pulse["sdf_e_to_x_ps"])),.06)
