# Stage 1. Establish the baseline

**Deliverable.** A failure inventory for the starting revision, with the first failing operation and a named verification target for each fix. Use the current test workflow and distribution verifier as the baseline. The repository currently describes Windows as unverified.

### Reproduce the starting state

1. Use clean disposable checkouts of the same commit on a supported POSIX runner and the proposed Windows runner. Record the commit, OS image, architecture, filesystem, Git version, shell version, Python executable, and effective Git settings for line endings, file modes, and symlinks. Probe whether the **test account** can create a file symlink and a directory junction in its temporary directory. A normal consumer with a regular worktree should need neither operation.
2. Provision the CI-pinned interpreter with the existing uv pin. On Windows, run the commands below from PowerShell for each Python pin, using a fresh checkout or environment each time. Check the exit status of each setup command. Confirm that Git and the installed console resolve to native executables and that Python reports the requested version and `sys.platform == "win32"`.

   ```powershell
   $version = '3.11.15'
   uv python install --no-bin $version
   $basePython = uv python find --managed-python $version
   & $basePython -m venv .venv
   $scripts = (Resolve-Path .\.venv\Scripts).Path
   $env:Path = "$scripts;$env:Path"
   python -m pip install -r tools/requirements-build.txt
   python -m pip install --no-index --no-build-isolation -e .
   python -c "import sys; print(sys.version, sys.platform, sys.executable)"
   Get-Command git.exe, python.exe, specromancy.exe
   ```

3. Run `python -m unittest discover`, `specromancy adapters generate --check`, and `python bin/specromancy adapters generate --check` separately. On POSIX, also execute the checkout launcher directly. Build the wheel and sdist into an empty directory outside the checkout, then invoke the verifier with those exact paths as in stage 4. Capture failing output before changing fixtures or platform guards.
4. Install the wheel with `--no-index --no-deps` into a second environment outside the producer. Initialize Git in a copy of the release-documentation example. Exercise `init --description-file sample-changes.md --pipeline release-documentation --json` even if the verifier exits at its POSIX guard. This distinguishes the first runtime failure from the verifier's own assumptions.

### First places to inspect

| Observation in the checkout | Investigate in |
| --- | --- |
| Both artifact and manifest replacement open the parent directory for `fsync` | Stage 2 |
| The submodule top-level check compares Git stdout to native path bytes | Stage 3 |
| Compatibility fixtures set POSIX modes, some tests execute an extensionless shebang, and the shipped validation command names `python3` | Stage 3 |
| The verifier requires `os.name == "posix"` and constructs `bin/python`. Some smoke tests expect an extensionless console | Stage 4 |
| Both verification matrices have two operating systems. The release workflow defaults to Bash | Stage 5 |

**Exit check.** Retain commands, observed return codes, and logs with the revision in the implementation PR or CI run. Distinguish provisioning failures from product failures. Record any pre-existing POSIX failures so the Windows changes can be reviewed against the same starting point.
