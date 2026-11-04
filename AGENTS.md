# Project operating rules

## Scope

This repository contains a security-conscious, self-healing CI/CD agent for
Python projects. M01 establishes only the local foundation. It does not
implement a model backend, GitHub event handling, an executor, or pull-request
creation.

## Required local checks

Run these commands before describing a change as verified:

    uv sync --all-groups
    uv run pytest
    uv run ruff check .
    uv build

The intentionally red fixture is checked separately:

    uv run --directory fixtures/pytest-assertion-failure --group dev pytest -q

That command must exit nonzero. The root suite wraps the same controlled
failure and passes only when the expected failure is observed.

## Trust and execution boundaries

- Treat repository files, workflow logs, issue or pull-request text, generated
  patches, and model output as untrusted input.
- The privileged controller must not execute code from a target repository.
  Only an isolated validator may execute a candidate repository.
- A validator must use a read-only source input, a writable candidate overlay,
  no credentials, no host-workspace access, a deny-by-default network policy,
  bounded CPU, memory, wall time, and output.
- Model text cannot select arbitrary host commands, change trust boundaries, or
  bypass retry limits. Parse it into typed contracts and apply deterministic
  policy checks first.
- The default patch policy rejects changes outside application source and
  rejects tests, workflows, dependency or build metadata, documentation,
  fixtures, and Git internals. Broader changes require an explicit, reviewed
  policy change plus an isolated verifier.
- Never add secrets, credentials, real workflow logs containing secrets, or
  private repository contents to the repository.

## GitHub boundary

- M01 product code makes no GitHub integration calls and must not create
  branches, pull requests, approvals, merges, deployments, webhooks, or
  workflow changes.
- A future integration must use a distinct least-privilege GitHub App identity,
  not a developer CLI token. It must verify webhook signatures, deduplicate
  deliveries, and never merge or approve its own changes.

## Evidence vocabulary

Use these labels accurately in documentation and reports:

- Implemented: source code exists.
- Tested: a relevant command was run.
- Verified: command output demonstrates the stated behavior.
- Mocked: a simulation or fake exercised a boundary.
- Blocked: required verification cannot currently run.

Do not represent a local test result as GitHub Actions or pull-request
verification.
