# Stage 2. Preserve run storage and path safety

**Depends on stage 1.** The first production milestone is a run that can be created, updated, and recovered on a local Windows volume. The existing schema and write order define the compatibility boundary.

### Implementation

1. Consolidate the duplicate directory-sync routines in `src/specromancy_engine/artifacts.py` and `_runs/run_persistence.py` into one private function. Retain directory open, sync, and close on POSIX, including error propagation. On Windows, omit that specific POSIX directory operation. Keep same-directory temporary files, file flush and `os.fsync`, close before `os.replace`, and cleanup on failure. Preserve the existing fault-injection points. Specify the Windows guarantee as atomic replacement and tested process-interruption recovery on the verified filesystem. Record separately the absence of an explicit directory flush when discussing power loss.
2. Retain exclusive lock creation in `locking.py`, close-before-unlink, owner diagnostics, and manual stale-lock handling. Exercise contention between independent processes. A competing writer must receive exit 10 without changing state. Test a failed replace with an injected I/O error and, on Windows, a real held handle that prevents replacement. Close the handle, retry, and check the result. Scope any fix to the failing operation and surface unexpected I/O errors.
3. Trace native paths from `hashing.py`, `_config/config_fields.py`, and `registry.py` through the run store and `_adapters/adapter_ownership.py`. Preserve the existing allowed relative references within `workflow/`. Apply host path checks at resolution or write boundaries while keeping logical paths in TOML, JSON, hashes, and adapter manifests slash-separated. Exercise drive-qualified and drive-relative paths, UNC and device forms, alternate streams, reserved components, trailing dots/spaces, and case aliases of owned paths. Check the **final target** for ownership and containment before writes and retirement of stale adapters.
4. Cover Windows junctions as well as symlinks at the boundaries that already restrict redirects, including the workflow root, run storage, and adapter parents. Keep allowed in-tree workflow references valid. Where `is_symlink()` alone misses a redirected directory, use Python 3.11-compatible filesystem inspection at that boundary. Test with a disposable outside directory and verify its contents remain intact. Preserve legal POSIX filenames and existing POSIX checks.

### Verification

```sh
python -m unittest tests.engine.unit.test_run_persistence tests.engine.unit.test_run_store
python -m unittest tests.engine.contract.test_interruptions tests.engine.contract.test_recovery
python -m unittest tests.engine.unit.test_config tests.engine.unit.test_registry tests.engine.contract.test_adapter_drift
```

Extend those suites for the specific uncovered Windows behaviors. Verify failure before replacement preserves the previous manifest and events. After manifest replacement and before event append, a fresh process must append exactly one recovery event. Check contiguous sequence and revision numbers, the final manifest hash, idempotent replay, preserved sealed output bytes, and temporary-file cleanup. Compare the POSIX results with stage 1. A failure to persist safely on Windows blocks the wheel gate.
