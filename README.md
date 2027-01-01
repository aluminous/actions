# actions

GitHub Actions workflows that my repositories share.

| Workflow | What it does |
| --- | --- |
| [`android-release.yml`](.github/workflows/android-release.yml) | Signs an Android app and rolls it out to its internal testers on Google Play |

Use them by a full commit SHA, with the version beside it as a comment. A tag can be moved, and these workflows handle signing keys. The [tags](https://github.com/aluminous/actions/tags) say which commit a version is.

## Android release

What is merged into `main` goes to the app's internal testers:

1. **build** is the app's own job. It runs code from many dependencies, so it sees no key, and leaves its files unsigned.
2. **sign** opens the keys, which are in the app's repository encrypted with [git-secret](https://git-secret.io), and signs the files. It builds nothing, and refuses a key that Play does not know the app by.
3. **publish** rolls the bundle out on the internal testing track. It has no stored key: Google recognizes the repository and the environment that it runs in.

Both run only on `main`, and nothing goes to production this way.

### In the app's workflow

```yaml
name: Android

on:
  push:
    branches: [main]

# a newer merge cancels the run before it, whatever that is doing: only the newest goes to the testers
concurrency:
  group: android-${{ github.ref }}
  cancel-in-progress: true

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      # build it here, unsigned, each time with a higher version code
      - uses: actions/upload-artifact@v7
        with:
          name: unsigned
          path: app/build/outputs/bundle/release/app-release.aab
          if-no-files-found: error
          retention-days: 1

  release:
    needs: build
    if: github.ref == 'refs/heads/main'
    permissions:
      contents: read
      id-token: write # for signing in to Google
    uses: aluminous/actions/.github/workflows/android-release.yml@72ac2ff390e7deb21375711502b022f58fa0a27a # v1
    with:
      package: com.example.app
      keystore: release/keys/upload.p12
      password-file: release/keys/signing.env
      upload-certificate: '00:11:...' # Play Console, App signing, Upload key, SHA-256
    secrets:
      CI_GPG_PRIVATE_KEY: ${{ secrets.CI_GPG_PRIVATE_KEY }}
```

- **`concurrency` has to be in the app's workflow**, not in the shared one, so that it also cancels the build. Several merges in a row then make one release. Cancelling is safe at any moment: Play changes nothing until the last request of an upload.
- The bundle must be **unsigned**. Gradle leaves the signature out if the build type's `signingConfig` is `null`.
- `.apk` files in the same artifact are signed, too, with the app signing key. That needs `app-alias` and `app-certificate`. All signed files are in the run's artifact `signed`.
- `release-notes` names a text file with what is new for testers.

All inputs are described in [the workflow](.github/workflows/android-release.yml).

### Set up an app

With `git-secret`, `gawk` and GnuPG 2.4 or later installed. Without `gawk`, git-secret 0.5.0 fails in ways that are easily missed, and plain keys can end up in a commit.

1. **Keys.** Put the keystore and a file with the line `STORE_PASSWORD=...` into the repository's folder, then encrypt them for yourself and for CI, whose public GPG key must be in your keyring:

   ```sh
   git secret init
   git secret tell YOUR@ADDRESS ci@aluminous.invalid
   git secret add release/keys/upload.p12 release/keys/signing.env
   git secret hide
   ```

   Commit `.gitignore`, `.gitsecret` and the `.secret` files by name, and never the plain ones.
2. **GitHub.** Make two environments, `release` and `play`, that only the branch `main` can use. Give `release` CI's private GPG key:

   ```sh
   gpg --armor --export-secret-key ci@aluminous.invalid | gh secret set CI_GPG_PRIVATE_KEY --env release --repo OWNER/REPOSITORY
   ```

3. **Google Cloud.** Let the environment `play` act as a service account, through a Workload Identity provider for GitHub that accepts only your repositories on `main` and maps `attribute.place` to `assertion.repository_id + ':' + assertion.environment`:

   ```sh
   gcloud iam service-accounts add-iam-policy-binding ACCOUNT@PROJECT.iam.gserviceaccount.com --project PROJECT \
     --role roles/iam.workloadIdentityUser \
     --member 'principalSet://iam.googleapis.com/projects/NUMBER/locations/global/workloadIdentityPools/POOL/attribute.place/REPOSITORY_ID:play'
   ```

   Then set two variables in the environment `play`, neither of them a secret: `PLAY_IDENTITY_PROVIDER` (`projects/NUMBER/locations/global/workloadIdentityPools/POOL/providers/PROVIDER`) and `PLAY_SERVICE_ACCOUNT` (the account's address).
4. **Play Console.** Create the app and upload its first bundle by hand. Invite the service account as a user that may release apps to testing tracks. One account can serve several apps: give it that right for the whole developer account, and repeat step 3 for each repository.

As long as Google counts the app itself as a draft, it takes only drafts from outside. `publish` then leaves one, to be rolled out by hand, and says so on the run's page.

### Sign by hand

[`android/sign.sh`](android/sign.sh) is the script that the workflow uses. Its first lines say what it needs.

## Change something here

`android/test_sign.sh` and `python3 -m unittest test_play`, run in `android`, test the scripts. After a merge, give the commit a new tag, `v1.1` for example, or `v2` if the apps have to change something for it. Never move a tag.

Each app gets the change once its own workflow names the new commit. So a change here reaches no app's keys by itself.
