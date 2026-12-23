"""The default speakers, also after another device becomes the default."""
import ctypes
import logging

import numpy as np
import sounddevice as sd

from ..files import RATE

log = logging.getLogger(__name__)

_WAVE_MAPPER = 0xFFFFFFFF
_PREFERRED_DEVICE, _DEVICE_ID, _DEVICE_ID_SIZE = 0x2015, 0x811, 0x812  # from mmddk.h
_message = ctypes.WinDLL("winmm").waveOutMessage
_message.argtypes = ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p


def default_device():
    """Return the id of the device that Windows plays on now. PortAudio learns of a new one only when restarted."""
    number, flags, size = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_size_t()
    if _message(_WAVE_MAPPER, _PREFERRED_DEVICE, ctypes.addressof(number), ctypes.addressof(flags)):
        return ""
    _message(number.value, _DEVICE_ID_SIZE, ctypes.addressof(size), None)
    name = ctypes.create_unicode_buffer(size.value // 2 + 1)
    _message(number.value, _DEVICE_ID, ctypes.addressof(name), size.value)
    return name.value


class Speakers:
    def __init__(self):
        self._stream, self._device = None, ""

    @property
    def is_open(self):
        return self._stream is not None

    def open(self):
        self._device = default_device()
        sd._terminate()  # refresh the device list, so that a newly chosen default is used
        sd._initialize()
        for options in (*self._wasapi_options(), {"latency": "low"}):
            try:
                self._stream = sd.OutputStream(samplerate=RATE, channels=1, dtype="float32", **options)
                break
            except sd.PortAudioError as error:
                log.warning("sound device option refused: %s", error)
        if self._stream is None:
            raise RuntimeError("no usable sound device")
        self._stream.start()

    @staticmethod
    def _wasapi_options():
        for api in sd.query_hostapis():
            if "WASAPI" in api["name"] and api["default_output_device"] >= 0:
                yield {"device": api["default_output_device"], "latency": "low",
                       "extra_settings": sd.WasapiSettings(auto_convert=True)}
                return

    def close(self):
        stream, self._stream = self._stream, None
        if stream:
            try:
                stream.close()
            except sd.PortAudioError:
                pass  # the device is already gone

    def follow_default(self):
        """Move to the default device, if that is another one now."""
        if self.is_open and default_device() != self._device:
            log.info("the default sound device has changed")
            self.close()
            self.open()

    def ensure_open(self):
        """Open the default device, unless it is open and still works."""
        self.follow_default()
        if self.is_open:
            try:
                self.silence(0.01)
                return
            except sd.PortAudioError:
                self.close()
        self.open()

    def write(self, samples):
        self._stream.write(samples.reshape(-1, 1))

    def silence(self, seconds):
        self.write(np.zeros(round(RATE * seconds), np.float32))
