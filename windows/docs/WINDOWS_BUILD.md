# Windows build, installation and verification

## Current delivery boundary

The development executor is Linux x86_64. The native Linux directory bundle was built and exercised with actual local models, but **no Windows EXE installer has been compiled, installed or tested in this session**. PyInstaller is not a cross-compiler. The supplied GitHub workflow and PowerShell build script are executable build recipes, not evidence that a Windows build has already passed.

Target: Windows 10 build 19041+ / Windows 11 x64. ARM64 native packaging and 32-bit Windows are outside this MVP. CPU-only inference is the tested desktop path. Unknown user hardware is not assigned invented specifications.

## Builder requirements only

- Windows x64, Python 3.12 x64 and Inno Setup 6. The workflow uses CPython 3.12.10 x64 on `windows-2022`.
- Internet to install pinned build dependencies and to obtain the free models for full acceptance checks.
- Several GB of free disk for wheels, unpacked Qt/native libraries, build output and test models. The installer size must be measured from the actual Windows artifact. The Linux directory bundle is roughly 600 MiB; that is not an asserted Windows installer size.
- No paid service or API billing. GitHub hosted build minutes, if used, must remain within the account's free allowance or be replaced by a local Windows build.

End users need none of these tools. The installer embeds CPython, Qt, SQLite, speech/translation runtimes, lexical resources, and media decoding libraries. Large model weights are not in the installer and are downloaded in the GUI after consent.

## Reproducible local build

From the project root:

```powershell
.\scripts\build-windows.ps1
```

The script creates a local `.venv`, installs the hashed `requirements.lock`, validates bundled asset hashes, copies dependency notices, runs the normal automated tests, invokes the target-OS PyInstaller directory build and compiles `packaging/installer.iss`.

Expected outputs:

- `dist/VocabCast/VocabCast.exe` with its entire `_internal/` directory.
- `release/VocabCast-0.1.0-Windows-x64-Setup.exe`.
- `release/unit-tests.xml` and dependency notices.

Do not copy just `VocabCast.exe` out of its directory bundle; the single installer distributes the entire bundle. Shared libraries intentionally remain replaceable to support applicable open-source license rights.

The installer is per-user, uses `PrivilegesRequired=lowest`, has no dependency bootstrapper, performs no administrator installation steps and preserves the personal vocabulary folder on uninstall. Its standard setup text is English; the app itself starts in Persian. Code signing is not configured. A Windows reputation prompt is possible for an unsigned new application; no claim of Microsoft certification is made.

## Automated Windows workflow

Trigger **Actions → Build and verify Windows desktop → Run workflow**. The default quick path runs unit tests, compiles the bundle/installer and uploads `VocabCast-Windows-x64-Installer` immediately, together with `SHA256SUMS.txt` and a build-status record. This path does not download model weights or claim full Windows acceptance. A later model-download problem cannot prevent access to an already-compiled installer.

Select **verify_models** to run the real-model checks and the second, fresh Windows runner installation test. Tagged releases always run those checks. Developer tools are removed from PATH for frozen/installed checks. The real-model report artifact is `VocabCast-Windows-model-verification`; installed results are in `VocabCast-clean-Windows-verification`. The portable directory is no longer uploaded as a duplicate large artifact; the installer contains it. Installer artifacts expire after seven days by default to reduce storage consumption.

Both verification jobs must pass before describing the Windows build as accepted. Download the reports and confirm `passed: true` in `frozen-acceptance.json` and `clean-windows-acceptance.json`. Neither Windows path has been executed in the current session. Merely obtaining a compiled installer is not installation verification.

Hosted runners still contain preinstalled system software and are not an absolute substitute for a blank consumer Windows VM. The following manual acceptance gate is required before calling the MVP verified on clean Windows.

## Clean consumer Windows verification

Use a fresh Windows x64 VM or Windows Sandbox with no developer tools installed:

1. Copy only the Setup EXE into the machine. Confirm Python, Node, FFmpeg, Git and Anki are absent.
2. Install as a standard user. Confirm no UAC/admin dependency installation occurs and launch from the Start menu.
3. Confirm Persian shaping, RTL controls, English LTR and IPA rendering. Open every page, resize the window and verify scrolling/navigation.
4. From Settings, verify available RAM/free disk and model byte sizes. Decline a download; confirm no download starts. Accept the speech/translation downloads and observe progress/integrity checks. Interrupt the network and retry; bytes must recover or a useful error must be shown.
5. Import the included public JFK fixture in each of WAV/MP3/MP4/MKV. Do not install codecs or FFmpeg. Confirm each transcript reaches a complete preview.
6. Select B1 and verify only classified B1/B2/C1/C2 items, plus separately enabled Unknown items, appear. Search, sort, deselect a candidate and edit a meaning. Confirm no final cards exist before the Generate action.
7. Generate a deck. Inspect bilingual meanings, source quote, actual timestamp, independent example and translation. Review machine/ambiguity notices. Items missing mandatory content must require correction rather than silently saving incomplete cards.
8. Close/reopen. Check cards, categories and source links. Reveal a card, apply each review rating, close/reopen and verify stored due state and history. Verify a known word leaves the queue and can return.
9. Rename a deck, move it between categories, search Persian/English text and export TSV. Verify UTF-8, HTML escaping and explicit Front/Back/Source/Category/CEFR/VocabCastId mapping in Anki or a text importer. Anki is optional.
10. Run the 330-second speech fixture, cancel after a complete chunk and resume. Check that the window remains responsive and the user file is untouched. Test a multi-hour representative source on the actual target hardware; do not extrapolate the silent decode benchmark into a transcription speed guarantee.
11. Try an invalid URL, restricted Spotify link, unsupported webpage, corrupt audio, empty audio and non-English speech. Verify clear alternatives. Separately assess YouTube and Castbox under permitted public access; no bypass should occur.
12. Create and restore a backup, including review history. Test a damaged backup and confirm current data survives. Close during a job and verify recovery; check owned temporary downloads are removed.
13. Uninstall. Verify personal vocabulary and backups remain. Reinstall and verify the library is preserved.

For an automated installed-binary check, development/release engineers can use:

```powershell
VocabCast.exe --self-test --models-dir "C:\path\to\consented-models" --report "C:\path\to\acceptance.json"
```

This uses temporary test data, not the user's vocabulary. Normal operation requires no terminal commands.

## Failure diagnostics

Keep the complete `dist/VocabCast` directory, `build/VocabCast/warn-VocabCast.txt`, relevant JSON/XML reports and the installed app's rotating `diagnostics.log`. A missing DLL or Qt plugin is a packaging failure: fix the bundle and rerun clean checks. Do not tell users to install Python or native runtime plugins manually as a workaround.

Before public binary redistribution, satisfy the corresponding-source and notice requirements in `THIRD_PARTY_NOTICES.md`. A successful private build is not a completed public licensing audit.

