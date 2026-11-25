# Third-party notices and redistribution

VocabCast application source is released under GPL-3.0-or-later. Copyright (c) 2026 VocabCast contributors. The lexical datasets, fonts, model weights, and dependency code retain their own licenses. This is a source-first experimental release, not a signed or Windows-certified binary release.

| Component | Pinned version / origin | License / attribution |
|---|---|---|
| Python | 3.12, official CPython | PSF; runtime license is included by the freezer |
| PySide6 / Qt | 6.8.3 | LGPLv3 / applicable GPLv3 terms; The Qt Company and contributors |
| PyInstaller | 6.16.0 | GPLv2 with bootloader distribution exception |
| FSRS | py-fsrs 6.3.3 | MIT; Jarrett Ye, Joshua Hamilton, contributors |
| faster-whisper | 1.2.1 | MIT; SYSTRAN and contributors |
| CTranslate2 | 4.9.1 | MIT; OpenNMT and contributors |
| Whisper tiny weights | OpenAI, pinned SYSTRAN conversion in model_catalog.json | MIT; weights downloaded separately with consent |
| M2M100 418M weights | Meta/Facebook, pinned JustFrederik int8 conversion | MIT; original model and conversion attribution; downloaded separately |
| PyAV | 19.0.2 | BSD-3-Clause for binding code; bundled FFmpeg and codec libraries have separate LGPL/GPL and other notices; inspect exact target-platform binaries |
| FFmpeg used by PyAV wheels | upstream vendor manifest in licenses/pyav-ffmpeg-build.json | See vendor build and corresponding library licenses; Linux avcodec reports LGPLv3-or-later. Do not infer the license of all bundled components from the PyAV metadata |
| NLTK | 3.9.2 | Apache-2.0 |
| Princeton WordNet | 3.0, unmodified NLTK archive | Princeton WordNet license, reproduced in licenses/wordnet-LICENSE |
| CMU Pronouncing Dictionary | unmodified NLTK archive | Carnegie Mellon University; terms and provenance in licenses/cmudict-README |
| Averaged perceptron tagger | NLTK English JSON model | MIT; Matthew Honnibal / TextBlob tagger contributors; package metadata and license included |
| CEFR-J Wordlist | 1.5, unmodified Open Language Profiles CSV | Compiled by Yukio Tono, Tono Laboratory, Tokyo University of Foreign Studies. Retrieved via https://github.com/openlanguageprofiles/olp-en-cefrj on 2026-11-23. Repository permits free research and commercial use with proper citation. Source terms preserved in assets/cefr-attribution.md |
| Octanove Vocabulary Profile | C1/C2 1.0, unmodified Open Language Profiles CSV | Octanove Labs; CC-BY-SA-4.0. Attribution and license included. Derived datasets must retain applicable share-alike terms |
| VocabCast bilingual entries | original small editorial dataset, 2026 | GPL-3.0-or-later with application source; estimated definitions, no proprietary dictionary copied |
| Vazirmatn | Rastikerdar / project contributors | SIL Open Font License 1.1, included beside the font |
| JFK speech fixture | US presidential address, provided by whisper.cpp sample repository | Public-domain US government speech; fixture obtained from https://github.com/ggml-org/whisper.cpp/tree/master/samples. Additional containers and the repeated test clip are local re-encodings, not new recordings |

The application does not ship proprietary Oxford/Cambridge vocabulary data, paid APIs, paid speech services, or translation-service credentials.

## Dynamic libraries and user modification

The freezer uses a directory bundle, not a static Qt executable. Installed libraries remain separate files under `_internal/`. Users may replace the Qt/PySide and other compatible shared libraries with modified ABI-compatible versions; VocabCast does not impose a signature or integrity gate on those libraries. Keep architecture and versions compatible. Close the app, back up the original library folder, replace the library files and matching plugin files, and restart. No restriction is imposed on reverse engineering for debugging modifications to LGPL components. Application source and build scripts are provided.

Upstream sources and build definitions are available from:

- https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.8.3
- https://download.qt.io/archive/qt/6.8/6.8.3/single/
- https://github.com/PyAV-Org/PyAV/tree/v19.0.2
- https://github.com/PyAV-Org/pyav-ffmpeg/tree/9.0.2-1
- https://github.com/FFmpeg/FFmpeg
- https://github.com/OpenNMT/CTranslate2/tree/v4.9.1
- https://github.com/open-spaced-repetition/py-fsrs/tree/v6.3.3

`scripts/collect-licenses.py` copies the installed distributions' notices into the frozen application and writes an exact-version inventory. Before publicly distributing a binary, the release maintainer must audit the actual target-platform dependency notices and satisfy corresponding-source delivery obligations, including FFmpeg codec dependencies and Qt. A link to this source project alone is not a substitute for third-party corresponding source when its license requires that source. The supplied Windows workflow is a build/verification workflow; it does not publish binaries publicly or claim that this release gate has been completed.

Data licenses are separate from software licenses. Model downloads are not executable installers. No external component is installed with administrator privileges.

