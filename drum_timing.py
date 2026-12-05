"""Find the first audible drum beat before the model's first detected hit."""

from bisect import bisect_left, bisect_right
import math

import numpy as np


def first_drum_beat_origin(y, sr, bpm, beat_times, drum_events):
    """Anchor the score to a clear drum onset, even if ADTOF missed that hit.

    Beat tracking gives quarter notes, but no bar number. We use its beat phase
    and inspect up to four earlier beats in the separated drum stem. A quieter
    transient is accepted only when it stands well above the surrounding audio.
    """
    onsets = [float(t) for times in drum_events.values() for t in times]
    if not onsets:
        return 0.0
    first_hit = min(onsets)
    beats = np.asarray(beat_times, dtype=float)
    prior_beats = beats[beats <= first_hit + 0.10]
    if prior_beats.size:
        base = float(prior_beats[-1])
    elif beats.size:
        base = min(first_hit, float(beats[0]))
    else:
        base = first_hit
    if not np.isfinite(bpm) or bpm <= 0 or sr <= 0:
        return base

    interval = 60.0 / bpm
    candidates = [base - n * interval for n in range(4, -1, -1) if base - n * interval >= 0]
    samples = np.asarray(y, dtype=float)

    def rms(start, end):
        a = max(0, int(start * sr))
        b = min(len(samples), int(end * sr))
        if b <= a:
            return 0.0
        segment = samples[a:b]
        return float(np.sqrt(np.mean(segment * segment)))

    energies = [(rms(t - 0.14, t - 0.05), rms(t - 0.04, t + 0.08)) for t in candidates]
    reference = max((post for _, post in energies), default=0.0)
    if reference <= 0:
        return base
    for t, (before, after) in zip(candidates[:-1], energies[:-1]):
        if after >= 0.18 * reference and after >= 2.5 * before and after - before >= 0.10 * reference:
            return float(t)
    return base


class BarTempoMap:
    """Experimental 4/4 clock with constant tempo inside each bar.

    Store integer microseconds per quarter so the MIDI tempo representation
    and the forward/inverse audio-time mapping share a single clock.
    Used only by the opt-in experimental dynamic score grid.
    """
    def __init__(self, origin, quarter_microseconds):
        self.origin = float(origin)
        self.quarter_microseconds = tuple(quarter_microseconds)
        if not math.isfinite(self.origin) or self.origin < 0 or not self.quarter_microseconds:
            raise ValueError("Invalid bar clock")
        if any(not isinstance(q, int) or not 1 <= q <= 0xffffff
               for q in self.quarter_microseconds):
            raise ValueError("Invalid MIDI tempo")
        starts = [self.origin]
        for q in self.quarter_microseconds:
            starts.append(starts[-1] + 4 * q / 1_000_000)
        self.starts = tuple(starts)

    @property
    def bpms(self):
        return tuple(60_000_000 / q for q in self.quarter_microseconds)

    @classmethod
    def from_tracked_beats(cls, origin, bpm, beat_times):
        """Return a candidate only for reliably contiguous beat tracks.

        Preserve the existing first-bar phase. Use four observed quarter
        intervals per bar; reject missing beats, octave errors and sparse
        tracks instead of inventing tempo changes. No annotated references.
        """
        if not math.isfinite(origin) or origin < 0 or not math.isfinite(bpm) or bpm <= 0:
            return None
        beats = [float(x) for x in beat_times]
        if len(beats) < 13 or any(not math.isfinite(x) for x in beats):
            return None
        nominal = 60 / bpm
        anchor = min(range(len(beats)), key=lambda i: abs(beats[i] - origin))
        if abs(beats[anchor] - origin) > .2 * nominal:
            return None
        observed = beats[anchor:]
        bars = (len(observed) - 1) // 4
        if bars < 3:
            return None
        intervals = [v - u for u, v in zip(observed, observed[1:])]
        if any(not .8 * nominal <= delta <= 1.2 * nominal for delta in intervals):
            return None
        periods = [round((observed[4*i+4] - observed[4*i]) * 250_000)
                   for i in range(bars)]
        if any(not 1 <= q <= 0xffffff for q in periods):
            return None
        return cls(origin, periods)

    @classmethod
    def from_partial_beats(cls, origin, bpm, beat_times, duration):
        """Estimate supported local bar tempos without renumbering missing beats.

        Keep the score origin fixed. Unsupported bars use nominal tempo.
        No reference annotations or additional audio inference are used.
        """
        report = {"method": "partial", "supported_bars": 0, "nominal_bars": 0}
        if (not all(math.isfinite(v) for v in (origin, bpm, duration))
                or origin < 0 or bpm <= 0 or duration <= origin):
            return None, {**report, "reason": "invalid_timing"}
        nominal = 60 / bpm
        nominal_us = round(nominal * 1_000_000)
        beats = sorted(set(float(t) for t in beat_times if math.isfinite(float(t))
                           and 0 <= t <= duration))
        if len(beats) < 10 or not 1 <= nominal_us <= 0xffffff:
            return None, {**report, "reason": "insufficient_beats"}
        anchor = min(beats, key=lambda t: abs(t-origin))
        phase = (anchor-origin) - round((anchor-origin)/nominal)*nominal
        if abs(phase) > .35 * nominal:
            return None, {**report, "reason": "ambiguous_phase"}

        periods = []
        start = origin
        consecutive = longest_run = 0
        while start < duration - 1e-6 and len(periods) < 10000:
            matches = []
            for q in range(5):
                target = start + phase + q*nominal
                i = bisect_left(beats, target)
                nearby = beats[max(0,i-1):min(len(beats),i+1)]
                if nearby:
                    nearest = min(nearby, key=lambda t: abs(t-target))
                    if abs(nearest-target) <= .28*nominal:
                        matches.append((q, nearest-phase-start))
            period_us = nominal_us
            supported = False
            # Require observations spanning most of the bar, not one isolated hit.
            if (len(matches) >= 3 and matches[0][0] <= 1
                    and matches[-1][0] >= 3
                    and matches[-1][0]-matches[0][0] >= 3):
                denom = sum(q*q for q, _ in matches)
                slope = sum(q*t for q,t in matches)/denom
                if (.94*nominal <= slope <= 1.06*nominal
                        and max(abs(t-q*slope) for q,t in matches) <= .10*nominal):
                    period_us = round(slope*1_000_000)
                    supported = 1 <= period_us <= 0xffffff
            if supported:
                report["supported_bars"] += 1
                consecutive += 1
                longest_run = max(longest_run, consecutive)
            else:
                period_us = nominal_us
                report["nominal_bars"] += 1
                consecutive = 0
            periods.append(period_us)
            start += 4*period_us/1_000_000
        if start < duration-1e-6:
            return None, {**report, "reason": "duration_limit"}
        if report["supported_bars"] < 3 or longest_run < 2:
            return None, {**report, "reason": "insufficient_local_support"}
        if len(set(periods)) < 2:
            return None, {**report, "reason": "constant_tempo"}
        return cls(origin, periods), {**report, "reason": "accepted"}

    def seconds_at(self, quarter):
        bar = max(0, min(len(self.quarter_microseconds)-1, math.floor(quarter / 4)))
        return self.starts[bar] + (quarter - 4*bar) * self.quarter_microseconds[bar] / 1_000_000

    def quarter_at(self, seconds):
        bar = max(0, min(len(self.quarter_microseconds)-1, bisect_right(self.starts, seconds)-1))
        return 4*bar + (seconds-self.starts[bar]) * 1_000_000 / self.quarter_microseconds[bar]


def prefer_dynamic_clock(drum_events, origin, bpm, fixed_grids, clock, dynamic_grids):
    """Compare two export grids using only raw detector times, not labels of truth.

    Require improved actual-grid and common straight-grid residuals. The
    second criterion prevents a denser notation from winning merely because
    it has more possible note positions. Reject extra lost/merged hits.
    """
    beat = 60.0 / bpm
    events = sorted({(piece, float(t)) for piece, times in drum_events.items()
                     for t in times if math.isfinite(float(t)) and float(t) >= origin-.05},
                    key=lambda item: (item[1], item[0]))
    if len(events) < 32 or events[-1][1]-events[0][1] < 8*beat:
        return False, {"reason": "insufficient_detector_support", "hits": len(events)}
    midpoint = (events[0][1]+events[-1][1])/2

    def measure(grids, position, seconds):
        errors = [0.,0.]
        straight = [0.,0.]
        counts = [0,0]
        used = set()
        lost = 0
        for piece, t in events:
            half = int(t >= midpoint)
            counts[half] += 1
            q = position(t)
            straight[half] += abs(t-seconds(round(q*4)/4))
            step = round(q*12)
            if 0 <= step < len(grids)*48 and grids[step//48] == 4:
                step = round(q*4)*3
            if not 0 <= step < len(grids)*48 or (piece,step) in used:
                lost += 1
                errors[half] += .1
                continue
            used.add((piece,step))
            errors[half] += abs(t-seconds(step/12))
        n = sum(counts)
        return {"mean_ms": 1000*sum(errors)/n,
                "straight_ms": 1000*sum(straight)/n,
                "half_ms": [1000*v/max(1,c) for v,c in zip(errors,counts)],
                "half_hits": counts, "lost_or_merged": lost}

    fixed = measure(fixed_grids, lambda t:(t-origin)/beat, lambda q:origin+q*beat)
    dynamic = measure(dynamic_grids, clock.quarter_at, clock.seconds_at)
    accepted = (min(fixed["half_hits"]) >= 16
                and fixed["mean_ms"]-dynamic["mean_ms"] >= 1.5
                and fixed["straight_ms"]-dynamic["straight_ms"] >= 2.
                and dynamic["lost_or_merged"] <= fixed["lost_or_merged"]
                and all(b <= a+1. for a,b in zip(fixed["half_ms"],dynamic["half_ms"])))
    return accepted, {"reason": "better_detector_alignment" if accepted else "conservative_fixed_fallback",
                      "fixed": fixed, "dynamic": dynamic, "hits": len(events)}
