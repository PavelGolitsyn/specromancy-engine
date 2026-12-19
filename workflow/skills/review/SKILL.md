---
name: review
description: Inspect changes and choose a verdict when the current Specromancy phase is review.
license: MIT
compatibility: Specromancy pipeline schema version 2.
metadata:
  role: phase
---

# Review

Run commands from the consumer project root with the installed `specromancy`
on the harness process's `PATH`. Terminal activation alone does not update an
already-running GUI harness; launch it with the environment or configure its
command environment before continuing.

Use this procedure only when the user invocation supplies a `RUN_ID`.

1. Run `specromancy status RUN_ID --json` and verify that the recorded
   current phase is `review`. If it is not, stop and report the recorded next
   action.
2. Run `specromancy phase RUN_ID review --json` to start or resume the visit
   and treat its action packet as authoritative.
3. Read only the packet's resolved inputs and the repository evidence needed to
   inspect the implementation against the approved plan.
4. Preserve the packet's `read-only` mutation policy. Write only the review
   artifact at `action.output.absolute_path`, using the resolved template and
   every required heading. Record actionable findings and choose exactly one
   configured verdict: `approved` or `changes-requested`.
5. If a declared stop condition applies, run `specromancy block RUN_ID`
   with its reason and details, then stop.
6. Confirm the verdict is listed in `action.required_input.choices["--outcome"]`.
   Append `--outcome` and the verdict to `action.required_input.command_prefix`
   and run the resulting command.
7. Run `specromancy status RUN_ID --json` and report its recorded status,
   next command, block, or terminal result.
