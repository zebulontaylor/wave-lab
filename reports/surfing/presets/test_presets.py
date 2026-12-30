"""Exercise input-free clock estimation and the held-out failure."""

from contextlib import redirect_stdout
from io import StringIO
import unittest

if __package__:
    from . import verify, count_check
else:
    import verify, count_check


class Presets(unittest.TestCase):
    def test_guarded_windows(self):
        decode = verify.probe.decode
        for code, (delay, width) in verify.probe.BANDS.items():
            for i, pair in enumerate((delay, width)):
                for end, direction in zip(pair, (1, -1)):
                    v = [sum(delay)/2, sum(width)/2]
                    v[i] = end + direction*10
                    self.assertEqual(decode([v, v]), code)
                    v[i] = end
                    self.assertEqual(decode([v, v]), 0)
        for missing in ([], [(960, 230)], [(960, 230), (600, 140)],
                        [(960, 230), (960, float("nan"))], [(960, 140)]*2):
            self.assertEqual(decode(missing), 0)

    def test_runt(self):
        # One pulse crosses half supply but never reaches 90%.
        wave = [(0, 0), (1e-12, .8), (2e-12, 0)]
        self.assertEqual(verify.probe.inspect(wave, 1, 1, 1), [])
        wave[1] = (1e-12, 1)
        self.assertEqual(verify.probe.inspect(wave, 1, 1, 1), [(.5, 1.5)])

    def test_unqualified_alias(self):
        with redirect_stdout(StringIO()):
            data = verify.verify()
        tt = data["cut2"]
        overlap = [tt[key]["read_ps"] for key in ("tt_w095", "tt100", "split", "witness", "tt175")]
        self.assertEqual([max(x[0] for x in overlap)+20, min(x[1] for x in overlap)-20],
                         [1532.5, 1532.5])
        self.assertEqual(tt["tt175"]["read_margin_ps"], 7.5)
        self.assertEqual(tt["tt185"]["unsettled"], [(2, i) for i in (0,10,20,30)])
        self.assertEqual(tt["tt185"]["read_ps"][1] - tt["tt175"]["read_ps"][0], -5)
        self.assertEqual(tt["tt100"]["residual_ps"], .5)
        self.assertEqual(data["tail3"]["witness"]["residual_ps"], 18)

    def test_counter_veto(self):
        permit = count_check.ring.permit
        self.assertEqual([permit(2,c) for c in (320,321,330,331,None)], [0,2,2,0,0])
        self.assertEqual([permit(code,325) for code in range(4)], [0,1,2,3])
        with redirect_stdout(StringIO()):
            results = count_check.verify()
        baseline = results[1.8,100,0]
        self.assertEqual(results[1.75,25,-25], baseline)
        self.assertEqual(results[1.78,25,0]["decision"], "boundary")
        self.assertEqual(results[1.81,25,0]["decision"], "boundary")
        self.assertEqual(results[1.85,25,25]["decision"], "boundary")
        self.assertEqual(results[1.85,25,25]["selected"], 2)
