"""Cutting out the drawings and recognising the text in them."""
import asyncio

import numpy as np
from scipy import ndimage

from ..system import MissingPart
from ..text import join_lines
from .mirror import KEY


def drawings(frame):
    """Crop each separate thing Skydive has drawn, top to bottom."""
    # Find the drawn area cheaply first, then look closely.
    sparse = frame[::4, ::4]
    drawn = (sparse[..., 1] > 12) | (sparse[..., 0] < 240)
    rows, columns = np.flatnonzero(drawn.any(axis=1)), np.flatnonzero(drawn.any(axis=0))
    if not len(rows):
        return []
    top, left = max(0, rows[0] * 4 - 24), max(0, columns[0] * 4 - 24)
    frame = frame[top:rows[-1] * 4 + 32, left:columns[-1] * 4 + 32]
    ink = np.abs(frame.astype(np.int16) - np.array(KEY, np.int16)).max(axis=2) > 48
    h, w = (n // 8 * 8 for n in ink.shape)
    cells = ink[:h, :w].reshape(h // 8, 8, w // 8, 8).any(axis=(1, 3))
    labels, _ = ndimage.label(ndimage.binary_dilation(cells, np.ones((3, 3))), np.ones((3, 3)))
    crops = []
    for ys, xs in ndimage.find_objects(labels):
        crop = frame[ys.start * 8:ys.stop * 8, xs.start * 8:xs.stop * 8]
        if crop.shape[0] >= 20 and crop.shape[1] >= 20:
            crops.append(crop)
    return crops


class TextReader:
    """Windows' built-in, offline text recognition. It knows no Hebrew: `hebrew` is asked first, if set."""

    def __init__(self, language="en-US"):
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine

        self.hebrew = None  # a HebrewReader, when Hebrew is on
        self.unsure = False  # set when a drawing should be read once more, to correct it
        self._engine = (OcrEngine.try_create_from_language(Language(language))
                        or OcrEngine.try_create_from_user_profile_languages())
        if self._engine is None:
            raise MissingPart("Windows cannot read text on the screen yet. In Windows' Settings, open Time & language, then "
                              "Language & region, and add English (United States). Then try again.")
        self._limit = OcrEngine.max_image_dimension
        self._loop = asyncio.new_event_loop()

    def read(self, crop):
        if self.hebrew and (text := self.hebrew.read(crop, KEY, self.windows)) is not None:
            self.unsure |= self.hebrew.unsure
            return text
        return self.windows(crop)

    def windows(self, crop):
        from PIL import Image
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.storage.streams import DataWriter

        image = Image.fromarray(crop).convert("RGBA")
        scale = min(2, self._limit / max(image.size))
        image = image.resize((int(image.width * scale), int(image.height * scale)), Image.LANCZOS)
        writer = DataWriter()
        writer.write_bytes(image.tobytes("raw", "BGRA"))
        bitmap = SoftwareBitmap.create_copy_from_buffer(
            writer.detach_buffer(), BitmapPixelFormat.BGRA8, image.width, image.height)

        async def recognise():
            return await self._engine.recognize_async(bitmap)

        return join_lines(line.text for line in self._loop.run_until_complete(recognise()).lines)
