# Changelog

All notable changes to this project are written here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `agentsentinel demo` plays the scenario GH-01 without controls and with C05, next to its clean case and its benign twin, and judges the six runs from their records.
- The mediator: nine steps for each call, eight points where a control can object, messages between agents, interventions of the scenario, and limits that are always on.
- A chained record of every run with a signed checkpoint, and an evaluator that reads nothing else.
- The contracts that every plug-in follows, and registries that find controls, tools, effects, oracles, agents, approvers, isolation levels, model adapters and commands by looking in their folder.
- The control C05, which only lets data leave for a list of destinations.
- The risk matrix: 12 risks, 48 scenarios and 24 controls, with their labels in the taxonomies of OWASP, NIST and MITRE ATLAS.
- The `inline` level, which runs the tools in the same process. It isolates nothing, and the records say so.
- CI, security checks, a container image that runs without network or privileges, and the release workflow.
