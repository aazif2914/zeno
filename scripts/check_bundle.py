"""Frozen-bundle smoke check: fail loudly if the exe lost a lazy engine.

Usage: python scripts/check_bundle.py <dist/Zeno folder>
Exits 1 listing every missing piece (the missing-edge_tts class of bug
silently degraded the shipped exe to the SAPI fallback voice).
"""
from __future__ import annotations

import sys
from pathlib import Path


def check_bundle(root: Path) -> list[str]:
    problems: list[str] = []
    if not (root / "Zeno.exe").is_file():
        problems.append("Zeno.exe missing")
    internal = root / "_internal"
    if not internal.is_dir():
        return problems + ["_internal directory missing"]
    required_dirs = ["edge_tts", "aiohttp", "numpy", "zeno"]
    for name in required_dirs:
        if not (internal / name).is_dir():
            problems.append(f"_internal/{name} missing")
    if not any(internal.glob("*miniaudio*")):
        problems.append("_internal/miniaudio missing")
    for rel in ("zeno/sapi_worker.ps1", "zeno/sapi_synth.ps1", "config/persona.md"):
        if not (internal / rel).is_file():
            problems.append(f"_internal/{rel} missing")
    if any(internal.glob("kokoro_onnx-*.dist-info")):
        espeak = internal / "espeakng_loader"
        if not any(espeak.glob("*espeak*.dll")) or not (espeak / "espeak-ng-data" / "phondata").is_file():
            problems.append("Kokoro's bundled eSpeak library or phoneme data is missing")
        if not (internal / "kokoro_onnx" / "config.json").is_file():
            problems.append("Kokoro's bundled vocabulary is missing")
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path("dist/Zeno")
    problems = check_bundle(root)
    if not problems:
        from PyInstaller.archive.readers import CArchiveReader
        from PyInstaller.loader.pyimod01_archive import ArchiveReadError

        try:
            archive = CArchiveReader(str(root / "Zeno.exe"))
            embedded = next((name for name in archive.toc if name.endswith(".pyz")), None)
            if not embedded or "pytesseract" not in archive.open_embedded_archive(embedded).toc:
                problems.append("Bundled local OCR dependency (pytesseract) is missing")
        except (OSError, ArchiveReadError) as error:
            problems.append(f"Cannot read the executable archive: {error}")
    if problems:
        print(f"BUNDLE CHECK FAILED for {root}:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"BUNDLE CHECK PASSED for {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
