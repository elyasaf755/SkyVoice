"""Record the words that Hebrew replies often begin with, so that their voice can start at once.

Run: python tools/hebrew_openers.py elise   (about 15 minutes a voice; needs librosa)

Several takes of each word are continued into whole sentences, and compared with ordinary renderings
of those. The best take is kept, and none if the word is better spoken without a ready-made beginning.
Words that the voice has already are skipped, so run it again to retry the others.
"""
import logging
import sys
import time
from pathlib import Path

import librosa
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from skyvoice.files import RATE, VOICES
from skyvoice.hebrew.opening import FRAME
from skyvoice.hebrew.voice import HebrewVoice
from skyvoice.system import run_at_full_speed

ALONE = """כן, לא, היי, היי! הי, הי! שלום, שלום! אהלן, אהלן! בטח, בטח! ברור, בשמחה, בשמחה! בסדר, אוקיי, טוב, מצוין,
מצוין! מעולה, מעולה! נהדר, נהדר! סבבה, תודה, תודה! סליחה, מצטער, מצטערת, רגע, הנה, סיימתי, סיימתי! הבנתי, נראה,"""
WITHIN = """אני אתה אפשר אנחנו הוא היא זה זאת יש אין לא כן הנה עכשיו כרגע כבר אם כדי לפי מה איך איפה איזה למה האם
פתחתי סיימתי מצאתי בדקתי שמרתי עדכנתי שיניתי הוספתי שלחתי הורדתי עשיתי ניסיתי הצלחתי הבנתי לחץ פתח בחר נסה
בוא הקובץ המחשב הדף האתר החלון המסך ההגדרות התוצאות הבעיה התשובה הפגישה ההודעה הכפתור לתמנון תוכל נראה גם אז אבל עוד"""
CARRIERS = "רוצה לבדוק את זה עכשיו.", "גם את הדבר הזה."
ENDINGS = "כאן שלוש אפשרויות טובות.", "את הקובץ הזה בתיקייה."
TAKES = 5


def features(audio):
    audio = librosa.effects.trim(librosa.resample(audio, orig_sr=RATE, target_sr=44100), top_db=35)[0]
    mel = librosa.power_to_db(librosa.feature.melspectrogram(
        y=audio, sr=44100, n_mels=40, hop_length=882, fmax=8000), top_db=60)
    found = librosa.feature.mfcc(S=mel, n_mfcc=16)[1:]
    found = np.vstack([found, librosa.feature.delta(found, width=5) * 2])
    return (found - found.mean(1, keepdims=True)) / (found.std(1, keepdims=True) + 1e-6)


def distance(audio, renderings):
    found = features(audio)
    steps = dict(step_sizes_sigma=np.array([[1, 1], [1, 2], [2, 1]]), weights_mul=np.array([1.0, 1.5, 1.5]))
    costs = []
    for other in renderings:
        cost, path = librosa.sequence.dtw(other, found, metric="cosine", **steps)
        costs.append(cost[-1, -1] / len(path))
    return min(costs)


def continued(opening, start, sentence):
    """The sentence as it sounds when it grows from `start`, two words at a time."""
    opening.resume(start)
    opening.heard, opening.sent = opening.end - 2, round((opening.end - 3) * FRAME * RATE)
    opening.make(" ".join(sentence.split()[:3]))
    opening.heard = max(opening.heard, min(opening.heard + 5, opening.end - 2))
    opening.sent = max(opening.sent, round((opening.heard - 1) * FRAME * RATE))
    opening.make(sentence)
    return opening.sound[opening.skipped:]


def best_take(voice, name, word):
    """The best beginning with this word, or None if it is no improvement."""
    sentences = [f"{word} {ending}" for ending in ENDINGS]
    renderings = {s: [features(voice.render(s, name)) for _ in range(3)] for s in sentences}

    def score(start, sentence):
        return distance(continued(voice.new_opening(name), start, sentence), renderings[sentence])

    without = []
    for sentence in sentences:
        start = voice.new_opening(name)
        start.make(" ".join(sentence.split()[:2]))
        without.append(score(start, sentence))
    takes = []
    for number in range(TAKES):
        take = voice.new_opening(name)
        take.make(f"{word} {CARRIERS[number % len(CARRIERS)]}")
        take.keep_only(word)
        takes.append((np.mean([score(take, s) for s in sentences for _ in range(2)]), number, take))
    best, _, take = min(takes)
    good = best <= max(0.25, np.mean(without) + 0.015)
    print(f"{word}: {best:.2f} (usual {np.mean(without):.2f}) {'' if good else 'dropped'}", flush=True)
    return take if good else None


def save(name, openers):
    saved = {"texts": np.array(list(openers))}
    for i, opening in enumerate(openers.values()):
        saved[f"sound{i}"], saved[f"numbers{i}"] = opening.to_arrays()
    np.savez_compressed(VOICES / f"{name}.hebrew.npz", **saved)


def record(name):
    voice, began = HebrewVoice(), time.time()
    openers = dict(voice.openers(name))
    for word in ALONE.split():
        if word not in openers:
            openers[word] = voice.new_opening(name)
            openers[word].make(word)
    for word in WITHIN.split():
        if word not in openers and (take := best_take(voice, name, word)):
            openers[word] = take
    save(name, openers)
    print(f"{name}: {len(openers)} openers in {time.time() - began:.0f} s")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.stdout.reconfigure(encoding="utf-8")
    run_at_full_speed()
    for voice_name in sys.argv[1:]:
        record(voice_name)
