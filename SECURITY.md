# Security Policy

## Reporting a vulnerability

Please **don't** open a public GitHub issue for a security vulnerability.

Instead, use GitHub's private reporting:
[github.com/HenokAsaye/pycartograph/security/advisories/new](https://github.com/HenokAsaye/pycartograph/security/advisories/new).
If that isn't available, email **henokasaye77@gmail.com** with details and, if possible, a
minimal reproduction.

We'll acknowledge the report and let you know roughly how long a fix might take.

## Supported versions

Only the latest published release on PyPI is supported with security fixes.

## Scope: what PyCartograph touches on your machine

PyCartograph is local-first — it doesn't send your code anywhere — but it does interact with
a few things worth being aware of:

- **It runs the `git` executable** on `PATH` for revision comparison, cloning, and pull
  request support (`src/pycartograph/integrations/git.py`). It never executes any code from
  the repository it's analyzing — only `git` itself.
- **It never imports or executes the Python it reads.** Source files are parsed with `ast`
  only, so pointing PyCartograph at a repository you don't fully trust yet is safe in that
  specific sense; this guarantee doesn't extend to `git` operations like cloning or fetching.
- **It can store a GitHub token on disk**, for authenticated access and higher rate limits.
  The token lives at `$XDG_CONFIG_HOME/pycartograph/token` (`~/.config/pycartograph/token` by
  default), in a directory created with `0o700` permissions and a file with `0o600`
  permissions — readable only by the owning user. It is never written into a cloned
  repository, a graph file, or sent anywhere except as a GitHub API/`git` credential, sent
  only to `github.com`. You can avoid the on-disk file entirely by setting
  `PYCARTOGRAPH_GITHUB_TOKEN` instead.
- **`pycartograph view` starts a local HTTP server** bound to `127.0.0.1`, reachable only from
  the machine it runs on, not your network. It serves the graph JSON and, if you passed a
  repository root, the text of source files under that root — nothing outside that root is
  ever served.

If you find a way any of these guarantees don't hold, that's exactly the kind of thing this
policy is for.
