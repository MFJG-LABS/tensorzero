# KATOPTRON

_κάτοπτρον. A mirror._

KATOPTRON is the MFJG-LABS maintenance fork of TensorZero. It starts from upstream `2026.6.0` at `62eb8f63e8ec62018d70420dbf1a8c5d1c026315` and is maintained independently.

The upstream repository, `tensorzero/tensorzero`, is archived. This fork was detached from its fork network on 2026-12-21. It is not affiliated with or endorsed by the upstream project. "TensorZero" names that project and appears here only to say where this code came from.

## What this is

- A downstream of one frozen upstream release, kept buildable and patched. This fork owns its own security patches and releases.
- Only the gateway image is qualified and published from this fork. Each release is qualified against the original image first.
- Source under the upstream Apache-2.0 license. See [`LICENSE`](LICENSE).

## What this is not

- Not the upstream project, its hosted services or its support channels.
- Not a feature roadmap. Changes are maintenance unless a release note says otherwise.

## Branches and releases

- `mfjg/main` is the default branch. All maintenance lands there through pull requests.
- `main` is the frozen upstream mirror and is not a maintenance target.
- Releases are versioned `2026.6.0-mfjg.N`. Provenance is the annotated tag at the exact source commit plus the published registry digest.
- Gateway images publish to `ghcr.io/mfjg-labs/tensorzero-gateway` through an owner-gated workflow. Deploy by digest. Nothing is published under upstream tags.

## Qualification

Every release candidate runs a synthetic contract gate against both the preserved upstream image and the rebuilt candidate. The gate checks protocol behavior against a controlled provider. It does not qualify live model quality, provider-specific behavior or cost accounting.

See [`ci/mfjg/README.md`](ci/mfjg/README.md) for the gate and the release boundary. See [`ci/mfjg/MAINTENANCE-LOG.md`](ci/mfjg/MAINTENANCE-LOG.md) for what has shipped.

## Security

Report vulnerabilities privately through this repository's GitHub Security Advisories. See [`SECURITY.md`](SECURITY.md). Do not contact the upstream project about issues in this fork.

## Using the gateway

The gateway's interfaces are those of upstream `2026.6.0`. The upstream README at that commit is [here](https://github.com/tensorzero/tensorzero/blob/62eb8f63e8ec62018d70420dbf1a8c5d1c026315/README.md), and the same file is in this repository's history at the same commit. Its links point to upstream sites this fork does not control.

## License

Apache-2.0. Copyright in the original work remains with its authors. Vendored dependencies keep their own licenses and notices under `crates/vendor/`.
