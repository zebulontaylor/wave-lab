"""Replay frozen bus forecasts without simulator state or a raw file."""

from copy import deepcopy
from pathlib import Path
import runpy
import unittest

if __package__:
    from . import predict
else:
    import predict

ROOT = Path(__file__).resolve().parent/"predictions"
PHYSICAL = predict.extract.PHYSICAL
ARCHIVE = PHYSICAL/"surfing/compile/evidence"
EXAMPLES = PHYSICAL.parent/"wave-eda/surfing/lower/examples.py"
read = predict.extract.read


class NewBlocks(unittest.TestCase):
    def test_predictions(self):
        examples = runpy.run_path(str(EXAMPLES))["vectors"]
        self.assertTrue((ROOT/"add8_wave_tt.json").exists())
        for file in sorted(ROOT.glob("*.json")):
            if file.stem.endswith("_audit"):
                continue
            plan = read(file)
            training = plan["training"]
            self.assertEqual(predict.prediction(training),plan["prediction"])
            name = training["hardware"]["name"]
            words = list(zip(training["words"], training["expected"], strict=True))
            self.assertEqual(words, [tuple(int(x,16) for x in line.split())
                                     for line in examples(name).splitlines()])
            audit = file.with_name(file.stem+"_audit.json")
            if not audit.exists():
                continue
            data = read(audit)
            other = data["challenge"]
            self.assertEqual(list(zip(other["words"],other["expected"],strict=True)),
                             [tuple(int(x,16) for x in line.split())
                              for line in examples(name,True).splitlines()])
            family = file.stem.split("_",1)[0]
            folder = ARCHIVE/family if family in ("opt","routed") else ARCHIVE
            key = file.stem.removeprefix(family+"_") if folder != ARCHIVE else file.stem
            if key == "dot4_wave_tt":
                original = [predict.certificate(PHYSICAL/"surfing/compile_dot/evidence"/f"{n}720.json")
                            for n in ("tt","holdout")]
            else:
                original = [predict.certificate(folder/(key+suffix+".json"))
                            for suffix in ("","_holdout")]
            self.assertEqual(data["reports"],original)
            self.assertEqual(predict.audit(plan,other,data["reports"]),data["outcome"])
            with self.assertRaisesRegex(ValueError,"repeats"):
                predict.audit(plan,training,data["reports"])
            changed = deepcopy(plan)
            changed["prediction"]["code"] = -1
            with self.assertRaisesRegex(ValueError,"unreproducible"):
                predict.audit(changed,other,data["reports"])

    def test_challenge_veto(self):
        plan = read(ROOT/"add8_wave_tt.json")
        data = read(ROOT/"add8_wave_tt_audit.json")
        other, reports = data["challenge"], data["reports"]
        for field,new in (("errors",{"reset":1}),("common_q_bands_ps",[[1580,1590]])):
            modified = deepcopy(reports)
            modified[1][field] = new
            self.assertIsNone(predict.audit(plan,other,modified)["release_code"])
        for field,new in (("deck_sha256","x"), ("read_ps",1580)):
            modified = deepcopy(reports)
            modified[1][field] = new
            with self.assertRaises(ValueError):
                predict.audit(plan,other,modified)

    def test_extended_window(self):
        for name,code in (("add8_wave_tt",141),("small_hd_wave_tt",103)):
            plan = read(ROOT/(name+".json"))
            self.assertEqual(code,plan["prediction"]["code"])
            train = plan["training"]
            q = predict.buses(train)
            self.assertIsNone(predict.search.train_words(
                720,train["expected"],q,width=len(train["hardware"]["q"])))
