# Security policy

## Supported versions

Only the latest commit on `main` and the matching `latest` image are supported. Older versions don't get fixes.

## Reporting a vulnerability

Please report suspected vulnerabilities privately through GitHub's "Report a vulnerability" form on the Security tab (<https://github.com/davefatkin/aos-cheatsheet/security/advisories/new>). Don't open a public issue or pull request for something that isn't fixed yet.

Please include what the problem is, how to reproduce it, and the commit or image digest you tested. I'll reply within 7 days.

## Scope

In scope:

- Handling of untrusted input: list exports, downloaded aos-data XML, and GW PDFs
- The override validator letting text through that isn't in its cited source
- Supply-chain integrity of the published container image and the workflows that build it

Out of scope:

- Problems in aos-data itself or in Games Workshop's PDFs
- Anything that needs someone to run the tool on files they already control in a harmful way

## Verifying the image

Images at `ghcr.io/davefatkin/aos-cheatsheet` carry an SLSA build provenance attestation (signed with Sigstore) and an SPDX SBOM, both made by the build workflow.

Check the attestation with the [GitHub CLI](https://cli.github.com/):

```sh
gh attestation verify oci://ghcr.io/davefatkin/aos-cheatsheet:latest --repo davefatkin/aos-cheatsheet
```

Look at the SBOM:

```sh
docker buildx imagetools inspect ghcr.io/davefatkin/aos-cheatsheet:latest --format '{{ json .SBOM }}'
```

To pin the exact image you verified, use the digest from the `Name:` line of `docker buildx imagetools inspect` as `ghcr.io/davefatkin/aos-cheatsheet@sha256:<digest>`. Tags that look like `sha256-<digest>` are attestation artifacts, not images.
