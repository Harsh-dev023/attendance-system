# Continuous integration (not yet enabled)

`github-actions-ci.yml` runs the backend and camera-worker tests, builds the
dashboard, and pushes Docker images to GHCR on `main`.

It lives here because pushing files into `.github/workflows/` needs the
`workflow` permission on your GitHub login. To turn it on, either:

- on GitHub: **Add file → Create new file**, name it `.github/workflows/ci.yml`
  and paste this file's contents; or
- locally, after `gh auth refresh -h github.com -s workflow`:
  `mkdir -p .github/workflows && git mv docs/ci/github-actions-ci.yml .github/workflows/ci.yml`
  then commit and push.
