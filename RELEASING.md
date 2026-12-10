# Releasing

PyCartograph's version comes entirely from the git tag that triggers a release. There is nothing to bump in `pyproject.toml` before tagging.

## One-time setup (only needed once per index)

Before the first release will work, a repository maintainer must register this project as a **trusted publisher** on each index it publishes to. This replaces API tokens with short-lived credentials GitHub requests at publish time, so no secret is stored in this repository.

1. On [pypi.org](https://pypi.org), under the `pycartograph` project's "Publishing" settings, add a trusted publisher with:
   - Owner: `HenokAsaye`
   - Repository: `pycartograph`
   - Workflow: `release.yml`
   - Environment: `pypi`
2. Repeat on [test.pypi.org](https://test.pypi.org) with Environment: `testpypi`.
3. In the GitHub repository settings, under Environments, create `pypi` and `testpypi`. Adding required reviewers to the `pypi` environment is recommended, so a release pauses for a manual approval before it reaches the real index.

## Cutting a release

1. Make sure `main` is green and has everything the release should contain.
2. Tag it and push the tag:

   ```bash
   git tag v0.2.0
   git push origin v0.2.0
   ```

3. The `Release` workflow takes over: it builds the sdist and wheel, checks them with `twine`, publishes to TestPyPI, then to PyPI, then attaches the built files to a GitHub Release for that tag.

The tag must look like `v<version>` (for example `v0.2.0`) and the version must follow [PEP 440](https://peps.python.org/pep-0440/). A tag made on a commit that still has uncommitted changes, or that does not sit exactly on a clean commit, produces a `.devN` version instead of a clean one — this is intentional, and such a build will not look like a real release.
