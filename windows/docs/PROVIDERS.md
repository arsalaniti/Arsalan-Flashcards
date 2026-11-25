# Online provider support — separate from file support

The app never logs in, decrypts DRM, bypasses a paywall, rotates proxies to avoid blocking, or claims that every URL is accessible. Request only content you are permitted to retrieve and process under the provider's terms. The import screen asks for the user's content permission before online acquisition. Existing public text/captions are preferred over local speech transcription where available.

| Provider/input | Implemented method | Actual test in this session | Scope and fallback |
|---|---|---|---|
| YouTube | `youtube-transcript-api` retrieves public English captions; oEmbed retrieves the source title; no media downloader | Successful retrieval of 315 caption passages from the public Tim Urban TED video; title detected. Exact test is in `provider-smoke-linux.json` | Caption access only, conditional on public availability and permitted use. Automatic captions are labeled uncertain. No guarantee for another video, network or region; import SRT/VTT/TXT or an authorized media file if unavailable |
| Castbox | Discover publicly advertised RSS `<link>` from an accessible page, then read RSS enclosures | No live Castbox episode has been validated | Experimental discovery only. Not advertised as universal Castbox media support. Supply the official public RSS feed, direct file, subtitles or transcript |
| Spotify | Source recognition and clear explanation of unsupported direct acquisition | Unsupported-provider behavior verified by automated test | Direct Spotify acquisition is unsupported. Use the publisher's RSS, transcript or authorized file. No Spotify stream scraping or DRM workaround |
| Public podcast RSS | Parse RSS/Atom enclosures, display episode chooser, preserve selected episode title, prefer readable public transcript link | NPR Planet Money feed: 355 episodes parsed; Security Now feed: 20 episodes parsed | Feed retrieval/episode discovery tested. These tests did not transcribe every episode or establish download rights for all enclosures. Restrictions or unavailable enclosures fail gracefully |
| Direct HTTP audio/video URL | Stream into owned temporary storage, decode locally, clean on completion/failure | Public JFK WAV from whisper.cpp received successfully | Public, directly accessible file only; available disk and codecs still matter. Network interruption offers retry and keeps completed transcript checkpoints, not a permanent media archive |
| Direct TXT/SRT/VTT URL | Fetch UTF-8 text; parse subtitle times exactly where present | Parser covered by automated tests; live direct-caption URL not separately validated | Supported text formats only. Unsupported or failed podcast transcript links fall back to the public enclosure, when available |
| Local media/subtitles/transcript | No network acquisition | Four real containers and real ASR, translation and UI acceptance passed | Most dependable route when provider access is restricted |

## Failure behavior

Invalid schemes, missing hosts, embedded credentials and invalid ports are rejected. Network failures display a useful message. Unsupported webpage links recommend a direct file, RSS or transcript. YouTube with no English captions or blocked requests offers manual subtitle/media alternatives. The app does not treat a failure as a completed transcript or reviewed candidate list.

RSS/text metadata responses have a 32 MiB protective bound. Media downloads have no duration cap; they stream with free-space checks. The original input file is untouched. Owned online media is removed in pipeline cleanup, including after errors. Startup removes residue left by a killed process.

Provider behavior is time-sensitive. The live results are observations from 2026-11-23 on the development network, not an ongoing availability promise or a statement that every provider permits every acquisition. Re-run permitted examples with `scripts/test-online-providers.py` when validating a release.

