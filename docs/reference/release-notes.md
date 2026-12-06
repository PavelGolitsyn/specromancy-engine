# Changes since 0.1.4

- Runs with Unicode line or paragraph separators in event text, such as
  `block --details`, can now be read and resumed without a false corruption error.
- `validate` now seals only the output bytes that passed the artifact check.
  If the output changes, disappears, or becomes unreadable before sealing,
  `validate` reports `output-changed-during-validation` (exit code 6) and
  leaves the visit active for retry.
- PyPI and TestPyPI link to the notes for each new version. After PyPI
  verification passes, the same notes appear in GitHub Releases.

## Upgrade notes

No adapter regeneration or run migration is required.

If a validation command generates or formats the output, move that work into
the phase procedure before running `specromancy validate`. Validation commands
should leave the output unchanged.

If Unicode separators made a run unreadable, upgrade the engine and retry
`specromancy status RUN_ID` with the original event log.
