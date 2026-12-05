import unittest

import numpy as np

from drum_timing import first_drum_beat_origin, BarTempoMap, prefer_dynamic_clock


class FirstDrumBeatOriginTest(unittest.TestCase):
    def test_missed_first_hit_does_not_move_the_bar(self):
        sr = 8000
        bpm = 128
        first_beat = 8.14125
        next_beat = first_beat + 60 / bpm
        audio = np.zeros(12 * sr, dtype=np.float32)
        audio[int(first_beat * sr):int((first_beat + 0.08) * sr)] = 0.4
        audio[int(next_beat * sr):int((next_beat + 0.08) * sr)] = 0.8
        beats = np.arange(first_beat - 4 * 60 / bpm, next_beat + 60 / bpm, 60 / bpm)

        origin = first_drum_beat_origin(audio, sr, bpm, beats, {"kick": [next_beat]})
        self.assertAlmostEqual(origin, first_beat)

    def test_silence_before_first_hit_keeps_original_start(self):
        sr = 8000
        bpm = 128
        first_beat = 8.14125
        next_beat = first_beat + 60 / bpm
        audio = np.zeros(12 * sr, dtype=np.float32)
        audio[int(next_beat * sr):int((next_beat + 0.08) * sr)] = 0.8
        beats = np.arange(first_beat - 4 * 60 / bpm, next_beat + 60 / bpm, 60 / bpm)

        origin = first_drum_beat_origin(audio, sr, bpm, beats, {"kick": [next_beat]})
        self.assertAlmostEqual(origin, next_beat)


class PartialTempoMapTest(unittest.TestCase):
    def test_missing_beat_and_unobserved_bar_keep_local_clock(self):
        origin = .25
        periods = [.51, .49, .5, .51, .49, .5]
        full = [origin]
        for period in periods:
            for _ in range(4):
                full.append(full[-1] + period)
        observed = [t for i,t in enumerate(full) if i not in (2,9,10,11)]
        self.assertIsNone(BarTempoMap.from_tracked_beats(origin,120,observed))
        clock, report = BarTempoMap.from_partial_beats(origin,120,observed,full[-1])
        self.assertIsNotNone(clock)
        self.assertEqual(report["reason"],"accepted")
        self.assertEqual(report["nominal_bars"],1)
        self.assertEqual(clock.quarter_microseconds,(510000,490000,500000,510000,490000,500000))
        self.assertAlmostEqual(clock.seconds_at(24),full[-1])
        self.assertAlmostEqual(clock.quarter_at(clock.seconds_at(13.5)),13.5)

    def test_sparse_and_off_phase_tracks_rejected(self):
        clock, report = BarTempoMap.from_partial_beats(0,120,[0,.5,1],12)
        self.assertIsNone(clock)
        self.assertEqual(report["reason"],"insufficient_beats")
        clock, report = BarTempoMap.from_partial_beats(0,120,[.24+i*.5 for i in range(24)],12)
        self.assertIsNone(clock)
        self.assertEqual(report["reason"],"ambiguous_phase")


class HybridClockTest(unittest.TestCase):
    def test_selects_variable_clock_for_variable_onsets(self):
        clock = BarTempoMap(.25, [500000,520000,480000,510000]*3)
        onsets = [clock.seconds_at(i/4) for i in range(192)]
        accepted, report = prefer_dynamic_clock(
            {"kick":onsets}, .25,120,[4]*13,clock,[4]*12)
        self.assertTrue(accepted, report)
        self.assertEqual(report["dynamic"]["lost_or_merged"],0)

    def test_preserves_constant_clock_despite_denser_candidate(self):
        clock = BarTempoMap(.25, [500000,520000,480000,510000]*3)
        onsets = [.25+i*.125 for i in range(192)]
        accepted, report = prefer_dynamic_clock(
            {"kick":onsets}, .25,120,[4]*12,clock,[12]*12)
        self.assertFalse(accepted, report)
        self.assertEqual(report["reason"],"conservative_fixed_fallback")

    def test_rejects_sparse_and_lost_hits(self):
        clock = BarTempoMap(.25, [510000]*3)
        accepted, _ = prefer_dynamic_clock({"kick":[.25,1.]},.25,120,[4]*3,clock,[4]*3)
        self.assertFalse(accepted)
        onsets = [.25+i*.125 for i in range(192)]
        accepted, report = prefer_dynamic_clock(
            {"kick":onsets},.25,120,[4]*12,clock,[4]*3)
        self.assertFalse(accepted, report)
        self.assertGreater(report["dynamic"]["lost_or_merged"],report["fixed"]["lost_or_merged"])


if __name__ == '__main__':
    unittest.main()
