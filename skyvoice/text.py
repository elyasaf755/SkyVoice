"""Dividing replies into sentences and preparing them to be spoken."""
import re

HEBREW_LETTER = re.compile("[\u05d0-\u05ea]")
_SENTENCE_END = re.compile(r"[.!?\u2026][\"'\u201d\u2019)]*\s+(?=\S)")
_ABBREVIATION = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|St|vs|etc|e\.g|i\.e)|\b[A-Z]|^\s*\d+)\.\s*$", re.I)
_NUMBER_SIGN = re.compile(r"\bNo\.\s*$", re.I)  # "No. 5", but not "I said no."
_CLAUSE_END = re.compile(r"[,;:]\s+(?=\S)")
_LIST_ITEM = re.compile(r"\s*(\d{1,2})[.)](?:\s|$)")
LONG = 160  # sentences longer than this are divided at the next comma


def has_hebrew(text):
    return bool(HEBREW_LETTER.search(text))


def is_hebrew(sentence, reply):
    """Whether to speak a sentence in Hebrew. Numbers alone follow the rest of the reply."""
    return has_hebrew(sentence) or has_hebrew(reply) and not re.search(r"[A-Za-z]", sentence)


def sentences(text):
    """Split so that adding text never changes the earlier sentences."""
    parts, start = [], 0
    for match in _SENTENCE_END.finditer(text):
        part = text[start:match.end()]
        if _ABBREVIATION.search(part) or _NUMBER_SIGN.search(part) and text[match.end()].isdigit():
            continue
        parts.append(part.strip())
        start = match.end()
    parts.append(text[start:].strip())
    short = []
    for part in parts:
        while (cut := _CLAUSE_END.search(part, LONG)) is not None:
            short.append(part[:cut.end()].strip())
            part = part[cut.end():]
        short.append(part)
    return [p for p in short if p]


def join_lines(lines):
    """Join the lines of a bubble. The items of a numbered list seldom end with a full stop, but are sentences."""
    text, due = "", 1  # the number of the next item
    for line in lines:
        number = _LIST_ITEM.match(line)
        if number and int(number[1]) == due:
            due += 1
            if text and text[-1].isalnum():
                text += "."
        text = f"{text} {line}".strip()
    return text


def speakable(text, complete=True):
    hebrew = has_hebrew(text)
    text = re.sub(r"https?://\S+|www\.\S+", "קישור" if hebrew else "a link", text)
    text = re.sub(r"\b[A-Za-z]:\\\S+", "נתיב קובץ" if hebrew else "a file path", text)
    text = re.sub(r"[*_`#|<>\u2022]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not re.search(r"\w", text):
        return ""
    return text if not complete or text[-1] in ".!?\u2026:,;" else text + "."
