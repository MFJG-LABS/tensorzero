# Security Policy

## MFJG-LABS fork

This repository is the MFJG-LABS fork of TensorZero. Upstream TensorZero is archived at `2026.6.0`, so this fork owns vulnerability assessment and patching for its qualified gateway images. See [`ci/mfjg/README.md`](https://github.com/MFJG-LABS/tensorzero/blob/mfjg/main/ci/mfjg/README.md) on `mfjg/main` for the qualification and release process.

## Report a vulnerability

Report vulnerabilities privately through GitHub Security Advisories:

https://github.com/MFJG-LABS/tensorzero/security/advisories/new

Please do not contact the upstream TensorZero security team about fork-specific issues.

## Update your software

Fork releases use `2026.6.0-mfjg.N` versions and are published to `ghcr.io/mfjg-labs/tensorzero-gateway` by digest after the fork qualification process. Do not deploy tags that have not completed qualification.
