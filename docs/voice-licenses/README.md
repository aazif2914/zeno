# Windows voice credits

Zeno bundles the [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) model by hexgrad under [Apache 2.0](Apache-2.0.txt). The [Kokoro ONNX model files release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) provides the INT8 ONNX conversion by [taylorchu](https://huggingface.co/taylorchu/kokoro-onnx) and the v1.0 voice bank. Zeno uses those two files unchanged.

- [Kokoro ONNX 0.6.1](https://github.com/thewh1teagle/kokoro-onnx) · [MIT license](kokoro-onnx-MIT.txt)
- [ONNX Runtime](https://github.com/microsoft/onnxruntime) · [MIT license](onnxruntime-MIT.txt)
- [eSpeak NG](https://github.com/espeak-ng/espeak-ng) via [espeakng-loader 0.2.4](https://pypi.org/project/espeakng-loader/0.2.4/) and [Phonemizer](https://github.com/bootphon/phonemizer) provide phoneme conversion. See the [GNU GPL](GPL-3.0.txt) and upstream projects for their source and terms.

The model files are application assets. Personal settings and recordings are separate.
