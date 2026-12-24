---
name: verify
description: Check a change to the VoiceStudio StartOS package (voicestudio-startos) before you open or merge a pull request. Not for a change to Markdown files alone.
---

# Verify a change to the VoiceStudio package

Run this from the repository root. It needs no secrets and no StartOS server.

1. Run `npm ci && npm run check && npm test`. If a command fails, fix the cause. Never edit a test to get green.
2. Make sure a test covers the changed behaviour. Add one if none does.
3. Try to break the change: a fresh install with empty volumes, an upgrade from the last released version, a stored value that is missing or malformed, the same action run twice. Write a test for each case that the code can reach.
4. If you changed `skills/` or the upstream version, compare the skills with `/openapi.json` of that version.
5. Push the branch. Read the result of the CI build job on the pull request. The change is not verified until CI builds the `.s9pk`.
6. List each result that only a running StartOS server can prove. Put the list in the pull request body under "Not verified: needs a server". Never install, update or restart a service on the owner's server.
7. Report the commands you ran, their result lines and the link to the CI run. A report that says only "tests pass" counts as unverified.
