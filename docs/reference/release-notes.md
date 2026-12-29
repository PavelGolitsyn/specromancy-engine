# Changes since 0.1.4

- `init` rejects conflicting fixed output paths, NUL characters, components
  longer than 255 UTF-8 bytes and absolute output paths that exceed the
  filesystem limit. The engine also checks the next
  visit's destination before recording a transition approval request or grant.
  See [visit output paths](../guides/authoring-pipelines.md#visit-output-paths).
- Replacing a tracked file with an ordinary directory no longer requires
  staging the change before starting a run or validating a visit.
- `init` now reports a non-normalized output path such as
  `artifacts//{output_name}` as a configuration error (exit code 3) before
  creating a run.
- Visit outputs can no longer overlap `commands/` or other reserved run paths.
  `init` reports `unsafe-output-path` (exit code 3) for conflicts found when
  loading the pipeline. At runtime, `artifact-path-collision` (exit code 12)
  prevents command logs from overwriting an earlier visit's output.
- `RunStore.write_visit_output` and command log capture now reject symlinks
  in destination paths and files with multiple hard links. They report
  `unsafe-artifact-path` (exit code 12) and leave the linked files unchanged.
- Each validation attempt now writes separate command logs. Use the recorded
  `stdout_path` and `stderr_path` instead of constructing filenames from the
  visit and command numbers.
- Validation commands now accept repeated arguments such as `-k config -k cli`
  and pass them to the executable in the declared order.
- `init` now rejects validation commands with NUL characters in `argv` or
  timeouts above 2,147,483 seconds before creating a run (exit code 3).
- For phases with multiple successful outcomes, action packets and `status`
  now list the valid `--outcome` choices and show how to complete the
  `validate` command. The choices exclude `blocked`.
- Pending packets now provide `start_command` before exposing validation
  guidance. Emitted workflow commands include the absolute consumer root.
- After completion or while the successor is pending, including at a pause,
  `validate` rejects a conflicting phase or outcome with exit 5. Matching
  retries return the recorded boundary without changing the run.
- `init` now accepts `--help`, `-h`, `--json`, and `--quiet` as literal request
  text after `--`.
- `RunStore.mutate` now rejects invalid audit events before committing the mutation.
- `RunStore.mutate` now raises `RunCorruptionError` if a callback changes
  `run_id`. The rejected mutation leaves `run.json` and `events.jsonl` unchanged,
  so callers can resume the run with its original ID.
- Commands that take a run ID now report malformed IDs as usage errors (exit code 2).
- Runs with Unicode line or paragraph separators in event text, such as
  `block --details`, can now be read and resumed without a false corruption error.
- When `events.jsonl` lacks a final newline, the next mutation or recovery
  now writes its event on a separate line.
- If the output changes, disappears, or becomes unreadable after the artifact
  check, `validate` and new transition requests via `request-approval` now
  report `output-changed-during-validation` (exit code 6). The engine records
  the failed attempt and leaves the visit active without sealing the output
  or creating an approval request.
- If a validation command changes the request or a completed visit's output,
  the engine now reports `artifact-hash-mismatch` (exit code 12) before
  advancing the run or recording a transition approval request.
- Validation commands that change the active pipeline or a prepared skill or
  template now prevent advancement and new transition approval requests.
- If a pipeline uses `blocked` as a nonterminal outcome, `init` now reports
  `nonterminal-blocked-outcome` (exit code 3) before creating a run.
- If a phase declares only `blocked` and has no stop reason, `init` now reports
  `missing-stop-condition` (exit code 3) before creating a run. Add a reason to
  `stop_conditions` or declare another outcome.
- If a loop limit blocks an approved transition, retrying
  `approve RUN_ID PHASE --request N` with the same request number now returns
  the saved block (exit code 9) even if the blocked visit's unsealed output
  has changed or been deleted. The retry adds no revision or event.
- If the approved output or pipeline hash changes during revalidation, the
  engine now reports `stale-approval` (exit code 7) even when a command fails.
  It records the failure evidence and invalidates the grant in one revision.
  Restoring the original bytes still requires fresh approval.
- If advancement was interrupted or revalidation failed with the grant intact,
  `status` and `resume` return status (0) and point to `run RUN_ID` for retry.
  A declared stop can end the run while the grant awaits advancement.
- A stale transition approval returns the same visit to active for repair.
  `run`, `resume` and `phase` return an action packet (8) with a replacement
  request or the remaining `--reason` and `--outcome` choices. Direct validation
  cannot bypass fresh approval. Regenerate adapters for the updated instructions.
- While a granted transition awaits advancement, `request-approval` now rejects
  a different reason, details or outcome with `approval-state-changed` (exit
  code 5). Use `run RUN_ID` or repeat the exact request to resume the grant.
- `RunStore.transition_visit` now rejects attempts to advance a visit awaiting
  approval without its matching granted transition record (exit code 5).
- `run` and `phase` can no longer restart blocked or completed runs.
  `RunStore` rejects attempts to replace an unfinished visit, skip a pause,
  or reopen a terminal run. See the [visit lifecycle](contracts.md#durable-operations-and-visit-preparation).
- A shorter run of backticks or tildes inside a Markdown code fence now stays
  inside the block. If a required heading appears only there, `validate` reports
  `invalid-markdown-headings` (exit code 6) and leaves the visit active.
- Markdown validation now distinguishes `# C#` from `# C`. A heading such as
  `# Result ##` still satisfies a required `Result` heading.
- If an artifact validator schema uses a `type` array or sets a keyword to
  `null`, `init` now reports `unsupported-json-schema` (exit code 3) and
  identifies the offending keyword before creating a run.
- JSON artifact `enum` checks now distinguish booleans from numbers inside
  arrays and objects. Equivalent numbers such as `1` and `1.0` now match at
  every level.
- PyPI and TestPyPI link to the notes for each new version. After PyPI
  verification passes, the same notes appear in GitHub Releases.
- JSON help and error responses now include `schema_version` and `kind`.
  Strict JSON parsers can read diagnostics for non-finite timeout values.
- Runs can start in repositories with checked-out Git submodules. Mutation
  checks report changes inside a submodule at its path in the parent repository.

## Upgrade notes

Run `specromancy adapters generate` after upgrading to refresh the harness
wrappers and launch skills. Existing runs need no migration.

The JSON `action` and `status` objects now use schema version 3. The response
envelope remains at version 1. For a pending visit, execute
`action.start_command` before editing and use the returned active packet.
Check `required_input` before executing `action.final_validation_command`
or `status.next_command`. When a choice is required, the command field is
null. Start with `required_input.command_prefix` and append each flag in
`required_input.choices` followed by one of its listed values.
See [command guidance](contracts.md#command-guidance).

Python callers of `RunStore.transition_visit` must remove the `transition_target`
argument. Pass `outcome` and the store will use the target declared by the phase.
An undeclared outcome now raises `RunStoreError` with `undeclared-outcome`.

If your pipeline writes visit outputs to a reserved path, choose a unique
path such as `artifacts/{visit:03}-{phase}.md` and start a new run.
Use regular files for outputs and command logs, with no symlinks in their
paths inside the run directory.

If a `blocked` transition should lead to another phase, rename the outcome
and keep its `target`. For a terminal `blocked` transition, include `blocked`
in `terminal_outcomes` and omit the `target`.

If a validation command generates or formats the output, move that work into
the phase procedure before running `specromancy validate` or requesting
transition approval. Validation commands should leave the request and all
visit outputs unchanged.

If Unicode separators made a run unreadable, upgrade the engine and retry
`specromancy status RUN_ID` with the original event log.
