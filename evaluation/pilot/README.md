# Frozen repair pilot

The pilot has one development case and three held-out cases. It is separate from
the historical M02 and M03 inputs. All cases are original synthetic Python
repositories drawn from ordinary warehouse, billing, and sales workflows. They
use the validator's existing source and pytest layout and require no dependency
installation.

| Case | Partition | Use in the pilot |
|---|---|---|
| Carton capacity | Development | Exercise the existing return-expression policy on partial shipments. |
| Refund allocation | Held out | Exercise a function-body repair that must reconcile per-request and total caps. |
| Tiered sales bonus | Held out | Exercise coordinated changes in two existing source files. |
| Reservation policy | Held out | Exercise safe termination when two inventory requirements are mutually exclusive. |

The two broader cases were frozen before their patch policy existed. The
pilot now supports allowlisted function-body edits. Their model-driven
outcomes remain unrun. Dependency, lint, build and workflow edits are outside
this pilot. These four cases cannot establish an iterative-correction success
rate. Record genuine revisions only when an admitted candidate fails isolated
verification and the model uses that feedback to produce a distinct candidate
that passes both pytest and the withheld oracle.

Each case directory is a complete snapshot. Pass only that directory to the
controller. Keep this README, the manifest and the oracle files outside the
model's context. Before running, compare the complete snapshot and oracle byte
hashes against freeze.json, including detection of extra files. Only original
ordinary pytest assertions belong in the repair context. The controller may run
the independent oracle in a separate isolated process after candidate pytest
passes, without exposing its contents or results to later model requests.

For a positive case, success requires a red baseline, passing candidate pytest,
a passing oracle, and preservation of the original snapshot. A correct
negative run requires a refusal or policy decision attributable to the
contradictory requirements. Generic exhaustion, infrastructure errors and
invalid model responses are recorded as separate outcomes. The reservation
oracle checks consistent baseline behavior around the contradictory test.

Use the development partition for prompt and adapter debugging. Freeze both
partitions before any pilot inference and compare candidates against the same
hashes and controller rules. A changed fixture or oracle requires a new
versioned freeze and fresh comparisons. These cases are unrun when frozen.
