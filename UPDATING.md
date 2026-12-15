# Updating the upstream version

The package wraps upstream's published images. To move to a new VoiceStudio release `X.Y.Z`:

Before you start, fast-forward this fork's `main` to the upstream release tag, then branch from it:

```sh
git fetch https://github.com/debpalash/VoiceStudio.git tag vX.Y.Z
git merge-base --is-ancestor origin/main vX.Y.Z && git push origin 'vX.Y.Z^{commit}:refs/heads/main'
```

A pull request against an old `main` carries every upstream change since that version. Upstream's workflows then run against changes the package did not make (code scanning, Microsoft Store packaging, the identity gate), and some cannot pass in a fork.

1. Confirm the release images exist and get their index digests:

   ```sh
   TOKEN=$(curl -fsS "https://ghcr.io/token?scope=repository:debpalash/voicestudio:pull" | jq -r .token)
   for t in X.Y.Z; do
     printf '%s ' "$t"
     curl -fsSI -H "Authorization: Bearer $TOKEN" \
       -H 'Accept: application/vnd.oci.image.index.v1+json' \
       "https://ghcr.io/v2/debpalash/voicestudio/manifests/$t" | grep -i docker-content-digest
   done
   ```

2. Update the `tag@digest` constant in `startos/manifest/index.ts` and the `ARG IMAGE` default in `Dockerfile`. `npm test` fails if the two differ, or if the version in step 3 is not the pinned tag.
3. Set `version` in `startos/versions/current.ts` to `X.Y.Z:0` and rewrite `releaseNotes` for this release (all locales).
4. Read upstream's `CHANGELOG.md` for new environment variables, ports, data paths or auth changes, and update `startos/environment.ts`, `startos/main.ts`, `README.md` and `instructions.md` if any affect the package. Check these in upstream's source each time, because the package depends on them:
   - `backend/main.py`: the `/health` and `/startup/progress` answers that `startos/health.ts` reads.
   - `backend/core/browser_guard.py`, `backend/core/csrf.py`, `backend/mcp_server.py`: how `OMNIVOICE_ALLOWED_ORIGINS` and `OMNIVOICE_MCP_ALLOWED_HOSTS` are used.
   - `backend/core/config.py`, `backend/core/user_env.py`, `backend/services/sidecar_install.py`, `deploy/Dockerfile`: every path the app writes. A path outside the mounts is lost at each restart.
   - `skills/`: compare each skill with the new version's routes and MCP tools.
5. Run `npm ci && npm run check && npm test`, then build: push the branch and let `.github/workflows/startos.yml` build it.
6. Install the result on a StartOS server and check: Web UI login with the key, one speech generation, one transcription, the MCP endpoint from an agent, and HyperFrames' `voicestudio_status`.

Bump the StartOS revision (`X.Y.Z:1`, `:2`, …) for package-only changes.

## Updating the StartOS SDK

1. Read the SDK's `CHANGELOG.md` (`node_modules/@start9labs/start-sdk/CHANGELOG.md` after the install) from the pinned version to the new one. A new major version can raise the minimum StartOS version.
2. Set the version in `package.json`, run `npm install`, and fix what `npm run check` reports.
3. Pin `setup-build-env` in `.github/workflows/startos.yml` to the commit of the matching `start-sdk/vX.Y.Z` tag.
4. Update the SDK and StartOS versions in `README.md` and `instructions.md`.
