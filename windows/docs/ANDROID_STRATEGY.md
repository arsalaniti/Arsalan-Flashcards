# Android strategy — documentation only

No Android implementation has been started. Windows MVP acceptance and the user's explicit approval are prerequisites for Android work.

## Reuse

Reuse CEFR/lexical data subject to its licenses, canonical item/POS/sense identities, UTF-8 JSON contracts, source relationship rules, UTC scheduling semantics, content-validation rules and cross-platform acceptance fixtures. SQLite schema concepts can map to Room or another Android SQLite layer. Anki content export remains optional.

The Python Qt desktop UI, Windows installer, CTranslate2 Windows DLLs, PyAV wheel and desktop TTS backend are not portable Android components. No claim is made that installing those components on Android is feasible unchanged.

## Feasible implementation path after approval

1. Native Kotlin/Compose interface with correct Persian RTL and English LTR. Store learning data with Room/SQLite. Keep media picking, permission requests, model management and review screens within one app.
2. Import media through Android's Storage Access Framework. Stream through platform decoding where compatible; evaluate a suitably licensed native decoder for missing codecs. Never request broad storage or background microphone permissions unnecessarily.
3. Evaluate whisper.cpp with an Android NDK/JNI layer and small quantized models. Benchmark actual Android CPU/memory/thermal constraints. Do not assume desktop six-hour inference performance on a phone.
4. Implement the lexical and preview pipeline against the same JSON fixtures. Bundle licensed lexical data in SQLite rather than a Python runtime. Initially favor dictionary-backed enrichment and manual correction; any mobile translation engine requires real Persian quality and memory tests.
5. Evaluate an ONNX/mobile-native translation engine with properly exported encoder/decoder and cache graphs. Download weights only after clear consent and size checks. M2M100 desktop CT2 files cannot simply be renamed and reused. If hardware cannot support offline translation, remain explicit about the available dictionary/manual mode rather than adding a paid cloud API.
6. Integrate an actual maintained FSRS implementation for the chosen mobile stack and version it. Verify equivalence against exported official FSRS test vectors, including learning/relearning, same-day ratings, UTC boundaries and state migrations.
7. Use WorkManager/foreground services for long media jobs with visible progress and cancellation. Persist checkpoints atomically and clean owned temporary media after completion or cancellation. Account for Android process eviction and background limits.
8. Preserve conservative provider policies: public RSS/captions/files only when permitted, no DRM/login/paywall bypass. Do not depend on Spotify media access.

## Migration and distribution

Add an explicitly versioned VocabCast portable archive before Android import. It must preserve vocabulary IDs, source links, UTC dates, complete FSRS state, scheduler parameters/version and review logs. A raw SQLite file from an unknown future schema must not be opened and reinterpreted silently. Export/import Anki TSV does not preserve FSRS learning state.

No required cloud service. If user-controlled sync is later added, make it optional, define conflict handling and encryption and document any provider costs. An APK with in-app model downloads should remain self-contained for end users; desktop developer tools are never user dependencies.

Release only after real device tests, long-job interruption/eviction tests, model integrity tests, accessibility checks, RTL rendering checks and a documented quality/performance budget on representative low/mid/high-tier hardware.

