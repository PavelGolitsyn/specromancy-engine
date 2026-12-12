# Stage 3. Make Git and workflow execution portable

**Depends on stage 2.** Run the same editable-install contracts with native Git and native Python. Preserve the information that read-only phases use to detect changes.

### Git and byte identity

1. In `src/specromancy_engine/git.py`, use filesystem identity for the submodule top-level comparison after decoding the path returned by Git and removing its record terminator. Test the same worktree spelled with Git's forward slashes and native Windows drive separators. Retain the check that rejects an ordinary nested directory and the checks on redirected submodules. Keep NUL-delimited filename and index output as bytes. Include a tracked Unicode filename, a worktree with spaces, initialized and uninitialized submodules, and a modification inside an initialized submodule.
2. Exercise unchanged, added, edited, renamed, deleted, staged-only, and mode-changed paths through the existing Git and mutation-policy tests. Preserve HEAD, branch, index hashes, and the snapshot of actual worktree bytes. On Windows exercise a writable/read-only attribute change. Keep the executable-bit test on filesystems that implement it. Exercise names that differ only by case against the manifest and allowlist where native file identity could authorize the wrong file. [Python file-mode semantics](https://docs.python.org/3.11/library/os.html#os.chmod)
3. Check out fresh copies with Git line-ending conversion enabled and disabled. Adapter manifests hash raw source bytes, compatibility fixtures embed digests, and the verifier compares archive members to the checkout. Use producer `.gitattributes` rules for the text inputs, outputs, and fixtures that require LF, including all byte-compared sdist/wheel sources. Inspect `git ls-files --eol` in a fresh checkout. For byte-defined temporary fixtures, write explicit LF or exact bytes. Keep CRLF coverage for real consumer inputs and verify that changing those bytes changes the recorded hash. [Git working-tree line endings](https://git-scm.com/docs/gitattributes#_eol)

### Test fixtures and command execution

1. Review `tests/engine/contract/compatibility_support.py` and `test_compatibility.py` first. Explicitly restore saved fixture bytes on every host. Normalize only host-native **absolute response paths** in comparisons. Where a golden lifecycle deliberately requires mode 0644, supply the historical mode at the fixture's snapshot boundary for that replay. Verify real native mode and mutation behavior separately through `test_git.py` and the installed contracts. Retain the historical states, their hashes, approval invalidation, and event replay checks.
2. In `tests/engine/contract/test_launcher.py`, keep direct shebang execution on POSIX and invoke the checkout script with the selected Python on Windows. Test the installed console and module on both. Fix platform-specific fixture setup throughout discovery and the copied consumer suite, including lookup of `specromancy.exe` in `tests/packaging/test_release_documentation.py`. Use explicit UTF-8 for UTF-8 fixtures, encode interpreter paths safely in fixture TOML, and use `sys.executable` for test-owned subprocesses.
3. Separate capability-specific assertions within mixed tests. Exercise real symlinks in a capable Windows CI environment and junctions in Windows containment tests. Keep ordinary wheel use in an unprivileged worktree. The distribution smoke rejects skipped tests, so its Windows job must execute the copied suite and enforce its assertions. Resolve fixture capabilities during provisioning and retain the skip check.
4. The producer's `workflow/pipelines/implementation.toml` names `python3` for its required validation command. Use the dedicated environment's `python -m unittest discover` in that graph and verify interpreter selection on all three platforms. Keep configured consumer argv literal and shell-free in `commands.py`. This graph edit changes its canonical hash. Test upgrade of the engine with the original graph and document that in-flight producer runs need their original graph until completion. Regenerate affected files with `specromancy adapters generate` and review manifest changes.

### Verification

```sh
python -m unittest tests.engine.unit.test_git tests.engine.contract.test_safety tests.engine.contract.test_compatibility
python -m unittest tests.engine.contract.test_launcher tests.engine.contract.test_engine_orchestration tests.shipped_configuration.test_pipeline
python -m unittest discover
specromancy adapters generate --check
python bin/specromancy adapters generate --check
```

Also run `bin/specromancy adapters generate --check` directly on POSIX. Confirm a second generation yields identical bytes. On Windows, run a validator with spaced arguments from a spaced consumer directory and exercise its success, required failure, and timeout results. Close the stage when discovery passes on all three systems and intentional POSIX behavior is still covered.
