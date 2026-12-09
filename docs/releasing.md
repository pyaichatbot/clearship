# Prepare a Clearship release

This checklist prepared v0.2. v0.2.0 was published on 2026-12-09 as a
[GitHub release](https://github.com/pyaichatbot/clearship/releases/tag/v0.2.0)
at `2787ff2bca6313976f366bafa41470dcdd80fca5` and listed on the
[GitHub Marketplace](https://github.com/marketplace/actions/clearship-release-gate).
Reuse the checklist for later releases.

## Review the candidate

1. Confirm the reviewed revision reports version `0.2.0` and contains the
   intended Action, root GitLab component, provider examples, and migration
   notes. Keep the existing `gitlab/clearship.yml` include path available.
2. Run the repository baseline from a clean checkout:

   ```sh
   PYTHONPATH=src python3 -m unittest discover -s tests -v
   ```

3. Build the wheel from that exact revision, install it in a clean environment,
   then replay the passing and blocked fixtures. Confirm the block returns 1
   and malformed input returns 2.
4. Run the strict MkDocs build and inspect the generated site links. Validate
   both provider YAML examples and the GitLab component syntax with the target
   instances before claiming provider support.
5. Record the evaluated source SHA, wheel filename, wheel SHA-256, Python
   version, test commands, and results in the release review. Keep the wheel
   and decision reports as review artifacts.

Example checksum command after building the reviewed wheel:

```sh
python3 -m pip wheel --no-deps --wheel-dir dist .
sha256sum dist/clearship-0.2.0-py3-none-any.whl
```

## Provider evidence still required

### Current candidate checks

| Check | Result |
| --- | --- |
| Unit suite | 14 tests pass on the default Python and on Python 3.11 and 3.13. |
| Consumer shell flows | GitHub and GitLab fixtures produce pass (0) and block (1). Missing GitLab wheel and evidence produce execution error (2). |
| Consumer configuration | YAML syntax parsed and fixture shell flows checked locally. This does not prove a live provider accepts the pipeline or enforces its merge setting. |
| Strict MkDocs build | `./scripts/build-docs.sh` passes in strict mode with the pinned `docs/requirements.txt` toolchain. |
| Live GitHub PR | Passed on [clearship-demo](https://github.com/pyaichatbot/clearship-demo): PR #1 blocked (merge state BLOCKED, comment edited in place), PR #2 passed (CLEAN). First run with the two-workflow reference at `71fe43e`; rerun with the one-step gate Action and `publish` sub-action at `442cba7`. |
| Live GitLab MR | Passed on self-managed GitLab CE 19.6.3 (Docker, Free tier): component `clearship-check@0.2.0` lints valid; MR !1 failed with exit 1 and "Pipelines must succeed" refused the merge; MR !2 passed and was mergeable. Wheel via read-only runner mount. |
| GitHub Marketplace | Listed as "Clearship release gate" from the v0.2.0 release. |
| Enterprise GitLab tiers, merged-results pipelines | Pending a Premium or Ultimate instance. |

A local review-candidate wheel was built with setuptools 84.2.1 and
`SOURCE_DATE_EPOCH=1796774400`. Its recorded checksum is:

```text
SHA-256 912892c52478ae7974af4b9179612388d50e8f337c1f0e12d4c87201458ce516  clearship-0.2.0-py3-none-any.whl
```

This checksum identifies the review candidate at `71fe43e`; later README changes alter the wheel metadata. Rebuild the wheel
from the frozen reviewed revision and verify its checksum again before release.

| Provider claim | Evidence needed before announcing support | Current status |
| --- | --- | --- |
| GitHub decision comment | A real PR run showing a block and pass, exact source SHA, artifact name, resulting comment, and required gate status. | Verified on pyaichatbot/clearship-demo PRs #1 and #2. |
| GitLab component gate | A real MR run showing a block and pass, instance version, component ref, wheel source, and merge outcome. | Verified on self-managed GitLab CE 19.6.3 (Free). Enterprise tiers and merged-results pipelines pending. |
| GitHub Marketplace listing | Marketplace submission review and published listing URL. | Listed: https://github.com/marketplace/actions/clearship-release-gate |
| PyPI package | Authorized package publication followed by a clean install through the public adoption path. | 0.2.1 published from tag v0.2.1: v0.2.0 code with corrected README and package metadata, built with `SOURCE_DATE_EPOCH`. 0.2.0 was never uploaded because its README predated the Marketplace listing. |

The examples use placeholders for the reviewed Action SHA, Clearship source
SHA, GitLab namespace, and component ref. Replace each with a reviewed
immutable reference for provider verification. The GitLab reference uses a
repo-owned policy and is not a central enforcement recipe.

## Publication boundary

The repository is public, so the review branch is visible. Keep the release
unpublished (no package, tag, or Marketplace listing) until the release owner
approves publication. After approval, publish the wheel and tag from the same
reviewed revision, submit the Marketplace listing, verify the published
artifacts and installation paths, and record their checksums and URLs. If an
artifact or provider check differs from the reviewed candidate, stop the
release and repeat the affected checks from the corrected revision.

For an approved publication, create an immutable `v0.2.0` Action tag and
GitLab component tag `0.2.0`. Consumers should pin the reviewed full commit
SHA, or `pyaichatbot/clearship@v0.2.0` as the second option. After reviewing the
immutable release, maintain the rolling GitHub major tag `v0` as an opt-in
convenience that is not recommended. Move `v0` only to a reviewed v0 release. Record the old and
new commit SHAs. For rollback, repoint `v0` to the previous known-good v0
release and document the affected release. Exact version and commit pins stay
unchanged.
