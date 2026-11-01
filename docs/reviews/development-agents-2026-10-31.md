# Development-agent discovery — 2026-10-31

Scope: branch `feat/planning-and-project-evolution`, based on `7d09d225`, with
the uncommitted repository catalogue and fifteen `.codex/agents/*.toml` adapters.
No commit, publication, global configuration change or skill installation was
part of this check.

The adapters use the standalone format documented by the
[official Codex subagent guide](https://learn.chatgpt.com/docs/agent-configuration/subagents):
`name`, `description` and `developer_instructions`. Model, permissions, provider
and MCP settings are omitted so they inherit the invoking session's settings.
TOML parsing, unique names and catalogue-anchor checks passed for all fifteen.

A fresh Codex CLI 0.166.0 session in this checkout exposed all fifteen
`tuxedo_*` types through `spawn_agent`. The initial `--ephemeral` exercise
discovered the types, but child creation failed with the client's
`no rollout found` error. This did not establish invocation behavior.

The fresh ordinary-session retry exposed the fifteen types and invoked
`tuxedo_qa` once. The child returned `PROFILE_DISCOVERY_OK`, identified
`docs/development-agents.md#qa`, and reported reading only `AGENTS.md`,
`CONTRIBUTING.md` and the catalogue. Its task allowed only that read-only
discovery check: no source edits, shell commands, application access or external
writes. The parent captured the tool transcript and response under ignored
`.local/reviews/2026-10-31-evolution/profile-discovery-persistent.jsonl` and
`profile-discovery-persistent.md`.

This establishes fresh discovery of fifteen adapters and one role's successful
selection/source reading. It does not establish fifteen complete work sessions,
financial correctness of agent-produced patches, or support in other Codex
versions and development tools. Actual assignments still need explicit file
ownership, domain validation and review under the canonical catalogue.
