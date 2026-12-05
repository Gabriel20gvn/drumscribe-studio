"""Opt-in 12-subdivision MusicXML writer regression; no inference or publication."""
import unittest
from unittest.mock import Mock
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
from music21 import midi
import xml.etree.ElementTree as ET
from benchmark_pipeline import events_from_score
from drum_timing import BarTempoMap
from processor import _write_triplet_drum_midi, _build_drum_musicxml, transcribe_drums_and_lyrics, _choose_research_score_grid, _choose_research_measure_grids, _release_pre_whisper_cache, _refine_research_grid_origin

class TripletExportTests(unittest.TestCase):
    def test_default_is_legacy_four(self):
        events = [[(1, {"kick", "hihat"}), (15, set())]]
        default = _build_drum_musicxml("test", 120, events, {})
        self.assertEqual(default, _build_drum_musicxml("test", 120, events, {}, subdivisions=4))
        root = ET.fromstring(default)
        self.assertEqual(root.findtext(".//divisions"), "4")
        self.assertIsNone(root.find(".//time-modification"))

    def test_triplets_chords_voices_and_bar_boundary(self):
        events = [[(1, {"kick", "hihat"}), (1, {"snare", "tom"}), (46, set())],
                  [(2, set()), (1, {"crash"}), (45, set())]]
        root = ET.fromstring(_build_drum_musicxml("test", 120, events, {}, .25, subdivisions=12))
        self.assertEqual(root.findtext(".//divisions"), "12")
        self.assertEqual(root.findtext(".//backup/duration"), "48")
        for n in root.findall(".//note"):
            self.assertEqual(n.findtext("duration"), "1")
            self.assertEqual(n.findtext("type"), "32nd")
            self.assertEqual(n.findtext("time-modification/actual-notes"), "3")
            self.assertEqual(n.findtext("time-modification/normal-notes"), "2")
        for m in root.findall(".//measure"):
            for voice in {n.findtext("voice") for n in m.findall("note")}:
                notes = [n for n in m.findall("note") if n.findtext("voice") == voice and n.find("chord") is None]
                self.assertEqual(sum(int(n.findtext("duration")) for n in notes), 48)
                self.assertEqual(sum(n.find("notations/tuplet[@type='start']") is not None for n in notes), 16)
                self.assertEqual(sum(n.find("notations/tuplet[@type='stop']") is not None for n in notes), 16)
        actual = dict(events_from_score(root, 120, .25))
        for piece, timestamp in {"kick":.25, "hihat":.25, "snare":.25+1/24, "tom":.25+1/24, "crash":2.25+2/24}.items():
            self.assertAlmostEqual(actual[piece], timestamp)

    def test_invalid_grid_or_measure(self):
        for subdivisions, events in ((6, [(24, set())]), (12, [(47, set())])):
            with self.subTest(subdivisions=subdivisions):
                with self.assertRaises(ValueError):
                    _build_drum_musicxml("test", 120, [events], {}, subdivisions=subdivisions)

    def test_research_pipeline_musicxml_and_midi_share_onsets(self):
        events = {"kick":[0.0, 2.0], "snare":[1/24], "tom":[],
                  "hihat":[0.0], "crash":[2.0+2/24]}
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"DRUMSCRIBE_RESEARCH_ONLY":"1", "DRUMSCRIBE_SCORE_GRID":"12"}), \
                 patch("processor.librosa.load", return_value=(np.zeros(22050*4),22050)), \
                 patch("processor.librosa.get_duration", return_value=4.0), \
                 patch("processor.librosa.beat.beat_track", return_value=(120, np.array([0,1]))), \
                 patch("processor.librosa.frames_to_time", return_value=np.array([0.0,.5])), \
                 patch("processor._refine_bpm_from_beats", return_value=120), \
                 patch("processor._transcribe_drum_events_adtof", return_value=events), \
                 patch("processor._detect_ghost_snare_times", return_value=set()), \
                 patch("processor.first_drum_beat_origin", return_value=0.0):
                result = transcribe_drums_and_lyrics("unused.wav", None, "test", tmp)
            root = ET.parse(Path(tmp)/result["musicxml"]).getroot()
            self.assertEqual(root.findtext(".//divisions"), "12")
            expected = sorted((piece, time) for piece, times in events.items() for time in times)
            actual = sorted(events_from_score(root, 120, 0))
            self.assertEqual(len(actual), len(expected))
            for (ap, at), (ep, et) in zip(actual, expected):
                self.assertEqual(ap, ep)
                self.assertAlmostEqual(at, et)
            mf = midi.MidiFile()
            mf.open(str(Path(tmp)/result["midi"]))
            try:
                mf.read()
            finally:
                mf.close()
            self.assertEqual(mf.ticksPerQuarterNote, 480)
            tick = 0
            notes = []
            for event in mf.tracks[0].events:
                if isinstance(event, midi.DeltaTime):
                    tick += event.time
                elif event.isNoteOn():
                    self.assertEqual(event.channel, 10)
                    notes.append((tick, event.pitch))
            self.assertEqual(sorted(notes), [(0,36),(0,42),(40,38),(1920,36),(2000,49)])

    def test_conservative_auto_grid_without_reference(self):
        bpm = 120
        origin = .5
        straight = [origin + i / 8 for i in range(80)]
        triplets = [origin + i / 24 for i in range(120)]
        self.assertEqual(_choose_research_score_grid({"kick":straight}, origin, bpm), 4)
        self.assertEqual(_choose_research_score_grid({"kick":triplets}, origin, bpm), 12)
        self.assertEqual(_choose_research_score_grid({"kick":triplets[:8]}, origin, bpm), 4)
        self.assertEqual(_choose_research_score_grid({"kick":straight,"snare":straight}, origin, bpm), 4)

    def test_auto_grid_timing_budget_and_complexity(self):
        # At 110 BPM, a 30 ms displacement is below the original
        # beat-relative improvement threshold, but 12 slots retain
        # it within the absolute timing budget.
        beat = 60 / 110
        origin = .5
        straight = [origin + i * beat / 4 for i in range(80)]
        small_jitter = [v + (.012 if i % 2 else -.012) for i, v in enumerate(straight)]
        displaced = [v + .030 for v in straight]
        sparse = [v + (.030 if i % 10 == 1 else 0) for i, v in enumerate(straight)]
        self.assertEqual(_choose_research_score_grid({"kick":small_jitter}, origin, 110), 4)
        self.assertEqual(_choose_research_score_grid({"kick":displaced}, origin, 110), 12)
        self.assertEqual(_choose_research_score_grid({"kick":sparse}, origin, 110), 4)
        # Simultaneous hits must not artificially increase evidence.
        self.assertEqual(_choose_research_score_grid({"kick":sparse,"snare":sparse}, origin, 110), 4)

    def test_adaptive_mixed_bars_musicxml_midi_and_boundaries(self):
        # Straight, triplet, straight: the same fixed beat clock in all bars.
        events = {"kick":[0.0, 1.99, 4.0], "snare":[2.0+1/24], "tom":[],
                  "hihat":[i/8 for i in range(16)] +
                          [2+i/24 for i in range(48)] +
                          [4+i/8 for i in range(16)], "crash":[3.99]}
        self.assertEqual(_choose_research_measure_grids(events, 0, 120, 3), [4,12,4])
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"DRUMSCRIBE_RESEARCH_ONLY":"1", "DRUMSCRIBE_SCORE_GRID":"adaptive"}), \
                 patch("processor.librosa.load", return_value=(np.zeros(22050*6),22050)), \
                 patch("processor.librosa.get_duration", return_value=6.0), \
                 patch("processor.librosa.beat.beat_track", return_value=(120, np.array([0,1]))), \
                 patch("processor.librosa.frames_to_time", return_value=np.array([0.0,.5])), \
                 patch("processor._refine_bpm_from_beats", return_value=120), \
                 patch("processor._transcribe_drum_events_adtof", return_value=events), \
                 patch("processor._detect_ghost_snare_times", return_value=set()), \
                 patch("processor.first_drum_beat_origin", return_value=0.0):
                result = transcribe_drums_and_lyrics("unused.wav", None, "mixed", tmp)
            root = ET.parse(Path(tmp)/result["musicxml"]).getroot()
            self.assertEqual(root.findtext(".//divisions"), "12")
            bars = root.findall(".//measure")
            self.assertEqual([b.find(".//time-modification") is not None for b in bars], [False,True,False])
            for bar in bars:
                for voice in {n.findtext("voice") for n in bar.findall("note")}:
                    notes = [n for n in bar.findall("note") if n.findtext("voice") == voice and n.find("chord") is None]
                    self.assertEqual(sum(int(n.findtext("duration")) for n in notes), 48)
            actual = sorted(events_from_score(root, 120, 0))
            expected = sorted((piece, time if time not in (1.99,3.99) else round(time))
                              for piece, times in events.items() for time in times)
            self.assertEqual(len(actual), len(expected))
            for (ap, at), (ep, et) in zip(actual, expected):
                self.assertEqual(ap, ep)
                self.assertAlmostEqual(at, et)
            mf = midi.MidiFile()
            mf.open(str(Path(tmp)/result["midi"]))
            try:
                mf.read()
            finally:
                mf.close()
            tick = 0
            notes = []
            for event in mf.tracks[0].events:
                if isinstance(event, midi.DeltaTime):
                    tick += event.time
                elif event.isNoteOn():
                    self.assertEqual(event.channel, 10)
                    notes.append((tick, event.pitch))
            pitches = {"kick":36,"snare":38,"hihat":42,"crash":49}
            self.assertEqual(sorted(notes), sorted((round(time*960), pitches[piece]) for piece,time in expected))

    def test_adaptive_fine_track_preserves_sparse_and_boundary_notes(self):
        # Fine track followed by a sparse bar: insufficient local samples
        # must not flatten a real triplet. A straight-only bar may simplify.
        events = {"hihat": [i / 24 for i in range(48)] + [4 + i / 8 for i in range(16)],
                  "kick": [2 + 1 / 24, 3.99], "snare": [2 + 2 / 24]}
        self.assertEqual(_choose_research_score_grid(events, 0, 120), 12)
        self.assertEqual(_choose_research_measure_grids(events, 0, 120, 3), [12, 12, 4])
        # A note just before the bar line rounds to the next bar, not
        # to an off-grid position in its previous measure.
        self.assertEqual(_choose_research_measure_grids(
            {"kick": [i / 24 for i in range(48)] + [1.99]}, 0, 120, 2), [12, 4])

    def test_pre_whisper_cache_advice_is_best_effort_and_preserves_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("drums.wav", "bass.wav", "vocals.wav", "unrelated.wav"):
                (root / name).write_bytes(name.encode())
            advised = []
            def capture(fd, offset, length, advice):
                self.assertEqual((offset, length, advice), (0, 0, 6))
                advised.append(os.fstat(fd).st_ino)
                raise OSError("optional cache advice unavailable")
            with patch("os.posix_fadvise", side_effect=capture, create=True), \
                 patch("os.POSIX_FADV_DONTNEED", 6, create=True):
                _release_pre_whisper_cache(tmp)
            self.assertCountEqual(advised, [(root / name).stat().st_ino
                                           for name in ("drums.wav", "bass.wav")])
            for name in ("drums.wav", "bass.wav", "vocals.wav", "unrelated.wav"):
                self.assertEqual((root / name).read_bytes(), name.encode())

    def test_bounded_research_preserves_whisper_arguments_and_lyrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            vocals = Path(tmp) / "vocals.wav"
            vocals.touch()
            events = {"kick":[0.0, 2.0], "snare":[0.5], "tom":[],
                      "hihat":[0.0], "crash":[]}
            model = Mock()
            model.transcribe.return_value = {"segments":[
                {"words":[{"start":0.1,"word":"First"},{"start":2.1,"word":"Second"}]},
                {"start":2.5,"text":"Third"},
            ]}
            results = []
            for bounded in ("0", "1"):
                with patch.dict(os.environ, {"DRUMSCRIBE_RESEARCH_ONLY":"1",
                                             "DRUMSCRIBE_BOUNDED_AUDIO":bounded,
                                             "DRUMSCRIBE_SCORE_GRID":"adaptive"}), \
                     patch("processor.librosa.load", return_value=(np.zeros(22050*4),22050)), \
                     patch("processor.librosa.get_duration", return_value=4.0), \
                     patch("processor.librosa.beat.beat_track", return_value=(120, np.array([0,1]))), \
                     patch("processor.librosa.frames_to_time", return_value=np.array([0.0,.5])), \
                     patch("processor._refine_bpm_from_beats", return_value=120), \
                     patch("processor._transcribe_drum_events_adtof", return_value=events), \
                     patch("processor._detect_ghost_snare_times", return_value=set()), \
                     patch("processor.first_drum_beat_origin", return_value=0.0), \
                     patch("processor.whisper.load_model", return_value=model) as loader, \
                     patch("processor._release_pre_whisper_cache") as advice:
                    result = transcribe_drums_and_lyrics("unused.wav", str(vocals), "test", tmp)
                loader.assert_called_once_with("small")
                self.assertEqual(advice.call_count, int(bounded))
                model.transcribe.assert_called_with(str(vocals), language="pt", word_timestamps=True)
                xml = (Path(tmp) / result["musicxml"]).read_bytes()
                midi_data = (Path(tmp) / result["midi"]).read_bytes()
                root = ET.fromstring(xml)
                self.assertEqual([m.findtext("direction/direction-type/words")
                                  for m in root.findall(".//measure")], ["First", "Second Third"])
                results.append((xml, midi_data))
            self.assertEqual(results[0], results[1])

    def test_phase_refinement_requires_consistent_held_out_improvement(self):
        origin = .5
        for delta in (.018, -.018, 0.0):
            with self.subTest(delta=delta):
                onsets = [origin + i / 8 + delta for i in range(80)]
                self.assertAlmostEqual(_refine_research_grid_origin({"kick":onsets}, origin, 120),
                                       origin + delta, places=3)
                self.assertAlmostEqual(_refine_research_grid_origin(
                    {"kick":onsets,"hihat":onsets}, origin, 120), origin + delta, places=3)
        inconsistent = [origin + i / 8 + (.018 if i < 40 else -.018)
                        for i in range(80)]
        self.assertEqual(_refine_research_grid_origin({"kick":inconsistent}, origin, 120), origin)
        self.assertEqual(_refine_research_grid_origin({"kick":inconsistent[:10]}, origin, 120), origin)
        self.assertEqual(_refine_research_grid_origin({"kick":[float("nan")]}, origin, 120), origin)

    def test_adaptive_phase_is_shared_by_score_and_audio_offset(self):
        origin = .5
        onsets = [origin + .018 + i / 8 for i in range(80)]
        events = {"kick":onsets, "snare":[], "hihat":[], "tom":[], "crash":[]}
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"DRUMSCRIBE_RESEARCH_ONLY":"1", "DRUMSCRIBE_SCORE_GRID":"adaptive"}), \
                 patch("processor.librosa.load", return_value=(np.zeros(22050*12),22050)), \
                 patch("processor.librosa.get_duration", return_value=12.0), \
                 patch("processor.librosa.beat.beat_track", return_value=(120, np.array([0,1]))), \
                 patch("processor.librosa.frames_to_time", return_value=np.array([0.0,.5])), \
                 patch("processor._refine_bpm_from_beats", return_value=120), \
                 patch("processor._transcribe_drum_events_adtof", return_value=events), \
                 patch("processor._detect_ghost_snare_times", return_value=set()), \
                 patch("processor.first_drum_beat_origin", return_value=origin):
                result = transcribe_drums_and_lyrics("unused.wav", None, "phase", tmp)
            self.assertAlmostEqual(result["audio_offset_seconds"], .518, places=3)
            self.assertEqual(result["bpm"], 120)
            root = ET.parse(Path(tmp)/result["musicxml"]).getroot()
            self.assertEqual(root.findtext(".//miscellaneous-field[@name='drumscribe-audio-offset-seconds']"), "0.518")
            actual = events_from_score(root, 120, result["audio_offset_seconds"])
            self.assertEqual(len(actual), len(onsets))
            for (piece, at), expected in zip(actual, onsets):
                self.assertEqual(piece, "kick")
                self.assertAlmostEqual(at, expected, places=3)
            mf = midi.MidiFile()
            mf.open(str(Path(tmp)/result["midi"]))
            try:
                mf.read()
            finally:
                mf.close()
            tick = 0
            hits = []
            for event in mf.tracks[0].events:
                if isinstance(event, midi.DeltaTime):
                    tick += event.time
                elif event.isNoteOn():
                    hits.append(tick)
            self.assertEqual(hits, [120*i for i in range(80)])

    def test_bar_clock_roundtrip_and_variable_tempo_exports(self):
        origin = .25
        periods = [.50, .52, .48, .51]
        beats = [origin]
        for period in periods:
            for _ in range(4):
                beats.append(beats[-1] + period)
        clock = BarTempoMap.from_tracked_beats(origin, 120, beats)
        self.assertIsNotNone(clock)
        self.assertEqual(clock.quarter_microseconds, (500000, 520000, 480000, 510000))
        for q in [-.5, 0, 3.75, 4, 7.5, 8, 12, 16, 17]:
            self.assertAlmostEqual(clock.quarter_at(clock.seconds_at(q)), q)
        self.assertAlmostEqual(clock.seconds_at(8), beats[8])
        self.assertGreater(abs(clock.seconds_at(8) - (origin+8*.5)), .05)
        self.assertIsNone(BarTempoMap.from_tracked_beats(origin, 120, beats[:8]))
        self.assertIsNone(BarTempoMap.from_tracked_beats(origin, 120, beats[:6]+beats[7:]))
        self.assertIsNone(BarTempoMap.from_tracked_beats(origin+0.2, 120, beats))

        bars = [[(12, {"kick"}), (36, set())],
                [(6, set()), (6, {"kick"}), (36, set())],
                [(24, set()), (12, {"kick"}), (12, set())],
                [(36, set()), (12, {"kick"})]]
        root = ET.fromstring(_build_drum_musicxml("variable", 120, bars, {}, origin,
                            subdivisions=12, measure_bpms=clock.bpms))
        expected = [clock.seconds_at(q) for q in (0, 4.5, 10, 15)]
        actual = [at for piece, at in events_from_score(root, 120, origin)]
        self.assertEqual(len(actual), len(expected))
        for a, e in zip(actual, expected):
            self.assertAlmostEqual(a, e, places=6)
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "variable.mid")
            _write_triplet_drum_midi(path, 120, bars, measure_bpms=clock.bpms)
            mf = midi.MidiFile()
            mf.open(path)
            try:
                mf.read()
            finally:
                mf.close()
            previous = 0
            seconds = origin
            period = .5
            actual = []
            for event in mf.tracks[0].events:
                if isinstance(event, midi.DeltaTime):
                    seconds += event.time / mf.ticksPerQuarterNote * period
                    previous += event.time
                elif event.type == midi.MetaEvents.SET_TEMPO:
                    period = int.from_bytes(event.data, "big") / 1_000_000
                elif event.isNoteOn():
                    actual.append(seconds)
            self.assertEqual(len(actual), len(expected))
            for a, e in zip(actual, expected):
                self.assertAlmostEqual(a, e, places=6)

    def test_dynamic_pipeline_tracks_bar_tempo_and_legacy_opt_out(self):
        origin = .25
        periods = [.5, .52, .48, .51]
        beats = [origin]
        for period in periods:
            for _ in range(4):
                beats.append(beats[-1]+period)
        clock = BarTempoMap.from_tracked_beats(origin, 120, beats)
        onsets = [clock.seconds_at(i/4) for i in range(64)]
        events = {"kick":onsets, "snare":[], "hihat":[], "tom":[], "crash":[]}
        with tempfile.TemporaryDirectory() as tmp:
            for mode, research in (("dynamic","1"),("dynamic","0"),("adaptive","1")):
                with patch.dict(os.environ, {"DRUMSCRIBE_RESEARCH_ONLY":research, "DRUMSCRIBE_SCORE_GRID":mode}), \
                     patch("processor.librosa.load", return_value=(np.zeros(22050*9),22050)), \
                     patch("processor.librosa.get_duration", return_value=beats[-1]), \
                     patch("processor.librosa.beat.beat_track", return_value=(120, np.arange(len(beats)))), \
                     patch("processor.librosa.frames_to_time", return_value=np.array(beats)), \
                     patch("processor._refine_bpm_from_beats", return_value=120), \
                     patch("processor._transcribe_drum_events_adtof", return_value=events), \
                     patch("processor._detect_ghost_snare_times", return_value=set()), \
                     patch("processor.first_drum_beat_origin", return_value=origin), \
                     patch("processor._refine_research_grid_origin", return_value=origin):
                    result = transcribe_drums_and_lyrics("unused.wav", None, "dynamic", tmp)
                root = ET.parse(Path(tmp)/result["musicxml"]).getroot()
                tempos = root.findall("./part/measure/direction/sound")
                if mode=="dynamic" and research=="1":
                    self.assertEqual(len(tempos),4)
                    self.assertEqual(result["measures"],4)
                    actual = sorted(at for piece, at in events_from_score(root,result["bpm"],origin))
                    self.assertEqual(len(actual),len(onsets))
                    for a,e in zip(actual,onsets):
                        self.assertAlmostEqual(a,e,places=6)
                else:
                    self.assertEqual(len(tempos),1)
                    self.assertEqual(root.findtext(".//divisions"), "4" if research=="0" else "12")


    def test_tom_threshold_sweep_same_activation_and_chunk_boundary(self):
        from processor import _research_tom_threshold_candidates
        from adtof_pytorch import LABELS_5, FRAME_RNN_THRESHOLDS, PeakPicker
        x = np.zeros((1,100,5), dtype=np.float32)
        i = LABELS_5.index(47)
        x[0,20,i] = .28
        x[0,50,i] = .60
        x[0,90,i] = .60  # excluded by the chunk's ownership boundary
        x[0,35,LABELS_5.index(38)] = .95  # snare must not become a tom
        candidates = _research_tom_threshold_candidates(x,10.,10.8,10.)
        self.assertEqual(candidates["0.20"],[10.2,10.5])
        self.assertEqual(candidates["0.32"],[10.5])
        self.assertEqual(candidates["0.44"],[10.5])
        baseline = PeakPicker(thresholds=FRAME_RNN_THRESHOLDS,fps=100).pick(x,labels=LABELS_5)[0][47]
        self.assertEqual(candidates["0.32"],[10.+v for v in baseline if v<.8])
