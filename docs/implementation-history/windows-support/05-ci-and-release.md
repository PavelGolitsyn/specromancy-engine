# Stage 5. Gate CI and release on Windows

**Depends on stage 4.** Both existing verification matrices should contain six required entries. Release verification must test the exact wheel and sdist selected for publication.

### Wire the two matrices

| Workflow | Windows checks | Release behavior |
| --- | --- | --- |
| `.github/workflows/tests.yml` | Add `windows-2025` for 3.11.15 and 3.14.4. Provision the dedicated editable environment, run full discovery and both adapter checks, build a fresh wheel/sdist, and run stage 4 | Runs on the existing push, pull-request, and manual triggers with read-only permissions |
| `.github/workflows/release.yml`, job `verify` | Add the same runner and both pins. Download the build job's artifact by ID. Run the trusted `release-control/tools/release.py check` with its exact filenames, version, and SHA-256 values before exercising either package | The single Ubuntu build supplies all six jobs. Every verify entry must pass before `tag`. Existing promotion and registry smoke jobs continue to consume that verified build |

1. Retain the pinned checkout and uv actions. Use `shell: pwsh` for Windows shell steps and override the release workflow's Bash default there. Use native `Scripts` and absolute paths for the current step, then append the scripts directory to `$env:GITHUB_PATH` for subsequent steps. Verify the managed interpreter and Git executable selected. Keep simple `python -m unittest discover` and installed CLI invocations shared across the matrix.
2. Audit each multiline step for shell assumptions, including `$RUNNER_TEMP`, command substitution, backslash continuations, the extensionless checkout launcher, and the final log display. Use the runner temp path, exact artifact filenames, and native argument passing. Split independent checks into steps or check each native exit code so a later success cannot hide an earlier failure. Only the lifecycle smoke handles documented action-required exit codes as expected outcomes.
3. Keep the candidate's checkout and trusted release-control checkout distinct. Use the trusted release identity check and the candidate's distribution verifier as the current workflow does. Preserve the existing permission scopes, publication dependencies, and immutable candidate hashes. The sdist rebuild is disposable verification input. Tagging, publishing, and registry downloads remain single jobs with their existing environments.
4. Include interpreter, Git, PowerShell, runner image, package hashes, and the isolated consumer result in verification evidence. Print the verifier log on ordinary CI failure and retain each matrix entry's log in release CI using the existing unique artifact names. Check Windows timing against the current verification timeout on a real run.

### Verification

- Extend `tests/packaging/test_release_pipeline.py` at its existing workflow-contract test to detect loss of the Windows entries, either Python pin, or the `verify` dependency of `tag`. Keep assertions scoped to release behavior. Run `python -m unittest tests.packaging.test_release_pipeline` and `python -m unittest discover`.
- Require green ordinary CI results for all six entries. For release rehearsal, use the existing read-only check command with the hashes of **one Ubuntu-built candidate** downloaded onto Windows. Run stage 4 on that pair and retain the log. Also verify in a disposable copy that a mismatched candidate hash makes the identity check fail before installation.
- Review the workflow dependency graph and the executable verification steps before merging. The first authorized release supplies final evidence from the actual release matrix. PR verification and rehearsal require no tag, registry credentials, or publication.
