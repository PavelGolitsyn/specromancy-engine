# Stage 6. Publish the verified setup

**Depends on stage 5.** Give a Windows user a short path from a wheel on disk to a resumed, completed workflow. Publish support claims with the tested shell, OS image, architecture, Python versions, and Git version.

### Consumer documentation

1. In `docs/guides/installation.md`, add a PowerShell setup beside the existing POSIX setup. Start from native Python 3.11+ and Git for Windows on `PATH`. Show how to select the interpreter, create a dedicated venv, use its `Scripts\python.exe` to install a quoted local wheel with `--no-index --no-deps`, and put that venv's `Scripts` first on the process path. This works without running an activation script or changing machine policy. Include `Get-Command git.exe, python.exe, specromancy.exe` and both supported help entry points.
2. In `examples/release-documentation/README.md`, show how to copy the example to a new consumer directory including hidden files, initialize Git, and use the registered `release-documentation` pipeline. Show the minimum PowerShell commands for `init`, saving the returned run ID, `status`, and `resume` in a fresh session. Continue from the returned action, writing UTF-8 Markdown at the packet path and validating each visit. Reuse the stage 4 tested commands or a single tested documentation block so the walkthrough and smoke stay aligned. Explain exit 8 where the reader encounters it. The terminal check is exit 0, status `completed`, and outcome `approved`.
3. Update the platform statement in the root `README.md` and link to that setup. In `docs/guides/distribution-verification.md` and `docs/guides/releasing.md`, record the tested matrix, PowerShell build and verification invocation, and where to find verification logs. Add upgrade guidance for the shipped validation-command change and the Windows feature to the appropriate section of `docs/reference/release-notes.md`. Update `docs/reference/contracts.md` where storage, path, or Git guarantees need platform detail. Check that the README included in wheel metadata still renders and links correctly.

### Verified limitations

For each qualification, give the observed behavior, the tested environment, and its practical consequence. For example, document the directory-sync boundary from stage 2 as an implementation property and identify the interruption cases actually tested. Record Windows file-mode behavior or fixture-only symlink privileges if they affect the described operation. Keep test-environment prerequisites distinct from requirements for an ordinary consumer. A skipped case or an untested environment establishes a coverage boundary, not a product failure.

### Acceptance and handoff

- Follow the published setup in a clean PowerShell session with just the wheel, example files, native Python, and Git for Windows. Close the shell at the documented checkpoint. Complete the same run in a second session. Verify paths with spaces, exact exit codes, two sealed outputs, and the terminal outcome against the stage 4 smoke.
- Run `python -m unittest tests.packaging.test_build_readme tests.packaging.test_release_documentation tests.packaging.test_distribution`, full discovery, and the adapter drift checks. Rebuild and verify the final packages after documentation edits because the README and guides are distribution inputs.
- Link the six CI results and the Windows candidate-verification logs in the implementation PR. Identify each artifact by commit, version, and SHA-256. Label rehearsal and actual release evidence separately. Document any remaining unverified scope precisely and date the verified support statement to the release that ships it.
