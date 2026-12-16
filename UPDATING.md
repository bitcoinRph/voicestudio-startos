# Updating the upstream version

The package wraps upstream's published images. To move to a new VoiceStudio release `X.Y.Z`:

Upstream's source is not in this repository. Where a step names an upstream file, read it at the release tag: `https://github.com/debpalash/VoiceStudio/tree/vX.Y.Z`.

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
   - PocketTTS layer: read the `pocket-tts` and `beartype` entries in upstream's `uv.lock` at the new tag and copy their versions and wheel hashes into `image/requirements-pockettts.txt`. If the `pockettts` extra adds another package there (compare `uv export --frozen --no-dev` with and without `--extra pockettts`), add it too. If upstream's image starts to include PocketTTS, remove the layer. The image build runs `image/check_pockettts.py`, which fails when the image lacks something PocketTTS declares.
4. Read upstream's `CHANGELOG.md` for new environment variables, ports, data paths or auth changes, and update `startos/environment.ts`, `startos/main.ts`, `README.md` and `instructions.md` if any affect the package. Check these in upstream's source each time, because the package depends on them:
   - `backend/main.py`: the `/health` and `/startup/progress` answers that `startos/health.ts` reads.
   - `backend/core/browser_guard.py`, `backend/core/csrf.py`, `backend/mcp_server.py`: how `OMNIVOICE_ALLOWED_ORIGINS` and `OMNIVOICE_MCP_ALLOWED_HOSTS` are used.
   - `backend/core/config.py`, `backend/core/user_env.py`, `backend/services/sidecar_install.py`, `deploy/Dockerfile`: every path the app writes. A path outside the mounts is lost at each restart.
   - `deploy/Dockerfile`: compare its **actual** ENTRYPOINT, WORKDIR and command with `upstreamEntrypoint` and `upstreamWorkdir` in `startos/egress.ts`. The jail must refuse unknown entrypoints rather than launch a different command. Recheck the pinned image's own config in the hosted build.
   - Endpoint discovery, setup wizard raw probes, URL downloads and cloud-provider clients: the egress jail/proxy must still block every non-allowlisted route, including any new updater and indirect transport.
   - Image identity: a new publisher, a rebuilt digest or a changed runtime is a security review, not a version bump. The jail is a routing boundary, not a sandbox against code execution inside the app (README, "Threat model").
   - Open work, worth doing before this package is offered to anyone who treats the jail as containment: start the app as a non-root user with empty capability sets (needs the settings home moved off `/root`, `chown` of the 0.6.1:1 volumes, and a check of `espeak_data.py`'s ownership test and GPU device access), or replace the Python launcher with one that reads nothing the app can write. Either closes the escape-on-restart path.
   - Keep the jail's own protections and their tests: non-dumpable launcher, capability drops in every set, no-new-privileges, the proxy's full capability drop, the TLS server-name check (including encrypted-ClientHello codepoints) and fully qualified resolution. `test/egress/test_netjail.py` and `test/egress/test_egress_proxy.py` fail when any of these is removed; do not relax them to make a run green.
   - This repository's `skills/`: compare each skill with the new version's routes and MCP tools.
5. Run `npm ci && npm run check && npm test`, `python3 -I -m unittest discover -s test/egress -p 'test_*.py' -v` and `python3 -I -m unittest discover -s test/image -p 'test_*.py' -v`, then build: push the branch and let `.github/workflows/build.yml` build it. A namespace test on a generic CI runner is not native StartOS acceptance.
6. Install the result on a StartOS server and check: Web UI login with the key, one speech generation, one PocketTTS generation (after you accept its licence in the Web UI), one transcription, the MCP endpoint from an agent, and HyperFrames' `voicestudio_status`.

Bump the StartOS revision (`X.Y.Z:1`, `:2`, …) for package-only changes.

## Updating the StartOS SDK

1. Read the SDK's `CHANGELOG.md` (`node_modules/@start9labs/start-sdk/CHANGELOG.md` after the install) from the pinned version to the new one. A new major version can raise the minimum StartOS version.
2. Set the version in `package.json`, run `npm install`, and fix what `npm run check` reports.
3. Pin `setup-build-env` in `.github/workflows/build.yml` to the commit of the matching `start-sdk/vX.Y.Z` tag.
4. Update the SDK and StartOS versions in `README.md` and `instructions.md`.
