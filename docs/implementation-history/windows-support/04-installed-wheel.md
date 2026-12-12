# Stage 4. Exercise the installed wheel from PowerShell

**Depends on stage 3.** This is the user acceptance gate. Run it outside the producer checkout, once for the supplied wheel and once for the wheel rebuilt offline from its sdist.

### Extend the existing distribution verifier

1. In `tools/verify_distribution.py`, replace the POSIX-only guard and hard-coded `venv/bin/python` with native environment paths. In `tools/distribution_smoke.py`, resolve the installed console under the target environment's scripts directory, including `.exe` on Windows. Resolve Git for Windows and the PowerShell executable before restricting child `PATH`. Preserve required Windows environment values such as `SystemRoot`, system tool locations, and `PATHEXT` while keeping the consumer independent of producer code, user site packages, other Python installations, and network package indexes.
2. Keep the existing archive allowlists, safe extraction, metadata and source-byte comparisons, and package-origin checks. Test the direct and rebuilt installs with exact wheel paths and `--no-index --no-deps`. Both must expose the same console and module help, include the required package resources, and produce identical example adapter manifests. Keep the verifier's check for absent `Requires-Dist`. Review log decoding and `build_readme.py` metadata comparisons on Windows with Unicode documentation.
3. Extend the verifier's existing isolated consumer step with one small Windows-only PowerShell smoke script under `tools/`. Pass explicit wheel, temp, and example paths as needed. Copy the script with the existing smoke bundle or invoke it by absolute path as a test driver. Keep it outside package payloads. Use the example's existing graph and heading requirements. Reuse its fixtures and the existing Python walkthrough for the cross-platform coverage.

### PowerShell acceptance scenario

| Action | Required observation |
| --- | --- |
| From `pwsh -NoProfile`, install the exact wheel in a fresh native venv. If the verifier already created the venv, perform its Windows install step here exactly once. Put its `Scripts` first on process `PATH` | `Get-Command specromancy.exe` resolves inside that environment. Module and console report the expected help |
| Copy the shipped example, including `.gitignore`, into a temporary consumer with a space and a non-ASCII character in its path. Run `git init`, generate/check adapters, and record the consumer files | Git, the installed CLI, and the PowerShell host all operate on the same native root |
| Call `specromancy --json init --description-file sample-changes.md --pipeline release-documentation`, then start the pending phase. Capture the run ID and end this PowerShell process | Both commands return 8 and supply action packets. Only the run ID, consumer root, and environment location are needed by the next process |
| In a fresh `pwsh -NoProfile` process, restore the environment path, call `status` then `resume` with that ID, and author the draft at the resumed packet's output path | Status returns 0. Resume returns 8 for the same active visit. The packet supplies the original input, skill, template, and output paths |
| Validate the draft, start the pending review, write the required review headings, then validate the review and query terminal status | Draft validation and review start return 8. Review validation and final status return 0. The stored run is completed with outcome `approved` and exactly two sealed visits |

Use `ConvertFrom-Json`, record `$LASTEXITCODE` immediately after each native invocation, and fail on unexpected codes. Run emitted command arrays by passing the executable to `&` and splatting the remaining arguments. Use UTF-8 file writes and literal paths. Put driver state and logs outside the consumer worktree. Check each sealed SHA-256 against actual bytes, verify final event/manifest agreement, rerun terminal status to check idempotence, and compare the consumer snapshot outside run storage with the post-generation baseline. [PowerShell native exit status](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_automatic_variables#lastexitcode)

### Verification

Run `python -m unittest tests.packaging.test_distribution tests.packaging.test_consumer_roots tests.packaging.test_release_documentation`. With the pinned build tools installed, run the following from the producer in PowerShell. Use a new directory each time. The verifier must exit successfully and log both isolated wheel runs and the PowerShell assertions.

```powershell
$out = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
python -m build --sdist --wheel --no-isolation --outdir $out
$v = python -c "import pathlib,tomllib; print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])"
python tools/verify_distribution.py --wheel "$out/specromancy_engine-$v-py3-none-any.whl" --sdist "$out/specromancy_engine-$v.tar.gz" --log "$out/verify.log"
```
