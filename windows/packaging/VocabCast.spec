# Build on the target operating system using Python 3.12 x64.
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, copy_metadata

ROOT = Path(SPECPATH).parent
datas = [(str(ROOT / "vocabcast" / "assets"), "vocabcast/assets"),
         (str(ROOT / "licenses"), "licenses"),
         (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
         (str(ROOT / "LICENSE"), ".")]
binaries = []
hiddenimports = ["PySide6.QtTextToSpeech", "PySide6.QtTest", "fsrs", "fsrs.scheduler",
                 "nltk.tag.perceptron", "nltk.corpus.reader.wordnet", "sentencepiece",
                 "faster_whisper", "tokenizers", "huggingface_hub", "youtube_transcript_api"]
for module in ("av", "ctranslate2", "onnxruntime", "sentencepiece", "tokenizers"):
    found_data, found_bins, found_imports = collect_all(module)
    datas += found_data
    binaries += found_bins
    hiddenimports += found_imports
datas += collect_data_files("faster_whisper")  # Includes Silero VAD ONNX weights.
for module in ("fsrs", "faster-whisper", "ctranslate2", "av", "nltk", "PySide6", "requests"):
    datas += copy_metadata(module)

a = Analysis([str(ROOT / "packaging" / "entry.py")], pathex=[str(ROOT)],
             binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             hookspath=[], hooksconfig={}, runtime_hooks=[],
             excludes=["torch", "tensorflow", "transformers", "scipy", "sklearn", "pandas",
                       "matplotlib", "IPython", "sympy", "tkinter", "PyQt5", "PyQt6"],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="VocabCast", debug=False,
          bootloader_ignore_signals=False, strip=False, upx=False, console=False,
          icon=str(ROOT / "packaging" / "icon.ico") if (ROOT / "packaging" / "icon.ico").exists() else None,
          contents_directory="_internal")
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="VocabCast")

