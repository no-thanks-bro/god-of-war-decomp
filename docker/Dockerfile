# syntax=docker/dockerfile:1
#
# God of War (PS2) decomp toolchain image.
#
# Contents: GNU binutils for MIPS (mips-linux-gnu-*, supports R5900 / MMI / VU0 macro
# mode), decompals' PS2 binutils (mips-ps2-decompals-*), splat, spimdisasm, rabbitizer,
# asm-differ, m2c, objdiff-cli, wibo (runs the Windows builds of old compilers), ninja,
# host gcc, and i386 runtime libs (for 32-bit Linux builds of ee-gcc).
#
# No target compiler is baked in: compilers live in tools/compilers/ (git-ignored).
#
# Build:  tools/dk.sh --build

# Debian 13 "trixie" slim, pinned by multi-arch index digest.
ARG BASE_IMAGE=debian:trixie-slim@sha256:a72b4433de1cf7d6bae0c4cee74d0547f58601a643b3375f070c51600d63b6b2
FROM ${BASE_IMAGE}

ARG DEBIAN_FRONTEND=noninteractive

# Pinned upstream tool revisions (official repos / releases only).
ARG M2C_REPO=https://github.com/matt-kempster/m2c.git
ARG M2C_COMMIT=c632946b8cfbe8fce442b522dba92dfa72f1f317
ARG ASMDIFFER_REPO=https://github.com/simonlindholm/asm-differ.git
ARG ASMDIFFER_COMMIT=0dd09af8f8008f1f880327cf0aca3b26d2562ea2
ARG OBJDIFF_VERSION=v3.8.3
ARG OBJDIFF_SHA256=e823ae932a56c68dcd86b68d12f2268c953e0c027402162c8a6dfa6a00d65008
ARG WIBO_VERSION=1.2.0
ARG WIBO_SHA256=2575d3b0a2f408b2c2b0850db56f1af5d005a138394a6774eba77b6708ecc304
# decompals' PS2-patched binutils 2.40 (secondary toolchain, mips-ps2-decompals-*):
# adds --align-section, -m[no-]branch-relocs, MWCC reloc/debug support in objdump.
ARG PS2BINUTILS_VERSION=v0.10
ARG PS2BINUTILS_SHA256=9fe31ea3ee1a37536f9f0e2e12c668e7c3cb99e59f5154bd2f1fc4762473094c

# --- distro packages ---------------------------------------------------------
# binutils-mips-linux-gnu: as/ld/objcopy/objdump/readelf with -march=r5900.
# i386 libs: decomp.me-style ee-gcc builds are 32-bit Linux executables.
RUN dpkg --add-architecture i386 \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
        binutils-mips-linux-gnu \
        python3 python3-venv \
        make ninja-build git ca-certificates curl \
        xz-utils bzip2 unzip file xxd bsdextrautils \
        gcc libc6-dev cpp libzstd1 \
        libc6:i386 libstdc++6:i386 zlib1g:i386 \
 && rm -rf /var/lib/apt/lists/*

# --- python tools (pinned) ---------------------------------------------------
ENV VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:/opt/tools/bin:/opt/binutils-ps2-decompals/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1
COPY requirements.txt /opt/requirements.txt
RUN python3 -m venv /opt/venv \
 && pip install --no-deps -r /opt/requirements.txt \
 && pip check

# --- upstream decomp tools at pinned commits / releases ----------------------
COPY dk-exec /opt/dk-exec
RUN mkdir -p /opt/tools/bin \
 && git clone --quiet --filter=blob:none "$M2C_REPO" /opt/m2c \
 && git -C /opt/m2c checkout --quiet "$M2C_COMMIT" \
 && git clone --quiet --filter=blob:none "$ASMDIFFER_REPO" /opt/asm-differ \
 && git -C /opt/asm-differ checkout --quiet "$ASMDIFFER_COMMIT" \
 && rm -rf /opt/m2c/.git /opt/asm-differ/.git \
 && printf '#!/bin/sh\nexec python3 /opt/m2c/m2c.py "$@"\n' > /opt/tools/bin/m2c \
 && printf '#!/bin/sh\nexec python3 /opt/asm-differ/diff.py "$@"\n' > /opt/tools/bin/asm-differ \
 && cp /opt/dk-exec /opt/tools/bin/dk-exec \
 && curl -fsSL -o /opt/tools/bin/objdiff-cli \
        "https://github.com/encounter/objdiff/releases/download/${OBJDIFF_VERSION}/objdiff-cli-linux-x86_64" \
 && echo "${OBJDIFF_SHA256}  /opt/tools/bin/objdiff-cli" | sha256sum -c - \
 && curl -fsSL -o /opt/tools/bin/wibo \
        "https://github.com/decompals/wibo/releases/download/${WIBO_VERSION}/wibo-i686" \
 && echo "${WIBO_SHA256}  /opt/tools/bin/wibo" | sha256sum -c - \
 && chmod +x /opt/tools/bin/* \
 && curl -fsSL -o /tmp/ps2binutils.tar.gz \
        "https://github.com/decompals/binutils-mips-ps2-decompals/releases/download/${PS2BINUTILS_VERSION}/binutils-mips-ps2-decompals-linux-x86-64.tar.gz" \
 && echo "${PS2BINUTILS_SHA256}  /tmp/ps2binutils.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/binutils-ps2-decompals/bin \
 && tar xzf /tmp/ps2binutils.tar.gz -C /opt/binutils-ps2-decompals/bin --no-same-owner \
 && rm /tmp/ps2binutils.tar.gz \
 && mips-ps2-decompals-as --version >/dev/null

# --- version manifest (printed by `tools/dk.sh --versions`) -------------------
RUN { \
      echo "image built: $(date -u +%Y-%m-%dT%H:%M:%SZ)"; \
      echo "base: $(. /etc/os-release && echo "$PRETTY_NAME")"; \
      echo "binutils: $(mips-linux-gnu-as --version | head -1)"; \
      echo "binutils-mips-linux-gnu (deb): $(dpkg-query -W -f='${Version}' binutils-mips-linux-gnu)"; \
      echo "python: $(python3 --version)"; \
      echo "ninja: $(ninja --version)"; \
      echo "make: $(make --version | head -1)"; \
      echo "git: $(git --version)"; \
      echo "host gcc: $(gcc --version | head -1)"; \
      echo "splat64: $(pip show splat64 | sed -n 's/^Version: //p')"; \
      echo "spimdisasm: $(spimdisasm --version 2>&1 | tail -1)"; \
      echo "rabbitizer: $(pip show rabbitizer | sed -n 's/^Version: //p')"; \
      echo "m2c: commit ${M2C_COMMIT}"; \
      echo "asm-differ: commit ${ASMDIFFER_COMMIT}"; \
      echo "objdiff-cli: $(objdiff-cli --version 2>&1 | head -1)"; \
      echo "wibo: ${WIBO_VERSION} (i686 static)"; \
      echo "binutils-mips-ps2-decompals: ${PS2BINUTILS_VERSION} ($(mips-ps2-decompals-as --version | head -1))"; \
      echo "--- pip freeze"; pip freeze; \
    } > /opt/toolchain-versions.txt \
 && cat /opt/toolchain-versions.txt

WORKDIR /work
CMD ["bash"]
