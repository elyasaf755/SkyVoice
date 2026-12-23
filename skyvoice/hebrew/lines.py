"""Pictures of text: cutting a drawing into lines, and a line into words.

Hebrew runs from right to left, so positions within a line are measured from its right edge.
"""
import numpy as np

INKED = 145  # pixels darker than this belong to a letter


def text_lines(crop, key):
    """Cut a drawing into lines of text, as dark letters on white. `key` is the colour around it."""
    from scipy import ndimage

    pixels = crop.astype(np.int16)
    drawn = np.abs(pixels - np.array(key, np.int16)).max(axis=2) > 48
    if not drawn.any():
        return []
    # The commonest colour is the bubble. Without a bubble the letters stand on the key colour itself.
    # Empty space around a small bubble must not count.
    area = drawn[np.ix_(drawn.any(axis=1), drawn.any(axis=0))]
    coarse = (crop[drawn] >> 4).astype(np.int32) @ (256, 16, 1)
    if area.mean() > 0.6:
        common = np.bincount(coarse).argmax()
        fill = np.median(crop[drawn][coarse == common], axis=0)
        inside = ndimage.binary_erosion(ndimage.binary_fill_holes(drawn), iterations=3)
    else:
        fill, inside = np.array(key), np.ones(drawn.shape, bool)
    ink = np.abs(pixels - fill.astype(np.int16)).max(axis=2) * inside
    if ink.max() < 60:
        return []
    ink = (ink * (255 / ink.max())).astype(np.uint8)
    marked = ink > 110
    rows = np.flatnonzero(marked.any(axis=1))
    lines = []
    for run in np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1):
        top, bottom = run[0], run[-1] + 1
        # Dots and accents can stand apart from their line.
        if lines and (bottom - top < 6 or lines[-1][1] - lines[-1][0] < 6) and top - lines[-1][1] < 6:
            lines[-1][1] = bottom
        else:
            lines.append([top, bottom])
    cuts = []
    for top, bottom in lines:
        columns = np.flatnonzero(marked[top:bottom].any(axis=0))
        cuts.append(255 - ink[max(0, top - 3):bottom + 3, max(0, columns[0] - 4):columns[-1] + 5])
    return cuts


def inked_columns(line):
    return np.flatnonzero((line < INKED).any(axis=0))


def word_starts(line, count):
    """How far from the right edge of a line picture each of its `count` words begins, or None if unclear."""
    inked = inked_columns(line)[::-1]
    gaps = -np.diff(inked)
    order = np.argsort(-gaps, kind="stable")
    if count > len(gaps) or count > 1 and gaps[order[count - 2]] < 1.3 * gaps[order[count - 1]]:
        return None  # the spaces do not stand out from the gaps between letters
    return [0, *(int(line.shape[1] - (inked[g] + inked[g + 1]) // 2) for g in sorted(order[:count - 1]))]


def begins_with(line, old, width):
    """Whether the rightmost `width` columns of both pictures show the same words."""
    if line.shape[0] < old.shape[0] or line.shape[1] < width:
        return False
    new, old = line[:, line.shape[1] - width:].astype(np.int16), old[:, old.shape[1] - width:].astype(np.int16)
    for top in range(len(new) - len(old) + 1):  # a line gets taller with its first tall letter
        if np.abs(new[top:top + len(old)] - old).max() < 40:
            return min(new[:top].min(initial=255), new[top + len(old):].min(initial=255)) > 200
    return False


def model_width(line):
    return max(8, min(3200, round(48 * line.shape[1] / line.shape[0])))


def model_input(line):
    """Scale a line to the height the recognition models expect."""
    import cv2

    width = model_width(line)
    image = np.full((48, max(32, -(-width // 16) * 16)), 255, np.uint8)
    image[:, :width] = cv2.resize(line, (width, 48), interpolation=cv2.INTER_LINEAR)
    return np.ascontiguousarray(np.broadcast_to(image.astype(np.float32) / 127.5 - 1, (1, 3, *image.shape)))
