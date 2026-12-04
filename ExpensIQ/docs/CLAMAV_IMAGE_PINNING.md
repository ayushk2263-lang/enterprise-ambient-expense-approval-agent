# ClamAV image pinning

## Pinned production reference

- Repository: `clamav/clamav`
- Human-readable version: `1.4.7`
- Multi-arch index digest: `sha256:55e069d518bf0306ed598f1b8a3c686ec48dfa58361af2515ecc95df1ae0e9a8`
- AMD64 manifest digest: `sha256:854da67394465b68afb26408a33110cadfaa92c0e35615846d8b8ffe7a66630d`
- Compose reference: `clamav/clamav@sha256:55e069d518bf0306ed598f1b8a3c686ec48dfa58361af2515ecc95df1ae0e9a8`

The pinned image is the official ClamAV Alpine image and speaks the `clamd`
protocol used by `ClamAVScanner` (`zINSTREAM`, `zPING`, `zVERSION`).

## Verification performed

Date: 2026-12-04.

1. Queried the Docker Hub registry API with a pull token:
   `GET https://registry-1.docker.io/v2/clamav/clamav/manifests/1.4.7`
2. Requested the OCI image index media type.
3. The registry returned `Docker-Content-Digest: sha256:55e069...`.
4. The index contains one Linux/amd64 manifest:
   `sha256:854da67394465b68afb26408a33110cadfaa92c0e35615846d8b8ffe7a66630d`.
5. Docker Hub lists `1.4.7` as a stable ClamAV release (1.4.7 security patch,
   November 2026).
6. The local Phase 7 real-daemon test used ClamAV 1.4.3 and the same protocol;
   1.4.7 is a patch release in the same series.

Runtime verification (pull, start, EICAR, clean file, timeout, disconnection)
was NOT RUN because Docker is not installed in this environment.

## Controlled update procedure

1. Choose a stable ClamAV release from the official `clamav/clamav` repository.
2. Query the registry for its index digest:
   ```bash
   TOKEN=$(curl -sSL "https://auth.docker.io/token?service=registry.docker.io&scope=repository:clamav/clamav:pull" \
     | python3 -c 'import sys,json; print(json.load(sys.stdin)["token"])')
   curl -sSL -D - -H "Authorization: Bearer $TOKEN" \
     -H 'Accept: application/vnd.docker.distribution.manifest.list.v2+json' \
     https://registry-1.docker.io/v2/clamav/clamav/manifests/<version>
   ```
3. Record the `Docker-Content-Digest` header and the platform manifest digest.
4. Update both Compose files and this document.
5. Run the Phase 7/8 ClamAV integration tests against the new image.
6. Deploy to staging first; monitor `/health/ready`, quarantine counts and
   scanner latency before production.
7. Never use `latest`, `stable`, or any unqualified floating tag in production.

## Architecture note

The index digest is multi-arch and resolves to the platform manifest at pull
time. The currently verified index contains a Linux/amd64 manifest. If the
deployment target is not amd64, verify the platform manifest digest before
deploying and pin that manifest digest instead.
