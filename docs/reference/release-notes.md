# Changes since 0.1.4

- Runs with Unicode line or paragraph separators in event text, such as
  `block --details`, can now be read and resumed without a false corruption error.
- PyPI and TestPyPI link to the notes for each new version. After PyPI
  verification passes, the same notes appear in GitHub Releases.

## Upgrade notes

No workflow changes, adapter regeneration, or run migration are required.
If Unicode separators made a run unreadable, upgrade the engine and retry
`specromancy status RUN_ID` with the original event log.
