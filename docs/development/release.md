# Release

[Documentation](../README.md) / [Development](README.md) / Release

A release is a tag on `main` and a GitHub release of that tag.

1. Run the [readiness checklist](readiness-checklist.md). A `FAIL` of a P0
   stops the release.
2. Set the version in `backend/pyproject.toml` (for example `2.0.0`) and give
   the entry of the [changelog](../../CHANGELOG.md) that version and its date.
3. From one branch, open two pull requests at the same time: to `develop` and
   to `main`. The branch starts from `develop`, so both have the same commit, and
   the checks run once for both. Merge both. The public site is published from
   `main`.
4. Tag the merge commit `v` plus the version (`v2.0.0`) and publish a GitHub
   release of the tag. The Docker workflow checks that the tag names the
   version and is on `main`, builds the image for both architectures and
   starts it. For a release that is not a prerelease, it then pushes the
   tested images and attaches the installation files.
5. Install the published release in an empty folder, as
   [Getting started](../getting-started.md) says, and update an installation
   of the version before.

The image is `ghcr.io/henriquemayer/tuxedofinance` with the tag of the
release. There is no `latest` tag. The repository setting "Pages, Source" must
be "GitHub Actions" for the public site.

## The version number

| Part | Goes up when |
|---|---|
| Major (3.0.0) | The owner must do something to update, or the interface changes as a whole |
| Minor (2.1.0) | There is something new |
| Patch (2.0.1) | Only corrections. A security correction is always at least this, on the same day |

## The text of a release

The title is "Tuxedo Finance vX.Y.Z". The text has 150 to 400 words, in this
order, without the parts that have nothing:

1. One sentence: what this version is for.
2. **Before you update**: the backup, what changes for the owner, how to go
   back.
3. **New**, **Changed**, **Fixed**, **Security**.
4. **Update**: a link to [the steps](../operations/backup-and-update.md#update).
