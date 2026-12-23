"""Files and settings of the Hebrew models."""
import logging

from .. import system
from ..files import MODELS, RemoteFile, fetch
from ..inference import session_options

log = logging.getLogger(__name__)

OCR, BLUE = MODELS / "hebrew-ocr", MODELS / "bluev3"
OCR_URL = "https://huggingface.co/Rivok/paddleocr-hebrew/resolve/2df59d5205b392e22a2862275d637e442a90dc7d/"
BLUE_URL = "https://huggingface.co/notmax123/BlueV3-onnx/resolve/e9fbcd90b01e0f265c176ce00533bb14fc329944/"
ALPHABET, SPOTTER, READER = "charset_v2f.txt", "mobile-word/rec.onnx", "server-svtrv2/ctc.int8.onnx"
ENCODER, DECODER = "server-svtrv2/nrtr-encoder.onnx", "server-svtrv2/nrtr-decstep.onnx"  # slower, more accurate
STANDARD = "voices/adam.json"  # male, for speakers without a sample
OCR_FILES = {  # size and checksum
    ALPHABET: (280, "1bdb9e6baaf155ba0661c1a0687bd84ad2bb140a912e0a7c8e5c10eb496b4766"),
    SPOTTER: (7_723_630, "f4018b7f6d1a87cd09ef7184286898186036c06dd9c90edb3971dda0f0aba4f9"),
    READER: (19_781_392, "c1121cc6470eefe091cfaa72cd72ee5d257f9adde57badb1bbf54297622830d7"),
    ENCODER: (72_498_508, "50c850ef36bb9e74a6ac8f3af64e03ee8ee9570d51af6c35294db3f9ed5f4aab"),
    DECODER: (27_047_160, "28f5a7a6b4cd642be1b9e83aed4481f77add1d44f88699a2722352bfc58db211"),
}
BLUE_FILES = {
    "onnx/tts.json": (8_654, "38c65e35451577954dd94eaf7fc619b8231cc37b3328ffb95556fa821983ef48"),
    "onnx/vocab.json": (3_382, "9cf96e595f62ea8a36d3be6724b06fb821614c2938d0724852d1a25feff5bad5"),
    "onnx/stats.npz": (1_920, "22a0352b4e4bb60dd4c4a45788006150a097fb5cfc84313093a95ed43ecbffe9"),
    "onnx/uncond.npz": (104_174, "54995402c6c88d93d54fbd8b48096dd675dff8c8d3e6112cede33f4d90047a71"),
    "onnx/duration_predictor_style.onnx": (1_524_267, "46197a2c10f06e151adc6dd109082889e6aaf903c46ce25d798eebaa7b07e313"),
    "onnx/text_encoder.onnx": (27_951_369, "9dd84651a48048dce980d9d54c11fd3c04170602fb4f9e66957c08eeee2e55ba"),
    "onnx/vector_estimator.int8.onnx": (66_080_072, "0f9ac63e1e501a1b4996d508b2c3b1aeb5d4ff4b4e91aa5e46fdbe9dc967f61e"),
    "onnx/vocoder.onnx": (101_428_551, "054a700e9ef17d43de203212dca335fa2cd000cd9ca7701df49fcc544b49ccbe"),
    "onnx/reference_encoder.onnx": (135_735_177, "11c0ddffa7187dd01aebf2099e2da8d32d2176bcddfd4b3b42c1f55f7cc32812"),
    STANDARD: (288_306, "6b296fe8cb515aca19c5e6accdfc755fe9450867cdd2c4a223414b8e7a734d03"),
}
PRONOUNCER = "frontend/renikud/model.onnx"
PRONOUNCER_FILE = 1_231_264_355, "618d2489b7afb51307a7c4ce4198e1bc2415e90393eff2772148705fda985a50"
PRONOUNCER_SMALL = BLUE / "frontend/renikud/model.int8.onnx"  # made from PRONOUNCER on first use


def files():
    """Everything that Hebrew needs."""
    blue = BLUE_FILES if PRONOUNCER_SMALL.exists() else {**BLUE_FILES, PRONOUNCER: PRONOUNCER_FILE}
    return [RemoteFile(url + name, folder / name, *facts)
            for url, folder, names in ((OCR_URL, OCR, OCR_FILES), (BLUE_URL, BLUE, blue))
            for name, facts in names.items()]


def fetch_all():
    fetch("Hebrew", files())


def pronouncer():
    """Return the path of the pronunciation model, after making the small version of it if possible."""
    if PRONOUNCER_SMALL.exists():
        return PRONOUNCER_SMALL
    large = BLUE / PRONOUNCER
    try:
        _shrink_pronouncer()
    except Exception as error:
        log.warning("keeping the large pronunciation model: %r", error)
        return large
    large.unlink()
    return PRONOUNCER_SMALL


def ocr_session(name, threads):
    """A model that reads the screen. The voice goes first: it must not pause, and has text to go on with."""
    import onnxruntime as ort

    before = system.threads()
    session = ort.InferenceSession(str(OCR / name), session_options(threads), providers=["CPUExecutionProvider"])
    system.give_way(system.threads() - before)
    inputs, options = [i.name for i in session.get_inputs()], ort.RunOptions()
    # Otherwise the memory for the widest line read so far is kept: up to 1 GB.
    options.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")

    def run(*values):
        with system.giving_way():
            return session.run(None, dict(zip(inputs, values)), options)[0]

    return run


def _shrink_pronouncer():
    """Quantize the pronunciation model to 8 bits: a quarter of the size and twice as fast."""
    import onnx
    from onnxruntime.quantization import QuantType, quantize_dynamic

    log.info("preparing the Hebrew pronunciation model")
    source = BLUE / PRONOUNCER
    model = onnx.load(source)
    notes = {note.key: note.value for note in model.metadata_props}
    del model.graph.value_info[:]  # sizes noted in there are wrong, and stop the conversion
    plain, part = source.with_suffix(".plain"), source.with_suffix(".part")
    try:
        onnx.save(model, plain)
        quantize_dynamic(plain, part, op_types_to_quantize=["MatMul", "Gemm"],
                         weight_type=QuantType.QInt8, per_channel=True, reduce_range=True,
                         extra_options={"MatMulConstBOnly": True, "DisableShapeInference": True})
        model = onnx.load(part)
        if not model.metadata_props:
            onnx.helper.set_model_props(model, notes)
            onnx.save(model, part)
        part.replace(PRONOUNCER_SMALL)
    finally:
        plain.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
