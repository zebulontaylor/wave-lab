"""Exercise startup failures and the difference between matching Q and a safe read."""

from copy import deepcopy
import unittest

if __package__:
    from . import replay, search, sentinel
else:
    import replay
    import search
    import sentinel


class PhaseSearch(unittest.TestCase):
    def setUp(self):
        record, self.obs = replay.trace("tile680_coupled")
        self.words = record["source"]["words"]

    def test_known_answers(self):
        self.assertEqual(search.answer(0), 0)
        self.assertEqual(search.answer(0xffffffffffffffff), 0xe1384e1384)
        self.assertEqual(search.train(680,self.words,self.obs), 182)
        self.assertEqual(search.train(680,self.words,self.obs,later=True), 183)
        self.assertIsNone(search.select(680,self.words,self.obs,set()))
        self.assertIsNone(search.select(680,self.words,self.obs,{(640,183),(680,182)}))
        self.assertEqual(search.select(680,self.words,self.obs,{(680,183)}), 183)

    def test_other_blocks(self):
        for name, words, width, code in [
                ("routed_tt680", [0,900,123,552,471,471],10,183),
                ("folded_tt680_flat", [0,900,123,552,471,471],10,189)]:
            record, q = replay.trace(name)
            self.assertEqual(search.answers(record["source"]["words"],width),words)
            self.assertEqual(search.train_words(680,words,q,width=width),code)
            self.assertIsNone(search.train_words(680,words,q,width=width-1))
            self.assertIsNone(search.train_words(680,words,q,width=width+1))
            self.assertEqual(search.select_words(680,words,q,{(680,code)},width=width),code)

    def test_phase_resolution(self):
        self.assertEqual(search.train(680,self.words,self.obs[::2],later=True,divisions=32),184)
        self.assertIsNone(search.train(680,self.words,self.obs[::4],later=True,divisions=16))

    def test_missing_or_invalid_capture(self):
        self.assertIsNone(search.train(680,self.words,None))
        self.assertIsNone(search.select(680,self.words,self.obs,None))
        for bad in (None, [], [None]*6, [1<<40]*6, [False]*6):
            corrupted = deepcopy(self.obs)
            corrupted[182-search.PHASES.start] = bad
            self.assertIsNone(search.train(680,self.words,corrupted))
        clipped = self.obs[:-1] + [None]
        self.assertEqual(search.train(680,self.words,clipped,later=True),183)
        self.assertIsNone(search.select(680,self.words,clipped,{(680,183)}))
        self.assertIsNone(search.train(680,[0]*6,self.obs))
        self.assertIsNone(search.train(680,self.words,self.obs[:-1]))

    def test_shoulder_and_brackets(self):
        good = list(map(search.answer, self.words))
        def window(codes):
            return [good if k in codes else [0]*6 for k in search.PHASES]
        for codes in (range(65), range(160,192), range(182,225), range(180,184),
                      set(range(172,192))-{184}):
            self.assertIsNone(search.train(640,self.words,window(codes)))
        # A pass run can protect its center but lack room for a later shift.
        self.assertEqual(search.train(640,self.words,window(range(175,186))),180)
        self.assertIsNone(search.train(640,self.words,window(range(175,186)),later=True))

    def test_offline_veto(self):
        with self.assertRaisesRegex(ValueError, "changed hardware or clock"):
            replay.qualify({"tile680_coupled": ("guide640_heldout",)})
        r, q = replay.trace("tile680_coupled")
        r["common_q_bands_ps"] = [[1944.375-27,1944.375+27]]
        self.assertTrue(replay.check_at(r,q,183)["safe_on_burst"])
        r["common_q_bands_ps"][0][0] += .001
        self.assertFalse(replay.check_at(r,q,183)["safe_on_burst"])

    def test_mixed_sampling(self):
        good = list(map(search.answer,self.words))
        a = deepcopy(self.obs)
        b = deepcopy(self.obs)
        # Each sweep fails the first matching code, on different words.
        # A per-word strobe choice can still get that entire code right.
        a[173-160][1] ^= 1
        b[173-160][2] ^= 1
        r = replay.mixed(680,self.words,[a,b],{(680,183)},64)
        self.assertEqual(r, dict(candidates=[183,184],accepted=[183],can_inhibit=True))
        self.assertTrue(good == self.obs[173-160])

    def test_mask_and_heldout(self):
        data = replay.replay()
        self.assertEqual(data,replay.extract.read(replay.extract.HERE/"results.json"))
        rows = {r["training"]:r for r in data["cases"]}
        rejected = rows["tile640_coupled"]
        false_pass = rejected["policies"]["later"]["checks"]["tile640_coupled"]
        self.assertTrue(false_pass["q_match"])
        self.assertGreater(false_pass["reserve_ps"],0)
        self.assertIn("sink_overlap",false_pass["other_failures"])
        self.assertIsNone(rejected["release_code"])
        neighbor = rows["tile650_coupled"]["policies"]["later"]["checks"]["tile650_neighbor"]
        self.assertTrue(neighbor["q_match"])
        self.assertEqual(neighbor["reserve_ps"],20.8125)
        self.assertIn("data_overlap",neighbor["other_failures"])
        self.assertIsNone(rows["tile650_coupled"]["release_code"])
        self.assertLess(rows["ss"]["policies"]["middle"]["checks"]["ss"]["reserve_ps"],0)
        self.assertGreater(rows["ss"]["policies"]["later"]["checks"]["ss"]["reserve_ps"],0)
        for name, row in rows.items():
            if row["release_code"] is not None:
                self.assertIn(row["release_code"], row["qualified"])
                self.assertTrue(all(r["safe_on_burst"] for r in row["policies"]["later"]["checks"].values()))
        self.assertEqual(rows["tile680_coupled"]["policies"]["later"]["code"],183)
        self.assertEqual(rows["guide640_coupled"]["policies"]["later"]["code"],192)
        self.assertEqual(rows["guide640_coupled"]["qualified"],rows["guide_split"]["qualified"])
        self.assertIsNone(rows["guide640_coupled"]["release_code"])
        self.assertEqual(rows["guide_split"]["policies"]["later"]["code"],193)
        self.assertFalse(any(replay.qualify({"tile680_coupled":()}).values()))
        mixed = rows["tile680_coupled"]["mixed"]["64"]
        self.assertEqual(mixed["candidates"],[182,183,184])
        self.assertTrue(mixed["can_inhibit"])
        self.assertNotIn(182,mixed["accepted"])


class ResetScreen(unittest.TestCase):
    def test_duplicate_heavy_driver(self):
        folded = sentinel.reading("routed_tt680")
        self.assertEqual(sentinel.select_pairs(folded,folded,2), [92,216])
        self.assertEqual(sentinel.select_pairs(folded,folded,4), [92,180,216,140])
        with self.assertRaisesRegex(ValueError,"connectivity"):
            sentinel.select_pairs(sentinel.reading(sentinel.ANCHOR),folded,2)

    def test_reset_misses(self):
        summary = sentinel.report()
        self.assertEqual(summary,sentinel.read(sentinel.HERE/"sentinels.json"))
        guided = summary["cases"]["guide640_extremes"]
        self.assertEqual(guided["failures"],[331])
        self.assertEqual(guided["misses"],["original_4"])
        self.assertEqual(summary["pairs"]["guide640_coupled"]["local_2"],[379,331])
        alarms = summary["training_only"]
        self.assertTrue(alarms["tile650_coupled"]["training_alarm"])
        self.assertFalse(alarms["guide640_coupled"]["training_alarm"])
        self.assertIn("guide640_extremes",alarms["guide640_coupled"]["failed_bursts"])
