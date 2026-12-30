"""Exercise the bounded clock search without running circuit simulation."""

from hashlib import sha256
import json
import unittest

if __package__:
    from . import operating, predict
else:
    import operating
    import predict


class LaunchSearch(unittest.TestCase):
    def setUp(self):
        self.graph = {"inputs":[0,1],"outputs":[2],"depth":4}
        self.rows = [(0,0),(1,1)]
        self.calls = []

    def burst(self,t,h,offset,tail,*,error=None,spare=30,center=180):
        self.calls.append((t,h,offset,tail))
        digest = sha256(json.dumps(self.graph,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        hardware = dict(graph_sha256=digest,corner="tt",q=["q0"],period_ps=t,
                        high_ps=h,data_offset_ps=offset,last_code=64*tail-32)
        samples = [["0","1"] if abs(k-center)<14 else ["1","0"] for k in predict.grid(hardware)]
        row = dict(hardware=hardware,words=[0,1],expected=[0,1],q=samples,
                   samples_sha256="a"*64,deck_sha256="b"*64)
        delay = t*(center+1)/64
        distance = 20+predict.search.uncertainty(delay)+spare
        report = dict(source=dict(period_ps=t,high_ps=h,words=[0,1]),expected=[0,1],
                      samples_sha256=row["samples_sha256"],deck_sha256=row["deck_sha256"],
                      graph_sha256=digest,errors={} if not error else {error:1},
                      verdict="fail" if error else "pass",
                      common_q_bands_ps=[[delay-distance,delay+distance]])
        return row,report

    def run_grid(self, simulator, **opts):
        return operating.search("tt",self.graph,self.rows,simulator,**opts)

    def test_first_qualified_period_then_largest_margin(self):
        def simulate(t,h,d,tail):
            return self.burst(t,h,d,tail,error="sink_runt" if t == 640 else None,
                              spare=31 if h>340 else 28)

        ledger,plan,_ = self.run_grid(simulate,periods=[720,640,680],duties=[500,625],offsets=[70,-40])
        self.assertEqual(len(self.calls),8)
        self.assertEqual((ledger["period_ps"],ledger["high_ps"],ledger["offset_ps"]),(680,425,70))
        self.assertEqual(plan["prediction"]["code"],181)
        self.assertEqual(ledger["attempts"][0]["errors"],{"sink_runt":1})
        self.assertEqual(ledger["attempts"][6]["status"],"selected")

    def test_exhausted(self):
        ledger,plan,report = self.run_grid(lambda *a:self.burst(*a,spare=-1))
        self.assertEqual(ledger["status"],"inhibit")
        self.assertEqual([x[0] for x in self.calls],[640,680,720,800])
        self.assertIsNone(plan)
        self.assertIsNone(report)

    def test_early_checks(self):
        self.rows = [(0,0),(3,0)]
        with self.assertRaisesRegex(ValueError,"static"):
            self.run_grid(self.burst)
        self.assertEqual(self.calls,[])

    def test_no_inference_from_estimate(self):
        def screen(corner,t,h,d):
            return dict(impossible=t==640,prediction="fail",reason="test bound")

        ledger,_,_ = self.run_grid(self.burst,screen=screen,duties=[5,500])
        self.assertEqual(self.calls,[(680,340,70,5)])
        self.assertEqual(ledger["attempts"][1]["status"],"skipped")

    def test_deep_and_wrong_sources(self):
        self.graph["depth"] = 24
        ledger,plan,_ = self.run_grid(lambda *a:self.burst(*a,center=427))
        self.assertEqual(ledger["tail_cycles"],10)
        self.assertEqual(plan["prediction"]["code"],428)
        with self.assertRaisesRegex(ValueError,"candidate changed"):
            self.run_grid(lambda t,h,d,n:self.burst(t,h,d+1,n))

    def test_predeclared_recovery(self):
        frozen = operating.policy("tt",self.graph,recovery=2)
        def simulate(t,h,d,tail):
            return self.burst(t,h,d,tail,error="reset" if d == 70 else None)

        ledger,plan,_ = self.run_grid(simulate,recovery=2)
        self.assertEqual(ledger["policy_sha256"],frozen["policy_sha256"])
        self.assertEqual(len(ledger["attempts"]),5)
        self.assertEqual(ledger["attempts"][-1]["stage"],"recovery")
        self.assertIsNotNone(plan)
        failed,_,_ = self.run_grid(lambda *a:self.burst(*a,error="runt"),recovery=2)
        self.assertEqual(len(failed["attempts"]),6)
        self.assertEqual(failed["status"],"inhibit")
        with self.assertRaises(ValueError):
            self.run_grid(self.burst,recovery=3)

    def test_propagate_infrastructure_failure(self):
        def unavailable(*args):
            raise RuntimeError("no data")
        with self.assertRaisesRegex(RuntimeError,"no data"):
            self.run_grid(unavailable)
