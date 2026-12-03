# OCI Registry Deployment & Repo-Less Host Setup

## 1. Publish Both Container and Guest VM Images as `:latest` OCI Artifacts in GHCR

- **Alternatives considered:**
  - *GitHub Actions workflow artifacts (`actions/upload-artifact`):* expire after
    14 days, wrap files in `.zip`, and require authenticated API/CLI access.
  - *GitHub Releases:* cap individual release assets at 2 GiB, whereas several
    compressed desktop `.qcow2.zst` images approach or exceed 2 GiB.
  - *Build container locally on the booth host:* requires cloning the repo and
    installing build dependencies and packages before every event.
- **Decision:** Build and push the booth container to
  `ghcr.io/dcermak/opensuse-booth-demo:latest` and each finalized
  `<flavor>.qcow2.zst` as an OCI artifact to
  `ghcr.io/dcermak/opensuse-booth-demo/images/<flavor>:latest`. Every publish
  overwrites `:latest` and prunes previous untagged package versions
- **Why:**
  - GHCR handles multi-GB OCI artifacts and serves public pulls anonymously
  - `podman` (container pulls and `podman artifact pull/extract`) is already
    present on MicroOS
  - Overwriting `:latest` and deleting untagged versions keeps registry storage
    bounded to one active set of images

## 2. Bundle Default Configuration and Assets into the Container Image

- **Alternatives considered:**
  - Require `/etc/booth/distros.toml`, icons, screenshots, and `teaser.png` on
    every host:
- **Decision:** Bundle `config/distros.toml` (with relative asset paths),
  `teaser.png`, `icons/`, and `screenshots/` into `/usr/share/booth/config/`
  inside the container image. Default config resolution loads
  `/etc/booth/distros.toml` if present and otherwise falls back to
  `/usr/share/booth/config/distros.toml`.
- **Why:**
  - Out-of-the-box hosts need no repo files under `/etc/booth/`
  - Relative paths let both the bundled config and any operator-supplied
    `/etc/booth/distros.toml` resolve local assets without rebuilding the
    container

## 3. Single Self-Contained Host Setup Script (`deploy/setup-host.sh`)

- **Decision:** Inline the host sysctl/logind/systemd drop-ins and the Quadlet
  `booth.container` template inside `deploy/setup-host.sh`, which also pulls
  the container image and extracts/decompresses guest `.qcow2` images into
  `/var/lib/booth/images/`
- **Why:**
  - A fresh MicroOS host can be provisioned with a single script
  - Installing `zstd` inside the booth container lets `setup-host.sh` use host
    `zstd` when available and fall back to `podman run ... --entrypoint zstd`
    when absent
