# Specromancy Engine public contracts

Before v1.0.0, Specromancy supports only the current contracts and schemas.
Breaking changes may ship in any pre-1.0.0 release. Update the schema version
and fixtures when changing a stored representation incompatibly.

## Python import surface

Public imports use the `specromancy_engine` package-level exports and the
`specromancy_engine.config`, `specromancy_engine.engine`, `specromancy_engine.run_store`,
`specromancy_engine.registry`, `specromancy_engine.adapters`, and `specromancy_engine.cli` facades.
For example, use `from specromancy_engine import Engine`.
The source tree lives under `src/specromancy_engine/`; its four JSON schemas are
packaged under `specromancy_engine/schemas/` in the installed distribution.

The `_config`, `_runs`, `_engine`, `_adapters`, and `_cli` subpackages are private
implementation details, not supported import contracts. Use the public facades
for configuration records, errors, loading, execution, and run storage.

The distribution is named `specromancy-engine`, requires
Python 3.11 or newer, and has no third-party runtime dependencies. It installs
the `specromancy = specromancy_engine.cli:main` console entry point. Module
invocation is `python -m specromancy_engine`.

`project.version` in [`pyproject.toml`](../../pyproject.toml) is the single version
source. `specromancy_engine.__version__` reads it when imported from the producer's
`src/` checkout or source export, including editable installations. Other
installations read their distribution version through `importlib.metadata`.
Version lookup is independent of the working directory. A checkout's version
takes precedence over installed metadata; reinstall after a version bump to
refresh editable-install metadata. Missing installed metadata raises
`importlib.metadata.PackageNotFoundError` when no producer checkout is available.

Action packet commands and command prefixes start with `"specromancy"`.
Execute them with the installed console script on `PATH`.
Source-export users can put the checkout's `bin/` on `PATH`. Consumer-configured
validation commands execute the argv declared in their pipeline. Both argument
arrays and command tables preserve argument order and repeated values.
The loader rejects NUL characters in any `argv` entry (`invalid-command-argument`)
and requires `0 < timeout_seconds <= 2147483` (`invalid-command-timeout`).
Both errors cause `init` to exit 3 before creating a run.

## Installed resources and consumer roots

Installation supplies the engine and release templates and creates no consumer
repository files. Author repository instructions, graphs, phase skills and
their referenced resources under `workflow/`, then generate harness outputs.
The source distribution includes the [consumer example](../../examples/release-documentation/README.md).

The installed engine has no implicit pipeline or producer-checkout fallback.
CLI discovery starts at the working directory and walks upward to a `.git`
directory or worktree marker file. An explicit `--root PATH` overrides discovery,
including from an unrelated directory, and must name an existing directory.
Without a Git marker, pass `--root`; initialization additionally requires
`allow_non_git = true` in the selected graph to permit a non-Git project.
`workflow/pipelines.toml` remains mandatory and initialization requires an
explicit registered ID. Existing runs load the saved project-relative pipeline
path and ID, even if the registry now registers that ID at another path.

Each root owns its registry, graphs, skills, templates, validator schemas, and
`.specromancy/runs/`. Graph and resource resolution is scoped to that root on
each load; identical pipeline IDs in different projects do not share state.
Skills resolve from the root; templates and validator schemas resolve from the
graph's directory. Workflow sources use the containment rules below.
No installed command
requires writes to the package, the producer checkout, or home-directory
configuration. Python bytecode caching can be disabled independently with
`PYTHONDONTWRITEBYTECODE=1` when testing a read-only installation.

The four published schemas are `pipeline.schema.json` (graph),
`pipelines.schema.json` (registry), `run.schema.json` (manifest), and
`event.schema.json` (event). Read them using Python 3.11-compatible resource APIs:

```python
import json
from importlib.resources import files

schema = json.loads(
    files("specromancy_engine").joinpath("schemas", "run.schema.json")
    .read_text(encoding="utf-8")
)
```

These published JSON Schema documents describe engine formats for external
tools; the runtime's loaders and record validators enforce those contracts.
They are separate from `schema_validation.load_json_schema(path)`, which loads
a **project-owned** artifact validator using the limited subset documented
below. Published schemas use keywords outside that subset and must not be
passed to its loader as an availability check. No schema subset is expanded by
packaging. When an external tool needs a filesystem path to a package resource,
use `importlib.resources.as_file(resource)` only for the duration of its context;
never persist the temporary path in run records.

The release also ships seven UTF-8 Markdown templates under
`specromancy_engine/resources/adapters/`. These supply the repository
instruction envelope, phase discovery wrapper, orchestration procedure,
pipeline launch skill, and Claude, Copilot, and OpenCode command wrappers.
The phase wrapper points to its canonical workflow file and resolves support
references from that file's directory. The launch skill embeds the entire
orchestration procedure together with the registered pipeline ID.

Internal capture reads these templates from the installed package and identifies
each by a logical ID such as `@package/specromancy_engine/resources/adapters/launch.md`.
It preserves the exact bytes for SHA-256 hashing and captures the package
version under `@package/specromancy_engine/version`. Both identifiers are
independent of the install location. Rendering substitutes named fields once
and emits LF text with one trailing newline. Braces and dollar signs in
consumer Markdown and command arguments remain literal.

For Python embedding, use the existing public facades and explicit consumer
roots; see the [executable examples](../guides/authoring-pipelines.md#embed-the-installed-engine).

## Vocabulary

- **Pipeline:** a versioned directed graph of phases.
- **Phase:** a configured unit of agent work with declared inputs, output, mutation policy, validation, and transitions.
- **Visit:** one execution attempt of a phase. Loops may cause a phase to have multiple visits.
- **Artifact:** a file produced or consumed by a visit.
- **Outcome:** a configured result such as `validated`, `changes-requested`, or `blocked`.
- **Gate:** a mechanical condition that prevents transition, including approval.
- **Run:** one execution of a pipeline for a user request.
- **Action packet:** the fully resolved instructions emitted by the CLI for the current visit.
- **Adapter:** generated harness-native instructions or a command wrapper containing no canonical workflow logic.

## Command surface

The reserved commands are:

```text
init DESCRIPTION --pipeline ID
phase RUN_ID PHASE
<dynamic-phase> RUN_ID
validate RUN_ID [PHASE] [--outcome OUTCOME]
approve RUN_ID PHASE [--request N]
decline RUN_ID PHASE --request N
request-approval RUN_ID [--reason CODE] [--details TEXT] [--outcome OUTCOME]
block RUN_ID [--reason CODE] [--details TEXT]
status RUN_ID
resume RUN_ID
run RUN_ID
adapters generate [--check]
```

Workflow commands accept `--root PATH`, `--pipeline ID`, `--json`, and `--quiet`. Built-in commands are resolved before dynamic phase aliases; pipeline phase names must avoid reserved commands.

`--reason` may be omitted only when the current phase declares exactly one
approval reason across both lists, or one stop reason for `block`. `validate --outcome` is required when a phase has
multiple non-blocking outcomes and is rejected when there is only one.

The installed `specromancy` command, diagnostic `python -m specromancy_engine`
invocation, and optional checkout-only `bin/specromancy` launcher share the same
package entry point. Generated instructions use `specromancy`; the harness
process must inherit its environment on `PATH`. Activating a terminal does not
update an already-running GUI harness. The repository root is found by walking
upward to a `.git` directory or worktree marker. `--root` supplies an explicit
root for fixtures and non-Git directories. Action, status and approval commands
and command prefixes all start with `["specromancy", "--root", ABSOLUTE_ROOT]`.

### Adapter generation

Generation and check require the user-owned `workflow/adapters.toml`, guarded
before parsing by the same declared/resolved workflow boundary as graph inputs.
Its only keys are integer `schema_version = 1` and `harnesses`, an array of
unique supported identifiers. Missing configuration reports the supported names
and an example. Both commands are non-interactive and reject `--pipeline`.
For nonempty selection generation validates every registration. With an empty
selection it checks prior ownership and reconciles to zero generated files.
Generator version 4 writes schema 2 and carries the generator name `specromancy`.
`--check` compares expected output and ownership without writing. It reports
drift when the generated tree or manifest differs.

The Python `cli.adapter_command_metadata` facade shares explicit descriptions
with parser construction and returns the same sorted command metadata without
inspecting argparse internals. `adapters.render_adapters(root, registry, metadata)`
retains its render-only contract. `adapters.generate_adapters` still accepts
explicit metadata; when omitted, metadata is derived from that invocation's
validated graphs. Generation reuses captured source text and bytes for rendering
and source hashes, without a cross-invocation cache. Adapter constants and
`AdapterError` remain available from `specromancy_engine.adapters`.

For selected outputs, generation and rendering use a registry snapshot and capture
`workflow/instructions.md`, every registered graph, and its explicitly declared
workflow procedures and dependencies. Both facades check the registry root,
registry path, and registration locations before consuming the snapshot. A caller that
needs this guarantee from the first registry read uses
`load_adapter_registry(root)`. Earlier reads made by the caller are outside
the capture guarantee. Adapter CLI commands use that loader before parsing TOML.
Render-only validates the same locations and graph definitions, including
validator schemas. Reading artifact-template contents
for hashing and inspecting ownership or drift are generation/check operations.

Instructions and complete canonical procedures use UTF-8, LF, and one trailing
newline for adapter provenance. The manifest also hashes validated configuration,
dependency bytes, CLI metadata for command wrappers, package version, and exact
bytes of required release templates. The canonical selection input identifies
`workflow/adapters.toml` and hashes canonical JSON containing `schema_version`
and the sorted `harnesses` array. TOML comments and list order do not affect it.
For an empty selection this is the only manifest input.
A procedure-body edit can change only the manifest. Metadata and path edits can
also change phase wrapper bytes. Regenerate and check after either kind of edit.
Phase wrappers retain the validated frontmatter and load the declared procedure from the consumer root.
An action packet identifies the authoritative file. A missing file or a mismatch
stops the visit. Relative references inside the procedure use its own directory.

In generator v4 each output has one `path`, one `sha256`, and a sorted
`targets` list of its selected consumers. Each selected target lists all its required paths. Root `AGENTS.md`
serves Codex, Hermes, and OpenCode. Shared `.agents/skills` serve those three
and Copilot. Claude has its own instructions, skills, and commands. Copilot
also requires its instructions and prompts, and OpenCode its commands. Codex
and Hermes list the shared skills in `discovery_paths`. Each launch embeds the
coordination procedure with the registered pipeline ID.

Generation and check validate the previous manifest's generator identity and
ownership records. Generator 4 validates each path against the consuming targets
in its recorded selection and checks each target's path list. Unrelated
skills beside expected outputs are ignored. An existing expected file requires
valid prior ownership even when its bytes match. Regeneration restores edited
current outputs and removes stale owned outputs only while their recorded hashes
match.

## Pipeline registry and selection

`workflow/pipelines.toml` is mandatory for workflow and adapter commands:

```toml
schema_version = 1

[[pipelines]]
id = "implementation"
path = "pipelines/implementation.toml"
```

At least one registration is required. Only `schema_version` and `pipelines`
are accepted at the top level; each registration contains only `id` and `path`.
IDs use lowercase kebab-case, match the graph's ID, and are unique. Resolved
paths are unique TOML files under `workflow/pipelines/`, relative to `workflow/`.
Segments use letters, numbers, underscores or hyphens. Unsafe, escaping,
missing and duplicate paths are rejected with `INVALID_PIPELINE` diagnostics.
The registry format is published in `src/specromancy_engine/schemas/pipelines.schema.json`;
filesystem containment and cross-file identity are additionally validated by
the loader. Each immutable `PipelineRegistration` contains the ID, resolved
`path`, and registry-relative `declared_path`. `load_registry(root).load(id)`
validates the selected graph and `load_all()` validates every registration.
`load_pipeline(path, root)` remains a low-level explicit-path API with no default.

Initialization requires `--pipeline ID`, even for a single registration. Paths
and unknown IDs cannot initialize a run. Existing-run commands select the graph
from validated persisted provenance; an optional ID must match the run. Paths
are not accepted as selectors. Packets omit the selector in their validation command.
Pipeline edits still enforce provenance and approval invalidation. Removing a
registration disables initialization but retains existing-run access while the
original files exist. Registry ordering and unrelated graph edits do not alter
another pipeline's run. Every workflow command requires a valid registry;
help remains available without one.

### Workflow-owned procedures (pipeline schema 2)

Each phase declares `skill_source = "workflow/skills/compose/SKILL.md"` alongside
`skill = "compose"`. The identifier remains lowercase kebab-case. The source
is a repository-relative POSIX file path with no parent segments. The parser
normalizes redundant separators and current-directory segments, stores this
declared path as `PhaseConfig.skill_source`, and includes it in canonical JSON.
`PhaseConfig.skill_path` holds the resolved regular file. Both the declared
location and the symlink target of each procedure, output template, and validator
must be inside a non-symlinked `workflow/` directory. Templates and validators
retain their graph-relative bases, including safe `../templates/` references.

Each skill has portable UTF-8 frontmatter with a matching `name` and a
nonempty `description`. See [authoring pipelines](../guides/authoring-pipelines.md#skills-and-templates)
for the supported fields. Each identifier binds to one normalized declaration
and one resolved file. A file can serve multiple phases under the same identifier.
Runtime validation checks the selected graph. The guarded adapter preparation
path checks bindings across the registry and requires explicit sources in every phase.
`registry.load_adapter_registry(root)` validates source locations before parsing
the registry. Its `load_adapter_pipelines(root)` method rechecks the supplied
registry and registration paths before loading graphs and reuses the parsed registry.

Prepared visits seal the raw bytes at the resolved procedure path and return
that path and digest in `action.skill`. A missing declared source is an error,
even when a same-named discovery file exists. A retained Python configuration
rechecks its resource locations before run operations. If a descendant symlink
in the same graph comes to identify a different workflow file for a prepared
procedure or template, continuation with the reloaded graph reports
`provenance-path-mismatch` before reading the old recorded location.

## Filesystem ownership

The CLI may create or replace files only in:

- `.specromancy/runs/<run-id>/`;
- generated adapter paths recorded in `adapters/manifest.json`;
- explicit temporary files adjacent to a manifest during atomic replacement.

The CLI never deletes, resets, stages, or commits repository work. Cleanup is limited to generated paths owned by the previous adapter manifest.

`adapters/manifest.json` is the schema-versioned ownership boundary. It records
the generator version and regeneration command, canonical source records and
aggregate hash, every generated adapter path and content hash, and generated or
native mode for every selected harness. Native Codex and Hermes targets
record shared skill `discovery_paths`. Each generated file has a single
ownership record listing all selected consuming targets. The manifest omits its own hash to
avoid self-reference and contains no timestamps or absolute paths.

Generation preflights ownership conflicts before writing, rechecks stale owned
file hashes before removal, replaces each output atomically, and writes the
manifest last. An interruption between replacements can leave some new outputs
alongside the previous manifest. Preserve any user edits and resolve unowned
collisions before retrying. Check mode validates previous ownership, compares
expected bytes, and creates no temporary output files. Both modes ignore foreign
files exclusive to unselected harnesses, including names in reserved command
directories. Previously owned files that lose their last consumer remain subject
to stale-file checks. Resolve modified stale files before retrying.
Selection and generation preserve pipeline and skill identities and do not write
run records, approvals, or visit artifacts. Repository mutation checks still see
edits to configuration and generated paths under the active visit's baseline.

## Configuration and state handling

Run and event schema versions are independent of the package version. Keep
`.specromancy/` at its existing location. Never rewrite `run.json`, `events.jsonl`,
artifact hashes, or completed outputs to bypass validation or force compatibility.
Status inspection can recover an interrupted commit and append a recovery event;
it is not guaranteed to leave every run byte-identical.

Graph and artifact drift can invalidate approval. Prepared skill/template drift
produces provenance warnings and prevents continuation. Editing an approved output
before advancement marks the approval stale and requires a fresh decision.
Finish active runs before changing their graph or consumed resources, or retain
the exact resources recorded by those runs. There is no automatic active-run
conversion; initialize a new run when adopting changed configuration.

Configuration and adapter changes are separate from installing the engine.
Preserve project instructions and the adapter manifest, and follow the ownership
rules when regenerating.

## Run persistence

Run IDs use a UTC timestamp and eight lowercase hexadecimal characters, for
example `20260922T142501Z-a1b2c3d4`. Only IDs matching that form may be used to
address `.specromancy/runs/`. A run's ID is immutable. The store rejects any
proposed manifest whose `run_id` differs from the locked run directory's name.

Run and event records use schema version 1. `RunStore` returns defensively copied
dictionaries; record annotations neither construct defaults nor validate
external data. Generation accepts injected clocks and zero-argument or sized
random sources, and timestamp formatting remains UTC with microseconds and `Z`.

Versions, revisions, sequence numbers, visit numbers and attempt counts must
be positive integers when present. Booleans cannot select a visit or stand in
for an integer in either record. The store rejects malformed records before
committing a change or appending a recovery event.

`run.json` is the validated current snapshot. The store validates and encodes
the proposed audit event before replacing the snapshot. If validation or encoding fails,
a consistent run retains its previous manifest and event log. Each successful
mutation increments the `revision`, atomically replaces the file, and appends an
`events.jsonl` record containing the revision and canonical manifest hash.
If interruption occurs after replacement but before the event append, the
next load appends a `recovery` event. If the last valid record lacks a final
newline, the next append supplies it before writing the new event.
A malformed manifest, a malformed event, a non-contiguous
event sequence, or any other manifest/event disagreement is corrupt state and
is not repaired heuristically.

### Malformed persisted statuses

Run and visit statuses must be recognized strings. Invalid JSON status values,
including arrays and objects, raise `RunCorruptionError` with exit code 12 and
details `{"error_code": "corrupt-run", "run_id": "<run-id>"}`. The messages are
`manifest status is invalid` and `visit identity or status is invalid`,
respectively, subject to earlier validation failures. Manifest validation occurs
before event reconciliation: malformed statuses leave `run.json` and
`events.jsonl` unchanged even when the log is one revision behind.

### Durable operations and visit preparation

The internal `run_persistence` component owns serialization, reconciliation,
and commits. `RunStore` retains repository/run path ownership checks and artifact
verification, and collects evidence for the pure internal `visit_transitions`
decisions. Those decisions return copied state and event payloads (or an explicit
no-op); they do not read files or clocks, assign revisions, or acquire locks.
One lock spans manifest/event loading, the
change, validation, replacement, and append; internal commit helpers do not
reacquire it. Idempotent activation, transition, and resume returns do not add
a revision or event. The general `mutate` API always commits, even if its callback
leaves the record unchanged.

Visit preparation resolves symbolic inputs and hashes skill/template provenance
immediately, including for a pending successor at a paused edge. Activation
records the start timestamp and mutation baseline without refreshing those
records. Resume releases a paused checkpoint while leaving the successor pending.

After completion or while a successor is pending (including a pause),
`Engine.validate` checks any supplied phase and outcome against the last
completed visit. A phase mismatch raises `unexpected-phase` and an outcome
mismatch raises `visit-already-completed` (exit 5). Matching or omitted
arguments return the current boundary. Neither case reruns validators,
commits a transition or releases a checkpoint.

`RunStore.transition_visit(run_id, pipeline, visit_number, outcome=...)` resolves
the target, pause behavior, and traversal limit from the visit's configured
transition. An undeclared outcome raises `RunStoreError` with `undeclared-outcome`
(exit code 5) before sealing the output or committing a transition. A successful
transition seals the output and prepares the successor or completes the run in
one commit. A reached limit blocks the visit without sealing its output or
creating a successor. Retrying the same outcome skips the commit when the
recorded target also matches the graph.

For a visit in `awaiting-approval`, pass the granted transition record as
`approval`. Under the run lock, the store checks it against the persisted grant
for the current visit and selected outcome, even when `expected_revision` is
omitted. A missing grant argument raises `RunStoreError` with
`transition-approval-required`. A pending, action, or mismatched record raises
`EngineError` with `approval-state-changed`. Both conflicts return exit code 5
without committing a revision or event. Use `Engine.run(run_id)` to revalidate
and resume an interrupted grant.

The low-level `prepare_visit`, `start_visit`, `block`, and `complete` methods
are available only between visits, immediately after `create` or after
`complete_visit` seals the current active visit without advancing the run.
Use `Engine.block` for a declared stop on an active visit or a granted
transition awaiting advancement.

Only the current visit can be activated, sealed, or advanced. Activation
requires an `awaiting-agent` run with a pending visit. Repeating activation
on the current active visit returns it unchanged. A paused run must first
resume. A blocked or completed run cannot change status, even through
`mutate`. Rejected lifecycle changes leave the revision and event log intact.

`load(recover=False)` and `read_events(recover=False)` check consistency
without appending recovery events. They raise `RunCorruptionError` with
`details["recoverable"]` set to `True` only when the records are valid and
the manifest is exactly one revision ahead of the event log. Both modes
reject other disagreements without changing either file.

`load(verify_artifacts=False)` skips artifact verification independently and
still permits recovery by default. Normal loads, including those invoked by
`status`, may append the allowed recovery event; recovery precedes artifact
verification, so an artifact error may be reported after that append.

Creation first makes the run directory and request artifact, then commits
revision 1. Engine initialization prepares its first visit in a separate commit.
Interruption can therefore leave a directory/request without a manifest or a
created run without a visit. These operations are not one transaction, and the
store does not automatically clean up partially initialized runs.

Each run uses an exclusive `.lock` file containing the owner PID and acquisition
time. Locks are never expired based on age alone. After verifying that its owner
is no longer running, a stale lock must be removed manually.

Artifact paths in manifests are normalized relative paths. Visit outputs must
respect the [reserved run paths](../guides/authoring-pipelines.md#visit-output-paths).
The loader checks the visit 1 rendering for each phase. Components must be
NUL-free and at most 255 UTF-8 bytes. When the repository filesystem reports
a finite `PC_PATH_MAX`, the encoded absolute output path must be shorter than
that limit to leave room for the terminating NUL. The same check applies to
each rendered visit path at runtime. Fixed output paths cannot coincide
or contain one another on a directed route, ignoring case. A phase on a
cycle can use a fixed path only with `max_visits = 1`. The loader reports
`unsafe-output-path` (exit 3) before run creation.

The store checks the actual output against earlier visits and the filesystem
when preparing each visit. It also checks the successor path under the run
lock before recording a transition request or grant, unless the outcome ends
the run or a limit prevents the successor. A collision raises
`artifact-path-collision` (exit 12) without committing the operation.
The engine rechecks saved output paths against reserved paths before
running validation commands.

`RunStore.write_visit_output` and command log capture reject symlinks anywhere
below the run directory along the destination path. Existing destinations
must be regular files with a single hard link. Unsafe destinations raise
`unsafe-artifact-path` (exit 12) without replacing the link or changing its
target. The engine checks both log paths before each command and rechecks
each file when writing it. Each file is written atomically.

The engine resolves symbolic inputs to literal paths and SHA-256 hashes once,
when a visit is prepared or created active by `start_visit`. Activating a
pending visit does not resolve them again. Request artifacts and completed
visit outputs are immutable. The engine reports hash drift as corrupt state
and leaves both the file and its record unchanged.

## Exit codes and output

| Code | Name | Meaning |
| ---: | --- | --- |
| 0 | `SUCCESS` | Command completed successfully |
| 2 | `USAGE_ERROR` | CLI usage error |
| 3 | `INVALID_PIPELINE` | Invalid pipeline configuration |
| 4 | `NOT_FOUND` | Run or artifact not found |
| 5 | `ILLEGAL_TRANSITION` | Illegal state transition |
| 6 | `VALIDATION_FAILED` | Validation failed |
| 7 | `APPROVAL_REQUIRED` | Approval required |
| 8 | `AGENT_ACTION_REQUIRED` | Agent action required |
| 9 | `RUN_BLOCKED` | Run blocked or stopped |
| 10 | `LOCK_HELD` | Concurrent run lock held |
| 11 | `ADAPTER_DRIFT` | Adapter drift detected |
| 12 | `INTERNAL_ERROR` | Internal or corrupt-state error |
| 13 | `RUN_PAUSED` | Run paused at a configured checkpoint |

Successful and actionable responses use stdout. Other errors use stderr.
With `--json`, every response is one JSON object with `schema_version`,
`kind`, `code`, and `message`. Help uses kind `help`. Errors use kind
`error` and may include `details`. Non-finite numbers in diagnostics are
represented by the strings `"inf"`, `"-inf"`, and `"nan"`.

A phase action includes `action`. An approval request includes `approval` and
`status`. Paused, read-only, and terminal workflow responses include `status`.

The nested `action` and `status` objects both use schema version 3. An
action packet contains stable keys for `run_id`,
`visit_id`, `visit_attempt`, `visit_status`, `start_command`, `phase`, `skill`, `inputs`,
`output`, `template`, `mutation`, `completion_criteria`, `validation`,
`action_approval_conditions`, `transition_approval_conditions`, `action_decisions`,
`stop_conditions`, `outcomes`, `required_input`, and
`final_validation_command`. Literal artifact records retain repository- or
run-relative paths and add `absolute_path` for direct harness use.

### Command guidance

For a pending visit, `action.start_command` supplies the same `phase` command
as `status.next_command`. Both `action.final_validation_command` and
`action.required_input` are null. Run the start command before editing and
use the returned active packet, where `start_command` is null.

When a decision is needed, `action.final_validation_command` or
`status.next_command` is null and the corresponding `required_input` object
supplies `kind`, `cause`, `command_prefix` and `choices`. To complete the argv,
append each flag in `choices` and one of its listed values to `command_prefix`.
Otherwise `required_input` is null.

| Decision | `kind` | `cause` | Choices |
| --- | --- | --- | --- |
| Branching validation | `validation` | `outcome-required` | `--outcome` |
| Replacement transition request | `transition-approval` | `stale-approval` | `--reason`, `--outcome`, or both |

Active validation choices follow declaration order and exclude `blocked`. A single
successful outcome yields a complete command without `--outcome`. With no
successful outcome there is no validation command.

After a stale transition, `run`, `resume` and `phase` return the active action
packet (8). Its completion command invokes `request-approval`. Status gives
the same choices or directs the agent to `phase` to review action decisions.
A replacement decision includes the one-based `previous_request`.
Only transition reasons are eligible. If a single transition reason shares
a phase with action reasons, the command includes that reason. Pipeline
drift suppresses validation and replacement guidance until the original
graph is restored.

## Validation and safety

Pipelines require a real Git worktree by default. A pipeline intended for a
non-Git fixture or repository must explicitly set `allow_non_git = true`.
Repository snapshots include every tracked and non-ignored untracked path and
record file content, mode, and symlink target without following symlinks.
`.git/` and CLI-owned `.specromancy/` storage are excluded.
When an ordinary directory replaces a tracked file, snapshots treat the
file as absent and capture visible descendants individually, even before staging.

A tracked submodule is one path for mutation checks and allowlists. Its
snapshot covers the checked-out commit, branch, index, and visible file
contents, including nested submodules. A read-only visit can start with a
dirty submodule and detects subsequent edits at the submodule path. Empty
or absent checkouts can stay uninitialized. A populated directory that Git
cannot identify as its own worktree produces `git-snapshot-failed`.

Markdown validators count headings outside fenced code blocks. A closing
fence must use the same marker as the opener and be at least as long.
In ATX headings, trailing hashes count as closing markers only after a space
or tab. Both `# C#` and `# C# ##` count as `C#`.
Each configured heading is required exactly once by default.
`heading_occurrence = "at-least-once"` relaxes duplicate handling. JSON
validators may reference a schema file and support only `type`, `required`,
`properties`, `items`, `enum`, `pattern`, and `additionalProperties`.
All keywords are optional. A declared `type` must be a single JSON type name,
such as `"integer"` or `"null"`. A declared `required` must be an array of
unique, non-empty strings. Unsupported keywords and invalid keyword values,
including an explicit JSON null for any keyword, make the pipeline invalid
at load time (`unsupported-json-schema`, exit 3).

`enum` compares JSON values recursively. Booleans are distinct from numbers,
and numerically equal values such as `1` and `1.0` match. Array order matters.
Object key order does not.

Validation commands are trusted repository configuration and execute from the
repository root with the user's permissions. They are argument arrays, never
shell strings. Full stdout and stderr remain in ignored run storage; manifests
contain byte-limited summaries with values from secret-like environment
variables redacted. The environment itself is never persisted.

Each validation attempt writes fresh log files under `commands/`. Use the
run-relative `stdout_path` and `stderr_path` in each command result to find
them. Retries and overlapping attempts preserve earlier logs. Interrupted or
superseded attempts can leave files that the current manifest does not reference.

Validation checks the output artifact first, runs commands sequentially, and
then checks the repository mutation policy. A required command failure stops
the command sequence; an optional failure does not. Mutation enforcement still
runs after command execution and its failure takes precedence over a required
command failure. An expected validation failure records one attempt with the
available artifact, command, and mutation evidence before returning its error;
the visit remains retriable.

Finish generating or formatting the output before validation. The artifact
check hashes the same bytes it inspects. Before sealing, the store compares
the current output hash under the run lock with the passing check's hash.
The same comparison applies before recording a new transition request.
Changed, missing, or unreadable output fails with
`output-changed-during-validation` (6), leaving the visit unsealed and creating
no request or successor. A mismatch with a transition approval still takes precedence
and invalidates the approval. Low-level completion enforces the same comparison
when supplied with a passing artifact check for the output.

After validation commands run, the engine rechecks the following inputs under
the run lock before sealing the output or recording a transition approval request.
These checks apply even when the phase permits repository writes.

- The request and every completed output must still match their recorded
  hashes, including artifacts unused by the successor (`artifact-hash-mismatch`, 12).
- The recorded graph must load and retain its canonical identity
  (`pipeline-hash-mismatch`, 3). TOML comments do not affect that identity.
- Every prepared skill and template must still resolve to its recorded path.
  Changed content at that path raises `provenance-hash-mismatch` (12).

Drift prevents advancement. During grant revalidation, a changed pipeline
hash or approved output invalidates the grant (`stale-approval`, 7). Other
input mismatches retain the grant for retry after restoring the original files.

## Approval consistency

The ordered `approvals` array gives each request a one-based number. Every
record stores `kind` as `action` or `transition`. Both kinds bind the run, visit, phase, pipeline hash, reason,
exact details, and request timestamp. A transition also binds the validated
artifact hash and outcome. A visit can have one pending request across both kinds.

Action requests require nonblank details and preserve the visit's original
mutation baseline and completion evidence. Request and grant check sealed
inputs, procedure provenance, and mutation policy. They can run before the
output exists. Grant and decline record the user's decision and restore the
same visit to active in one revision. Action events carry `payload.request_number`
for `approval-requested`, `approval-granted`, `approval-declined`, and
`approval-invalidated`. A pending action with a changed graph becomes stale
and returns the visit to active. Restoring the graph permits a fresh request.

Under the run lock, a pending request takes priority over a replay. An exact
pending request returns exit 7. A different request or a decision aimed at
another record conflicts (5). On the active visit, an exact decided action or
matching decision returns the recorded result (8). An opposite decision
conflicts. Replays and conflicts leave the revision and event log intact.

Transition approval and advancement remain separate durable operations.
After an interruption, only a granted transition can resume advancement.
If revalidation fails, the store rechecks the grant under the run lock.
An output or pipeline hash mismatch takes precedence over the validation error.
One `approval-invalidated` event records the mismatches and the validation
`error_code`. The same revision saves the attempt's evidence on the visit.
Restoring the original bytes still requires fresh approval.

If the binding still matches, the failure records a `validation-failed` event
and retains the grant. While it awaits advancement, `status` and `resume`
return status (0) with
`specromancy run RUN_ID` as the next command. It retries validation before
following the approved outcome.
`request-approval` can also resume the grant if the resolved reason, exact
details and selected outcome match. A conflicting request returns
`approval-state-changed` (5) without running validation or changing the grant,
revision or event log.
A matching continuation of a completed transition leaves the successor untouched.
If a loop limit blocked the approved transition, retrying its exact request
number returns the saved block (exit 9) without adding a revision or event.
Replay does not read the blocked visit's unsealed output, which may have
changed or been removed.

A declared stop is also legal while a transition grant awaits advancement.
It checks the observed revision and visit state under lock, preserves the
decision history and records a terminal block without sealing the output.
Pending requests of either kind prevent a stop.

Validation commands execute outside the lock. A validation result, transition
request, or block observed on an active visit may commit only at the observed
revision with the same active visit. This also excludes observations from before
an intervening action grant or decline. A failed validation that commits first
leaves the visit eligible for an action request.

A stale observation invalidates only its exact eligible pending or granted
request, adding one `approval-invalidated` revision/event before returning
`stale-approval` (7). Mismatch labels remain ordered: `artifact`, then `pipeline`.
An in-flight duplicate invalidation of that same request returns `stale-approval`
without another event, provided no replacement or visit change has occurred.

Invalidation restores the same visit to `active` in that commit, preserving
its output path and mutation baseline. When its latest transition request
is stale, the agent can repair the output and request action permission.
Only a fresh transition grant can advance the visit. `Engine.validate`,
`RunStore.complete_visit` and an unapproved `RunStore.transition_visit` reject
direct completion with `transition-approval-required` (5).

An overtaken decision whose request is absent, replaced, ambiguous, missing
identity fields, associated with the wrong run/visit, or completed with a different
outcome/target fails with `EngineError`, `ILLEGAL_TRANSITION` (5), diagnostic
`approval-state-changed`, and message `approval state changed before the command
could be applied`. Details contain `error_code`, `run_id`, observed `phase`, and
observed `visit_number`. The conflict creates no revision/event and preserves the
winner.

Lock contention still returns `LOCK_HELD` (10) without implicit retries. General
`RunStore.mutate` still commits an unchanged callback; only explicit decision
no-ops skip commits. Approval decisions use the existing persistence protocol:
interruption after manifest replacement but before event append is repaired on
load with one `recovery` event at the same revision, without synthesizing the
missing approval event.
External artifact edits are not made atomic with validation by this lock.

The [integration evidence](../implementation-history/refactoring/15-follow-on-integration.md#intentional-behavior-corrections)
maps approval overlap outcomes and malformed-status diagnostics to their tests.
