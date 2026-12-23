"""Make voices/pocket, the English voice model in the form that SkyVoice uses.

Run: .venv\\Scripts\\python tools\\convert.py

This downloads Pocket TTS from Hugging Face the first time, and converts it from PyTorch to ONNX Runtime, which
is smaller and faster. Only this tool needs the packages in requirements-convert.txt. SkyVoice does not.
"""
import shutil
import sys
import tempfile
import warnings
from pathlib import Path
from unittest import mock

import numpy as np
import onnx
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from pocket_tts import TTSModel
from pocket_tts.modules.conv import StreamingConv1d, StreamingConvTranspose1d
from pocket_tts.modules.rope import apply_rope
from pocket_tts.modules.seanet import SEANetResnetBlock
from pocket_tts.modules.stateful_module import increment_steps, init_states
from pocket_tts.utils.utils import download_if_necessary, get_predefined_voice
from torch.nn import functional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from skyvoice.speech.pocket import FOLDER, STEPS, TEMPERATURE, THE_END, Pocket

LANGUAGE = "english"
SPEAKERS = "michael", "george"  # voices that come with Pocket TTS
LARGE = "in_proj", "out_proj", "linear1", "linear2"  # the layers that are kept as 8-bit numbers
FRAMES = 30  # to compare
CLOSE = 1e-3  # how much they may differ, where 1 is the usual size of the numbers
NOTICE = """Pocket TTS by Kyutai, https://huggingface.co/kyutai/pocket-tts
Licensed under CC BY 4.0, https://creativecommons.org/licenses/by/4.0/

Changed for SkyVoice: converted to ONNX, with 8-bit numbers in the largest layers of language.onnx.
michael.safetensors and george.safetensors are unchanged. Their voices are from the VCTK corpus, CC BY 4.0.

Kyutai does not allow using the model for anything illegal, harmful or deceptive, such as imitating a person's
voice without consent. The full text is on the page above. The model comes without any warranty.
"""


def attention(part, x, past_keys, past_values, position, context=None):
    """What `part` does, but with its memory passed in and out. Returns also all keys and values."""
    queries, keys, values = part.in_proj(x).reshape(1, -1, 3, part.num_heads, part.dim_per_head).unbind(2)
    queries, keys = apply_rope(queries, keys, position, part.rope.max_period)
    past = past_keys.shape[1]
    keys, values = torch.cat([past_keys, keys], 1), torch.cat([past_values, values], 1)
    age = torch.arange(x.shape[1])[:, None] + past - torch.arange(keys.shape[1])[None]
    visible = age >= 0 if context is None else (age >= 0) & (age < context)
    heard = functional.scaled_dot_product_attention(
        queries.transpose(1, 2), keys.transpose(1, 2), values.transpose(1, 2), visible[None, None])
    return part.out_proj(heard.transpose(1, 2).reshape(1, -1, part.embed_dim)), keys, values


def transformer_layer(layer, x, *memory):
    heard, keys, values = attention(layer.self_attn, layer.norm1(x), *memory)
    x = x + layer.layer_scale_1(heard)
    x = x + layer.layer_scale_2(layer.linear2(functional.gelu(layer.linear1(layer.norm2(x)), approximate="tanh")))
    return x, keys, values


def empty_memory(layers, length=0):
    part = layers[0].self_attn
    return [torch.randn(1, length, part.num_heads, part.dim_per_head) for _ in range(2 * len(layers))]


class Language(torch.nn.Module):
    """From words and the frames so far to the next frame. A frame of NaN stands for the beginning."""

    def __init__(self, model):
        super().__init__()
        self.model = model.flow_lm
        self.layers = self.model.transformer.layers

    def forward(self, tokens, frames, noise, *memory):
        model, position, new = self.model, memory[0].shape[1], []
        frames = model.input_linear(torch.where(torch.isnan(frames), model.bos_emb, frames))
        x = torch.cat([model.conditioner(tokens), frames], 1)
        for index, layer in enumerate(self.layers):
            x, keys, values = transformer_layer(layer, x, *memory[2 * index:2 * index + 2], position)
            new += [keys[:, position:], values[:, position:]]
        last = model.out_norm(x)[:, -1]
        start, end = torch.zeros_like(noise[:, :1]), torch.ones_like(noise[:, :1])
        return (noise + model.flow_net(last, start, end, noise))[:, None], model.out_eos(last), *new


class Sound(torch.nn.Module):
    """From a frame to its 80 ms of sound."""

    def __init__(self, model):
        super().__init__()
        self.mimi, self.mean, self.deviation = model.mimi, model.flow_lm.emb_mean, model.flow_lm.emb_std
        self.layers = model.mimi.decoder_transformer.transformer.layers
        self.context = self.layers[0].self_attn.context

    def empty_edges(self):
        """The end of the sound so far, for each convolution that needs it."""
        found = [*self.mimi.upsample.modules(), *self.mimi.decoder.modules()]
        edges = [next(iter(part.init_state(1, 0).values())) for part in found
                 if isinstance(part, (StreamingConv1d, StreamingConvTranspose1d))]
        return [edge for edge in edges if edge.shape[-1]]

    def forward(self, frame, position, *memory):
        count = len(memory) - 2 * len(self.layers)
        self.edges, self.new_edges, past, new = list(memory[:count]), [], memory[count:], []
        x = self.mimi.quantizer((frame * self.deviation + self.mean).transpose(1, 2))
        x = self.convolve([self.mimi.upsample.convtr], x).transpose(1, 2)
        for index, layer in enumerate(self.layers):
            x, *seen = transformer_layer(layer, x, *past[2 * index:2 * index + 2], position, self.context)
            new += [part[:, 1 - self.context:] for part in seen]
        x = self.convolve(self.mimi.decoder.model, x.transpose(1, 2))
        return x.reshape(-1), *self.new_edges, *new

    def convolve(self, layers, x):
        for layer in layers:
            if isinstance(layer, SEANetResnetBlock):
                x = x + self.convolve(layer.block, x)
            elif isinstance(layer, StreamingConv1d):
                if width := layer._effective_kernel_size - layer._stride:
                    x = torch.cat([self.edges.pop(0), x], -1)
                    self.new_edges.append(x[..., -width:])
                x = layer.conv(x)
            elif isinstance(layer, StreamingConvTranspose1d):
                x = self.overlap(layer, x)
            else:
                x = layer(x)
        return x

    def overlap(self, layer, x):
        width, bias = layer._kernel_size - layer._stride, layer.convtr.bias
        x = layer.convtr(x)
        edge = x[..., -width:]
        self.new_edges.append(edge if bias is None else edge - bias[:, None])
        return torch.cat([x[..., :width] + self.edges.pop(0), x[..., width:-width]], -1)


def export(module, inputs, names, memory, growing, outputs, path):
    """`growing` maps names of inputs and of remembered parts to the dimension that has no fixed length."""
    lengths = {name: {axis: f"{name}_length"} for name, axis in growing.items()}
    lengths |= {f"new_{name}": {axis: f"new_{name}_length"} for name, axis in growing.items() if name in memory}
    with warnings.catch_warnings(action="ignore"):  # that lengths are fixed, which is only so where it is meant
        torch.onnx.export(module.eval(), inputs, str(path), dynamo=False, opset_version=17, dynamic_axes=lengths,
                          input_names=[*names, *memory], output_names=[*outputs, *(f"new_{name}" for name in memory)])


def memory_names(layers):
    return [f"{kind}{index}" for index in range(len(layers)) for kind in ("keys", "values")]


def export_language(model, path):
    module = Language(model)
    names = memory_names(module.layers)
    inputs = torch.tensor([[5, 6, 7]]), torch.randn(1, 2, model.flow_lm.ldim), torch.randn(1, model.flow_lm.ldim)
    export(module, (*inputs, *empty_memory(module.layers, 5)), ["tokens", "frames", "noise"], names,
           dict.fromkeys(["tokens", "frames", *names], 1), ["frame", "end"], path)


def export_sound(model, path):
    module = Sound(model)
    edges, names = module.empty_edges(), memory_names(module.layers)
    inputs = torch.randn(1, 1, model.flow_lm.ldim), torch.tensor(32)
    export(module, (*inputs, *edges, *empty_memory(module.layers, 32)), ["frame", "position"],
           [*(f"edge{index}" for index in range(len(edges))), *names], dict.fromkeys(names, 1), ["sound"], path)


def shrink(source, target):
    """Make 8-bit numbers of the largest layers.

    `reduce_range` uses 7 of the bits, because processors without VNNI would otherwise get wrong sums.
    """
    layers = [node.name for node in onnx.load(source).graph.node
              if node.op_type == "MatMul" and any(name in node.name for name in LARGE)]
    quantize_dynamic(source, target, nodes_to_quantize=layers, weight_type=QuantType.QInt8, per_channel=True,
                     reduce_range=True, extra_options={"MatMulConstBOnly": True})


def check(model, folder):
    """Compare the original with the converted model, before that is made smaller, on the same frames."""
    noise = [np.random.default_rng(seed).standard_normal((1, 32), np.float32) for seed in range(FRAMES + 1)]
    unused = iter(noise)

    def same_noise(target, mean=0.0, std=1.0):
        return target.copy_(torch.from_numpy(next(unused) * np.float32(std)))

    voice, text = folder / f"{SPEAKERS[0]}.safetensors", "The window is open now."
    converted = Pocket(folder)
    converted.random = iter(noise[1:])  # the first is for reading the text, which makes no frame
    memory, decoder, tokens = converted.memory(converted.voice(voice), 200), converted.decoder(), converted.tokens(text, True)[0]
    state, sound_state = model.get_state_for_audio_prompt(voice), init_states(model.mimi, 1, FRAMES * STEPS)
    model._expand_kv_cache(state, model._flow_lm_current_end(state) + 200)
    frame, difference = converted.BEGINNING, 0
    with mock.patch.object(torch.nn.init, "normal_", same_noise), torch.no_grad():
        model._run_flow_lm_and_increment_step(state, text_tokens=torch.from_numpy(tokens))
        for _ in range(FRAMES):
            made, _ = memory.next(tokens, frame)
            expected, _ = model._run_flow_lm_and_increment_step(state, backbone_input_latents=torch.from_numpy(frame))
            sound = model.mimi.decode_from_latent(expected * model.flow_lm.emb_std + model.flow_lm.emb_mean, sound_state)
            increment_steps(model.mimi, sound_state, STEPS)
            frame, tokens = expected.numpy(), converted.NO_TOKENS
            difference = max(difference, np.abs(made - frame).max(), np.abs(decoder.sound(frame) - sound.numpy()).max())
    if difference > CLOSE:
        raise SystemExit(f"the converted model differs from the original by {difference:.4f}")


def main():
    model = TTSModel.load_model(LANGUAGE, quantize=False)
    if (model.temp, model.eos_threshold) != (TEMPERATURE, THE_END):
        raise SystemExit("skyvoice/speech/pocket.py was written for other settings of the model")
    for parameter in model.parameters():
        parameter.requires_grad_(False)
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        for name in SPEAKERS:
            shutil.copyfile(download_if_necessary(get_predefined_voice(LANGUAGE, name)), folder / f"{name}.safetensors")
        tokenizer = model.config.flow_lm.lookup_table.tokenizer_path
        shutil.copyfile(download_if_necessary(str(tokenizer)), folder / "tokenizer.json")
        (folder / "LICENCE.txt").write_text(NOTICE, encoding="utf-8")
        export_language(model, folder / "language.onnx")
        export_sound(model, folder / "sound.onnx")
        check(model, folder)
        (folder / "language.onnx").rename(folder / "large.onnx")
        shrink(folder / "large.onnx", folder / "language.onnx")
        (folder / "large.onnx").unlink()
        shutil.rmtree(FOLDER, ignore_errors=True)
        shutil.copytree(folder, FOLDER)
    print(f"{FOLDER}: {sum(file.stat().st_size for file in FOLDER.iterdir()) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
