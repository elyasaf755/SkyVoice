"""Loudness and melody of recorded speech, and joining two takes of a sentence."""
import numpy as np

from ..files import RATE

LOUDNESS = 0.084  # of every voice: as loud as the English ones, which are at -22 LUFS


def loudness(audio, rate):
    """Level of the speech itself, leaving out the pauses."""
    step = rate // 50
    level = np.sqrt((audio[:len(audio) // step * step].reshape(-1, step) ** 2).mean(axis=1))
    level = level[level > 0.01]
    return float(np.sqrt((level ** 2).mean())) if len(level) else 0.0


def _look(sound, hop):
    """What a sound is like at every hop: its timbre, and how loud it is."""
    spots, scale = np.fft.rfftfreq(512, 1 / RATE), lambda hertz: 2595 * np.log10(1 + hertz / 700)
    edges = np.linspace(scale(80), scale(8000), 34)
    left, middle, right = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    rising, falling = (scale(spots) - left) / (middle - left), (right - scale(spots)) / (right - middle)
    bands = np.clip(np.minimum(rising, falling), 0, 1)
    waves = np.cos(np.pi * np.arange(1, 14)[:, None] * (np.arange(32) + 0.5) / 32)
    pieces = np.lib.stride_tricks.sliding_window_view(np.pad(sound, 256), 512)[:-1:hop] * np.hanning(512)
    level = np.maximum(10 * np.log10(np.abs(np.fft.rfft(pieces)) ** 2 @ bands.T + 1e-9), -55)
    return level @ waves.T, level.max(axis=1) / 12


def _pitch(sound, spots):
    """The pitch at these samples, in semitones, and whether there is any."""
    size, low, high = 1024, RATE // 650, RATE // 90
    pieces = np.lib.stride_tricks.sliding_window_view(np.pad(sound, size // 2), size)[list(spots)]
    pieces = (pieces - pieces.mean(axis=1, keepdims=True)) * np.hanning(size)
    echo = np.fft.irfft(np.abs(np.fft.rfft(pieces, 2 * size)) ** 2)[:, :high]
    window = np.fft.irfft(np.abs(np.fft.rfft(np.hanning(size), 2 * size)) ** 2)[:high]
    echo = echo / (echo[:, :1] + 1e-6) / (window / window[0])
    lag = low + echo[:, low:].argmax(axis=1)
    return 12 * np.log2(RATE / lag / 200), echo[np.arange(len(echo)), lag] > 0.6


def _melody(sound):
    """(samples, pitch in semitones) of the voiced moments, 10 ms apart."""
    hop = RATE // 100
    spots = np.arange(0, len(sound) - 1, hop)
    pitch, voiced = _pitch(sound, spots)
    level = np.array([np.sqrt((sound[max(0, i - 300):i + 300] ** 2).mean()) for i in spots])
    voiced &= level > 0.12 * level.max(initial=0)
    spots, pitch = spots[voiced], pitch[voiced]
    for i in range(1, len(pitch)):  # a sudden octave is a misreading
        jump = pitch[i] - np.median(pitch[max(0, i - 3):i])
        if abs(jump) > 9 and spots[i] - spots[i - 1] < 6 * hop:
            pitch[i] -= 12 * np.sign(jump)
    if len(pitch):  # and so is a start in another octave than most of it
        off = pitch - np.median(pitch)
        pitch = pitch - np.where(off > 14, 12, np.where(off < -14, -12, 0))
    return spots, pitch


def rise(sound):
    """How far the pitch goes up at the end, in semitones: a question should, a little."""
    _, pitch = _melody(sound)
    return float(np.median(pitch[-10:]) - np.median(pitch[-45:-12])) if len(pitch) >= 20 else 0.0


def lift_end(sound, wanted=1.5, earliest=0):
    """Bend the pitch of the last third of a second upwards, so that it rises by about `wanted` semitones.

    Nothing before the sample `earliest` is changed. The default was chosen by ear.

    The sound is laid out anew period by period, closer together, which keeps the voice itself as
    it is (PSOLA).
    """
    more = min(wanted - rise(sound), 10)
    spots, pitch = _melody(sound)
    if more <= 0 or len(pitch) < 20:
        return sound
    end, start = spots[-1], max(spots[0], earliest + 1, spots[-1] - round(0.35 * RATE))
    if end - start < 0.08 * RATE:
        return sound
    smooth = np.array([np.median(pitch[max(0, i - 2):i + 3]) for i in range(len(pitch))])
    period = lambda at: RATE / (200 * 2 ** (np.interp(at, spots, smooth) / 12))
    bend = lambda at: 2 ** (more / 12 * np.clip((at - start) / (0.75 * (end - start)), 0, 1) ** 1.3)
    marks, at = [], start  # one at the peak of every period
    while at < min(end + RATE // 50, len(sound) - 1):
        reach = max(1, round(0.2 * period(at)))
        low = max(0, round(at) - reach)
        at = low + int(np.argmax(sound[low:round(at) + reach + 1]))
        if marks and at <= marks[-1]:
            at = marks[-1] + round(period(at))
        marks.append(at)
        at += period(at)
    marks = np.array([m for m in marks if earliest <= m < len(sound)])
    if len(marks) < 4:
        return sound
    laid, weight = np.zeros(len(sound) + RATE // 10), np.zeros(len(sound) + RATE // 10)
    at = float(marks[0])
    while at <= marks[-1]:
        mark = marks[np.argmin(np.abs(marks - at))]
        size = min(round(period(mark)), mark, len(sound) - mark - 1, round(at))
        if size > 8:
            window = np.hanning(2 * size + 1)
            laid[round(at) - size:round(at) + size + 1] += sound[mark - size:mark + size + 1] * window
            weight[round(at) - size:round(at) + size + 1] += window
        at += period(at) / bend(at)
    bent = laid[:len(sound)] / np.maximum(weight[:len(sound)], 0.5)
    # Between the first and last period the new sound, around them the old one.
    borders = [marks[0], marks[0] + 200, marks[-1] - 100, marks[-1] + 100]
    share = np.interp(np.arange(len(sound)), borders, [0, 1, 1, 0])
    return (sound * (1 - share) + bent * share).astype(np.float32)


def join(old, new, earliest, latest):
    """Find where `old`, the beginning of a sentence, can go over into `new`, another take of it.

    Returns a sample of `old` between earliest and latest, and the sample of `new` where the same is being said.
    """
    hop, slack = RATE // 200, 0.25
    whole, new = new, new[:round(1.4 * latest) + RATE // 2]  # it cannot be much further than that
    (a, loud_a), (b, loud_b) = _look(old[:latest + 4 * hop], hop), _look(new, hop)
    both = np.concatenate([a, b])
    a, b = ((x - both.mean(axis=0)) / (both.std(axis=0) + 1e-3) for x in (a, b))
    a, b = (x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-9) for x in (a, b))
    cost = 1 - a @ b.T + np.abs(loud_a[:, None] - loud_b[None]) / 2
    rows, columns = cost.shape
    # Walk through both takes side by side; one may be up to twice as fast as the other, or wait.
    total = np.full((rows, columns), np.inf)
    total[0, :20] = cost[0, :20]
    for i in range(1, rows):
        before = np.pad(total[i - 1], (2, 0), constant_values=np.inf)
        total[i] = cost[i] + np.minimum(np.minimum(before[2:] + slack, before[1:-1]), before[:-2] + slack)
    around = np.pad(cost, 6, mode="edge")
    near = sum(around[d:rows + d, d:columns + d] for d in range(13)) / 13
    first = min(max(0, earliest // hop), rows - 1)
    last = max(first + 1, min(rows, latest // hop))
    worth = (8 * total[first:last] / np.arange(first + 1, last + 1)[:, None] + near[first:last]
             + 0.15 * np.maximum(loud_a[first:last, None], -3))  # quiet moments hide a join best
    # The pitch should not jump. Only the spots that are good otherwise are worth looking at.
    spots = np.flatnonzero(worth.min(axis=0) < worth.min() + 0.6)
    tone_a, voiced_a = _pitch(old, range(first * hop, last * hop, hop))
    tone_b, voiced_b = _pitch(new, spots * hop)
    apart = np.minimum(np.abs(tone_a[:, None] - tone_b[None]), 6)
    worth = worth[:, spots] + 0.1 * apart * (voiced_a[:, None] & voiced_b[None])
    i, j = np.unravel_index(np.argmin(worth), worth.shape)
    new, here, there, size = whole, (i + first) * hop, spots[j] * hop, RATE // 50
    if here + size < len(old) and 200 < there < len(new) - size - 200:  # let the waves line up
        wave = old[here:here + size]
        there += max(range(-160, 161, 2), key=lambda d: wave @ new[there + d:there + d + size]
                     / (1e-3 + np.linalg.norm(new[there + d:there + d + size])))
    return here, there
