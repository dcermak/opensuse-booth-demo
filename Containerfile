FROM registry.opensuse.org/opensuse/tumbleweed:latest

RUN zypper --non-interactive install --no-recommends \
      sway swaybg MozillaFirefox \
      qemu-x86 qemu-hw-display-virtio-gpu qemu-hw-display-virtio-gpu-pci \
      qemu-hw-display-virtio-vga qemu-ui-gtk qemu-ui-opengl \
      libseat1 Mesa-dri xkeyboard-config zstd \
      python313 python313-Jinja2 python313-pip python313-setuptools \
      shadow \
    && groupadd --gid 1000 booth \
    && useradd --uid 1000 --gid 1000 --home-dir /home/booth --create-home booth

COPY pyproject.toml /tmp/booth-src/pyproject.toml
COPY src /tmp/booth-src/src

RUN python3.13 -m pip install --no-deps --no-build-isolation --break-system-packages /tmp/booth-src \
    && rm -rf /tmp/booth-src \
    && zypper --non-interactive remove python313-pip python313-setuptools shadow \
    && zypper clean --all

LABEL org.opencontainers.image.source="https://github.com/dcermak/opensuse-booth-demo"

COPY assets/tv-not-connected.png assets/prompt-1.png assets/prompt-2.png assets/prompt-mouse.png /usr/share/booth/
COPY config/distros.toml /usr/share/booth/config/distros.toml
COPY assets/teaser.png /usr/share/booth/config/teaser.png
COPY config/icons /usr/share/booth/config/icons
COPY config/screenshots /usr/share/booth/config/screenshots

ENV HOME=/home/booth \
    XDG_RUNTIME_DIR=/tmp/booth-runtime \
    TMPDIR=/var/tmp \
    GLYCIN_DISABLE_SANDBOX=i-know-the-risks

USER 1000:1000
WORKDIR /home/booth
ENTRYPOINT ["booth-demo"]
