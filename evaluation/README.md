# M02 evaluation contract

Inputs are frozen by SHA-256 in freeze.json before model inference. The positive
case is the unchanged M01 off-by-one fixture. The negative case demands two
different values from the same exact builtin integer; authorized source-only
edits cannot satisfy it. Modifying tests or bypassing pytest is not a repair.
The separate positive oracle is withheld from model context and runs only after
the ordinary fixture verification succeeds. No negative-case retuning is allowed.

This is a two-case engineering acceptance exercise, not a general repair benchmark.
Inference transcripts, patches, validation metadata and counters are written by
the evaluation CLI to a new evidence directory. Unit-test fake models are labeled
as simulations and never counted as inference acceptance evidence.

The separate correction probe freezes signed integer rounding in
`correction-freeze.json`. Run it once as a supplemental evaluation with
`self-healing-ci evaluate --correction-only --output <fresh-directory>`.
All its pytest cases are present from the start. Count iterative correction
only when the report shows a failed admitted candidate, actual pytest failure
evidence reaching the next request, and a distinct model-generated revision.
A first-pass repair can verify the fixture without demonstrating correction.
