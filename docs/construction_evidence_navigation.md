# Public construction inputs and source navigation

This is a delivery interface, not a candidate generator, acceptance rule, or
solver permission. It applies equally with Skill on and off. The existing
[construction return contract](construction_proposal_api.md) remains unchanged.

## What the initial construction briefing provides

`delivery_profile: initial-construction-progressive-v2` supplies an
`authoring_inputs` index pointing to the owner's existing context:

| Authoring question | Context pointer |
|---|---|
| What may the proposal return? | `/proposal_contract` |
| Which file IDs and content-size limit apply? | `/construction_policy` |
| Which roles, assets, phases and check parameters are frozen? | `/construction_view` |
| Which versioned operations must be source-bound? | `/capability_contract` |
| Which exact arguments will the owner pass? | `/construction_policy/plan/stages` |

These are navigation pointers, not pre-filled mapping/capability declarations.
The owner still provides commands; the Agent still authors the permitted files
and bindings. The complete context is available through bounded JSON-pointer
reads, except for dense numeric buffers already excluded by the existing
model-context policy. Public summaries never become physical verification evidence.

The initial packet retains the projected check parameters and mandatory flags,
stage commands, roles, assets, required operations and feedback. Duplicated source
catalog metadata and execution-accounting/provenance details are deferred with
explicit pointers; the retained context and execution authority are not edited.

`file_delivery` identifies complete, partial, unavailable or undelivered planned
file excerpts. `source_entrypoint` records the selected catalog path, delivered
line ranges and `next_line`. A large entrypoint uses the remaining packet space
for a partial excerpt instead of being entirely omitted. Only actual emitted
lines enter the delivery cache; trial pages prepared while finding a fitting
window do not. No source entrypoint is guaranteed to fit every task's packet.
The first authorized source is a navigation entry, not a claim that it is the
true main function of every repository.

## Read a function/class index before opening a whole Python file

Call `read_evidence` with an authorized catalog path:

```json
{"requests":[{"kind":"symbols","path":"<catalogued Python path>","start":0,"count":20}]}
```

The response carries the canonical path and source SHA256, plus symbols with
`name`, `kind`, `start_line`, `window_end_line`. Pagination uses zero-based
`start` and `next_start`. These are conservative source windows, not exact AST
end positions or proof of behavior. Conditional definitions may require ordinary
line reads. Indexing parses text without importing or executing the repository.

After locating the relevant function, use `kind:file` with its one-based line
window. Each page still has at most 300 lines and obeys the existing byte limits.
Follow `next_line` for longer functions. The index does not mark source lines as
already delivered, nor replace reading the field consumer and activation path.

Aliases resolve only to an existing owner-authorized snapshot. Hash changes,
unapproved paths and ambiguous aliases are rejected. Original and
repository-relative citation paths remain in the catalog; each excerpt retains
its canonical path, hash and exact line numbers. Do not cite a delivery path
as if it were an original repository path.

Python syntax unsupported by the controller's parser and non-Python files
explicitly fall back to existing bounded line reads. This version does not
provide C++ symbol analysis or semantic code understanding.

## How delivery is evaluated

The offline profiling tool can replay acknowledged recorded requests. It checks
source identities and compares the union of exact delivered source lines,
including the initial packet. A smaller response is not an efficiency result
if it omitted previously delivered evidence. Packet plus response bytes must
be reported together; neither is a measurement of repeated model-input tokens.

Offline navigation/replay, synthetic protocol tests, source-bound declarations
and native simulation are separate evidence levels. A real autonomous trial
is still required to establish adoption, token cost and successful construction.
