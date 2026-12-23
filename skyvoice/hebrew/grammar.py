"""Splitting Hebrew sentences for speech, and keeping "you" male or female throughout."""
import re

_BREAK = re.compile(r"[,;:]\s+(?=\S)|\s+(?=(?:אבל|כי|כדי|אז|ואז|לכן|ולכן|כאשר|למרות|בגלל|וגם)\s)")


def clauses(text):
    """Split a sentence at commas, or before words like "but" and "because" if it runs on without one.

    Adding text never changes the earlier clauses.
    """
    parts, start = [], 0
    for match in _BREAK.finditer(text):
        shortest = 45 if match.group().strip() else 57  # the melody starts anew with each
        if len(re.findall(r"\w", text[start:match.start()])) >= shortest:
            parts.append(text[start:match.end()].strip())
            start = match.end()
    return [part for part in (*parts, text[start:].strip()) if part]


def pause_after(text):
    """Seconds of silence that follow a clause."""
    if text[-1] in ",;:":
        return 0.12
    return 0.3 if text[-1] in ".!?\u2026" else 0.04


def startable(clause, quick=False):
    """The part of an unfinished clause that can be spoken already: two words, no growing number.

    One long word will do if the voice is quick enough to have the next ones ready in time.
    """
    words = clause.split()
    while words and re.search(r"\d", words[-1]):
        words.pop()
    text = " ".join(words)
    letters = len(re.findall(r"\w", text))
    two_words = len(words) > 1 and letters >= 4
    long_word = quick and letters >= 5
    finished = letters > 1 and re.search(r"[.!?\u2026]$", text)
    return text if two_words or long_word or finished else ""


def count_sounds(phonemes):
    return len(re.findall(r"[^\W\d_]", phonemes))


# "To you" and the like are spelled the same for a man and a woman, but sound different.
YOURS = {"לך": ("leχˈa", "lˈaχ"), "שלך": ("ʃelχˈa", "ʃelˈaχ"), "אותך": ("ʔotχˈa", "ʔotˈaχ"),
         "איתך": ("ʔitχˈa", "ʔitˈaχ"), "אתך": ("ʔitχˈa", "ʔitˈaχ"), "בשבילך": ("biʃvilχˈa", "biʃvilˈeχ"),
         "עבורך": ("ʔavuʁχˈa", "ʔavuʁˈeχ"), "ממך": ("mimχˈa", "mimˈeχ"), "בך": ("beχˈa", "bˈaχ"),
         "שלומך": ("ʃlomχˈa", "ʃlomˈeχ"), "דעתך": ("daʔatχˈa", "daʔatˈeχ")}
YOURS_WORD = re.compile(rf"(?<!\w)ו?({'|'.join(YOURS)})(?!\w)")
_TO_A_WOMAN = re.compile(r"(?<!\w)(?:[וש]?(?:כש)?(?:תרצי|תוכלי|תצטרכי|תגידי|תבחרי|תלחצי|תראי|תנסי|תכתבי|תשלחי|תפתחי"
                         r"|תבדקי|תשאלי|תספרי|תעשי)|את (?:יכולה|רוצה|צריכה|מוזמנת|מעדיפה|מחפשת))(?!\w)")
_TO_A_MAN = re.compile(r"(?<!\w)[וש]?(?:כש)?(?:אתה|תרצה|תוכל|תצטרך|תגיד|תבחר|תלחץ|תנסה|תכתוב|תשלח|תפתח"
                       r"|תבדוק|תשאל|תספר)(?!\w)")


def to_a_woman(text):
    """Whether the text speaks to a woman, or None if it doesn't show."""
    if _TO_A_WOMAN.search(text):
        return True
    return False if _TO_A_MAN.search(text) else None


def address(text, phonemes, woman):
    """Say every "you" of a sentence to the same person. The model can mix them: "itakh ... tirtse"."""
    for word in set(YOURS_WORD.findall(text)):
        right, wrong = YOURS[word][woman], YOURS[word][not woman]
        if word == "לך" and re.search(r"\w\s+לך(?!\w)(?!\s+(?:ל|אל ))", text):
            wrong = f"(?:{wrong}|lˈeχ)"  # not "go!" here
        phonemes = re.sub(rf"(?<!\w)(ve)?{wrong}(?!\w)", lambda found: (found[1] or "") + right, phonemes)
    return phonemes
