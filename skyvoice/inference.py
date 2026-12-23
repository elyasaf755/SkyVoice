"""How the models that run on ONNX Runtime share the processor."""


def session_options(threads):
    """More threads, or threads that wait actively, get much slower when other programs are busy."""
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return options
