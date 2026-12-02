#!/bin/bash
set -euxo pipefail

# On transactional read-only roots (MicroOS, Kalpa), set up the writable /etc overlay subvolume
if [ -x /usr/libexec/setup-etc-subvol ]; then
    /usr/libexec/setup-etc-subvol
fi
