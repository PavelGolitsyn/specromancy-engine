# Native Windows support implementation plan

**Status — proposed.** The delivery target is a user in PowerShell installing the existing universal wheel into a dedicated native Python environment, starting a Git-backed workflow, closing the shell, and completing the same run in a new shell. The acceptance test uses the shipped release-documentation consumer outside the producer checkout.

Use x64 Windows Server 2025, PowerShell 7 (`pwsh`), Git for Windows, and a local NTFS worktree as the initial verification environment. Test the same CPython pins as Ubuntu and macOS, currently 3.11.15 and 3.14.4. Record the actual versions in CI. Treat additional shell versions, architectures, and filesystems as unverified until exercised. The runner label is available in the [GitHub-hosted runner inventory](https://github.com/actions/runner-images).

| Stage | Implementation boundary | Exit evidence |
| --- | --- | --- |
| [1. Establish the baseline](01-baseline.md) | Reproduce the current checkout and wheel failures with native tools | Comparable POSIX and Windows results for one revision |
| [2. Preserve run storage and path safety](02-storage-and-paths.md) | Directory synchronization, atomic writes, containment, and file identity | Interruption, recovery, ownership, and immutable-output tests pass |
| [3. Make Git and workflow execution portable](03-git-and-workflows.md) | Git paths and bytes, fixture fidelity, validation commands, and launchers | The full editable-install suite and adapter checks pass on all three systems |
| [4. Exercise the installed wheel from PowerShell](04-installed-wheel.md) | Existing distribution verifier and a two-session consumer test | Direct and sdist-rebuilt wheels pass isolated verification |
| [5. Gate CI and release on Windows](05-ci-and-release.md) | Ordinary builds and verification of the single release candidate | Both Windows Python versions gate release alongside Linux and macOS |
| [6. Publish the verified setup](06-documentation.md) | Consumer instructions, release guidance, and support claims | Documented commands reproduce the wheel acceptance test |

Implement in order. A Windows CI run can provide feedback from stage 1 onward. The permanent release gate belongs in stage 5. Treat exit criteria below as work to verify, not completed implementation evidence.

### Compatibility criteria across stages

- Keep Python 3.11+ and the single `py3-none-any` wheel with zero runtime dependencies. Packaging tools and PowerShell test code belong outside the installed engine.
- Preserve public CLI arguments, exit codes, JSON fields, schema versions, and the ability to continue existing Linux/macOS runs against their original configuration. Relative records and their hashes must remain stable for the same inputs. Absolute paths in action packets must work on the host that produced them.
- Keep state transitions under the existing lock and recovery protocol. Retain raw artifact hashes, approval invalidation, mechanically enforced mutation policies, and repository ownership checks.
- Change code where platform behavior differs. Use the existing Git, configuration, subprocess, persistence, and packaging boundaries. Keep workflow commands in the registered graph and generate any affected adapters from their sources.
