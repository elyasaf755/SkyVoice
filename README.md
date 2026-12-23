# SkyVoice for Windows

Speaks the pop-up replies of OpenAI Skydive in a natural voice. Everything runs on your PC: reply text
is never logged or sent anywhere.

SkyVoice is an unofficial project, not affiliated with or endorsed by OpenAI. It does not modify Skydive.

## Getting started

You need Windows 11, 64-bit. Run `SkyVoiceSetup.exe`, choose the languages and voices you want, and use
Skydive as usual. Nothing else has to be installed, and no administrator rights are needed. Windows may warn
that the publisher is unknown, because the installer is not signed.

SkyVoice reads the screen with Windows' own text recognition, which comes with the language English (United
States). If your Windows does not have it, SkyVoice says so and tells you where to add it.

SkyVoice lives next to the clock. Minimizing or closing its window leaves only that icon. Its menu can stop
speaking (also `Ctrl+Alt+.`), repeat the last reply, mute, change the voice, turn on Hebrew and quit. The
window has the volume, the light or dark theme and starting with Windows as well.

## Updates

SkyVoice asks GitHub for a newer version at the start and once a day, and shows when there is one. **Update**
downloads it, checks that the download is intact, installs it and opens SkyVoice again. Settings and voices are
kept, and if something goes wrong the old version stays. **Look for updates** turns the question off.

## Privacy

Reading and speaking happen on your PC, and SkyVoice has no accounts, statistics or advertising. It uses the
internet only to download Hebrew and the extra voices from Hugging Face, if you choose them, and, as described
above, to look for updates and download them from GitHub. Those sites see your IP address, as with any download,
but nothing about you or your replies.

## Removing it

Uninstall SkyVoice in Windows' Settings, under Apps. Everything is checked for removal: the program, the
downloaded voices, settings and log, Windows' own records of it (tray icon, sound mixer, launch history,
crash reports, launch cache) and the installer you downloaded.

Records are only removed if they contain the full path of one of SkyVoice's own programs, so those of another
program with the same name stay. The one exception is a small .NET log that such programs share.

A few system logs cannot be cleared for one program alone, such as the event log and Windows' program
inventory. They may keep SkyVoice's name until Windows itself overwrites them.

## Hebrew

Choose Hebrew in the installer, or turn on **Hebrew replies** later. The first time, this downloads about
1.7 GB and prepares it for a minute; after that it takes some seconds to load at each start. SkyVoice then
notices by itself which sentences are Hebrew. The designed voices (Quinn to Maya) speak Hebrew in their own
voice; the others share one standard male voice.

Hebrew, like English, starts after the first word or two, about 0.3 seconds after the first letter. Elise
has common first words ready-made (`voices/elise.hebrew.npz`) and starts a little sooner. To make them for
another voice, install `librosa` and run `.venv\Scripts\python tools\hebrew_openers.py quinn`.

With **Wait for whole phrases**, each phrase is made at once instead. That sounds smoother, but starts about
a second later. Slower computers do it by themselves, because they could not make the next words in time.

## How it works

1. `screen/` finds the transparent window on which Skydive draws, mirrors only that window through a
   Windows live thumbnail, and reads the text with Windows' offline text recognition.
2. `replies.py` follows the text as Skydive writes it and ignores anything already spoken.
3. `speech/` starts speaking at the second whole word. Whenever more text appears, the voice model gets
   the longer text plus the sound it already made, and carries on, so the tone fits the full sentence.
   The voices are Kyutai Pocket TTS, or Kokoro for three of them, which wait for whole sentences. They
   run on the processor, so a busy graphics card doesn't delay them.
4. `hebrew/` does the reading and speaking for Hebrew, which Windows and the other voice models don't know.
5. `engine.py` is the loop that connects these. `windows/App` is the window and tray icon, which runs the
   engine hidden and talks to it over its standard streams. `windows/Setup` is the installer and uninstaller.

## Limits

- Any text Skydive draws on screen is spoken, including labels that point at things.
- With speakers, Skydive's microphone may hear the voice. Use headphones if it reacts to itself.
- English and Hebrew only. Hebrew recognition can drop one of two equal letters in a row, and
  misreads some English names inside Hebrew sentences.
- A Skydive update that changes how replies are drawn can break this.

## Building from source

You need Python 3.12 or 3.13 and the .NET SDK.

    python -m venv .venv
    .venv\Scripts\python -m pip install --no-deps --require-hashes -r requirements.lock
    .venv\Scripts\python tools\build.py

This makes `dist\SkyVoiceSetup.exe`. The first time, it also downloads Pocket TTS and converts it into the
English voice model in `voices\pocket` (`tools\convert.py`). That needs PyTorch, which SkyVoice itself does
not. With `--programs` it makes only `build\bin\SkyVoice\SkyVoice.exe`, which runs the engine from the source
folder. To speak a single line without a window: `.venv\Scripts\python -m skyvoice --say "Hello"`.

`requirements.lock` holds the exact version and checksum of every package. After changing one of the
`requirements*.txt`, install the change and run `.venv\Scripts\python tools\lock.py` to renew it.

Before you commit, run `git config core.hooksPath .githooks` once. It refuses commits with private files,
secrets or personal paths.

## Releasing

Set the version in `windows/Directory.Build.props`, commit, and push a tag such as `v1.0.0`. GitHub then builds
the installer and adds it to a draft release (`.github/workflows/release.yml`), which is public once you publish it.

## Tests

    .venv\Scripts\python -m unittest discover -s tests
    dotnet run --project windows\Tests\SetupTests.csproj
    .venv\Scripts\python tests\live_watcher.py
    .venv\Scripts\python tests\live_watcher.py --hebrew
    .venv\Scripts\python tests\live_watcher.py --hebrew --erase
    .venv\Scripts\python tests\long_run.py

The tests that need a model are skipped until it has been made or downloaded.

## Licences

SkyVoice's own code is Copyright (C) 2026 elyasaf755 and licensed under the
[GNU General Public License, version 3](LICENSE). It comes without any warranty.

The installer also contains Python and the packages that SkyVoice uses, each under its own licence, which is
included with it. For those that come without the text of their licence, it is in `licences/`. Two are under
the GPL as well: [phonemizer 3.6.0](https://github.com/bootphon/phonemizer) and
[espeak-ng 1.52.0](https://github.com/espeak-ng/espeak-ng/tree/1.52.0), which comes with
[espeakng-loader](https://github.com/thewh1teagle/espeakng-loader). Their source code is at these links.

The models are not part of this repository. The English voice model is part of the installer, and the others are
downloaded from their publishers when first needed.

- Quinn, Riley, Casey, Jasper, Stella, Helen, Elise, Tessa, Imogen, Nora and Maya are original voices,
  designed from written descriptions with
  [Qwen3-TTS VoiceDesign](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign) (Apache 2.0). They
  are not recordings or copies of a person. `voices/*.wav` are the samples, `*.safetensors` the versions
  prepared for the `english` model of Pocket TTS 4.0.1. `elise.hebrew.wav` and `elise.asks.wav` are Elise's
  own voice speaking livelier sentences and questions, on which her Hebrew is based.
- Voice model: [Pocket TTS](https://huggingface.co/kyutai/pocket-tts) by Kyutai, CC BY 4.0. Changed for SkyVoice:
  converted to ONNX, with 8-bit numbers in its largest layers. Kyutai does not allow using it for anything
  illegal, harmful or deceptive, such as imitating a person's voice without consent.
- Michael and George come from the VCTK corpus (CC BY 4.0), by way of Kyutai's
  [list of speakers](https://huggingface.co/kyutai/tts-voices). Its `jean` and `cosette` are non-commercial
  only and left out on purpose.
- Fenrir, Puck and Liam: [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), Apache 2.0, run with
  [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) (MIT), which uses the GPL-licensed espeak-ng.
- Hebrew voice: [BlueV3](https://huggingface.co/notmax123/BlueV3-onnx), MIT, except its audio decoder
  (OpenRAIL-M, which forbids some uses) and the standard voice (from LibriTTS-R, CC BY 4.0). Its page has
  the details.
- Hebrew pronunciation: [RenikudPlus](https://huggingface.co/notmax123/RenikudPlus), Apache 2.0. SkyVoice makes an
  8-bit version of it on your PC.
- Hebrew reading: [paddleocr-hebrew](https://huggingface.co/Rivok/paddleocr-hebrew) by Rivok Labs, Apache 2.0.
