# vibeFab in one container: the pages and the agent, the CAD kernel, the CAM and the engine at the mill, Bambu Studio for slicing, Blender for the photos, whisper.cpp for speech.
#   docker compose up -d --build          (docker-compose.yml, one folder up)
# Built on your own computer on purpose: Bambu Studio, Blender and Claude Code come straight from their makers, nothing of theirs is passed on in an image of ours. About 10 GB while it builds, 7 GB afterwards. x86-64 only
# (Bambu Studio has no other Linux build).
#   --build-arg MIT_BLENDER=0          without Blender (1.3 GB less): no photos of the projects          --build-arg MIT_BAMBU=0          without Bambu Studio (1 GB less): no slicing

# ---------------------------------------------------------------- whisper.cpp: speech to text, on this computer
FROM python:3.12-slim-bookworm AS whisper
ARG WHISPER_TAG=v1.9.6
RUN set -eux; apt-get update; DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends build-essential cmake git ca-certificates; \
    git clone --depth 1 --branch "$WHISPER_TAG" https://github.com/ggml-org/whisper.cpp /src; \
    cmake -S /src -B /bau -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF -DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON; \
    cmake --build /bau -j"$(nproc)" --target whisper-cli; install -m 755 /bau/bin/whisper-cli /usr/local/bin/whisper-cli

# ---------------------------------------------------------------- Bambu Studio and Blender, from their makers
FROM debian:bookworm-slim AS programme
ARG MIT_BAMBU=1
ARG MIT_BLENDER=1
ARG BAMBU_URL=https://github.com/bambulab/BambuStudio/releases/download/v02.08.02.61/BambuStudio_ubuntu22.04-v02.08.02.61-20260820225108.AppImage
ARG BLENDER_VERSION=5.2.6
RUN set -eux; apt-get update; DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl xz-utils
RUN set -eux; mkdir -p /opt/bambu; [ "$MIT_BAMBU" = 1 ] || exit 0; cd /tmp; curl -fL --retry 3 -o bambu.AppImage "$BAMBU_URL"; chmod +x bambu.AppImage; ./bambu.AppImage --appimage-extract > /dev/null; rm bambu.AppImage; \
    rmdir /opt/bambu; mv squashfs-root /opt/bambu; chmod -R a+rX /opt/bambu; test -d /opt/bambu/resources/profiles/BBL
RUN set -eux; mkdir -p /opt/blender; [ "$MIT_BLENDER" = 1 ] || exit 0; cd /tmp; N=blender-${BLENDER_VERSION}-linux-x64; U=https://download.blender.org/release/Blender${BLENDER_VERSION%.*}; \
    curl -fL --retry 3 -o "$N.tar.xz" "$U/$N.tar.xz"; curl -fsL "$U/blender-${BLENDER_VERSION}.sha256" | grep "$N.tar.xz" | sha256sum -c -; tar -xJf "$N.tar.xz" -C /opt/blender --strip-components=1; rm "$N.tar.xz"

# ---------------------------------------------------------------- what runs
FROM python:3.12-slim-bookworm
# chromium: reading pages, PDFs · poppler: drawings, PDFs · ffmpeg: films, cameras, speech · git: the CAD history · the rest: what the CAD kernel, Blender and Bambu Studio need to start without a screen
RUN set -eux; apt-get update; DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        chromium fonts-dejavu-core fonts-liberation poppler-utils ffmpeg git openssh-client tzdata ca-certificates curl util-linux \
        libgl1 libglu1-mesa libegl1 libopengl0 libglib2.0-0 libxrender1 libxcursor1 libxft2 libxinerama1 libxi6 libxkbcommon0 libfontconfig1 libgomp1 \
        libsm6 libxext6 libxfixes3 libxxf86vm1 libx11-6 libxkbcommon-x11-0 libwayland-client0 libwayland-cursor0 libwayland-egl1 libdecor-0-0 mesa-vulkan-drivers libvulkan1 \
        libgtk-3-0 libwebkit2gtk-4.1-0 libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 libwayland-server0 libdrm2; \
    apt-get clean; rm -rf /var/lib/apt/lists/* /var/tmp/*

# Two Pythons beside the system's: /opt/boardcad for CAD and CAM, /opt/agent for the agent (Claude's agent SDK brings Claude Code along)
COPY requirements.txt docker/requirements-werkstatt.txt /tmp/bau/
RUN set -eux; python -m venv /opt/boardcad; /opt/boardcad/bin/pip install --no-cache-dir -r /tmp/bau/requirements.txt -r /tmp/bau/requirements-werkstatt.txt; \
    python -m venv /opt/agent; /opt/agent/bin/pip install --no-cache-dir claude-agent-sdk==0.2.190; \
    python -m pip install --no-cache-dir --target /opt/stt sherpa-onnx==2.0.4 numpy==2.5.5; \
    pip install --no-cache-dir "yt-dlp[default]"; (pip install --no-cache-dir deno || echo "without deno: some videos cannot be read"); \
    rm -rf /tmp/bau /root/.cache; find /opt -name __pycache__ -type d -prune -exec rm -rf {} +

COPY --from=whisper /usr/local/bin/whisper-cli /usr/local/bin/whisper-cli
COPY --from=programme /opt/blender /opt/blender
COPY --from=programme /opt/bambu /opt/bambu
RUN printf '%s\n' '#!/bin/sh' '# Bambu Studio without a screen: a folder of its own for every run' 'D=$(mktemp -d); export LD_LIBRARY_PATH=/opt/bambu/bin${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH} HOME=$D' \
      '/opt/bambu/bin/bambu-studio --datadir "$D" "$@"; r=$?; rm -rf "$D"; exit $r' > /usr/local/bin/bambu-studio; chmod 755 /usr/local/bin/bambu-studio

COPY docker/start.sh /usr/local/bin/start.sh
COPY v10/work/kiste_start.py v10/work/kiste.py /usr/local/lib/vibefab/
COPY . /app
RUN chmod 755 /usr/local/bin/start.sh; chmod 644 /usr/local/lib/vibefab/*; chmod -R a+rX /app

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 LANG=C.UTF-8 \
    HOME=/data/heim XDG_CONFIG_HOME=/data/heim/.config XDG_CACHE_HOME=/data/heim/.cache \
    BOARD_WORK_DATA=/data/werk BOARD_CONFIG=/data/heim/config.env VIBE_KISTE=/data/kiste VIBE_KELVIN_VERSIONEN=/data/kelvin/versionen VIBE_NAS=/mnt/documents VIBE_GEHEIM=/geheim \
    BOARD_CAD_PYTHON=/opt/boardcad/bin/python BOARD_GENERATOR_PYTHON=/opt/agent/bin/python BOARD_CHROME=/usr/bin/chromium CHROME_BIN=/usr/bin/chromium \
    BLENDER=/opt/blender/blender BAMBU_RESOURCES=/opt/bambu/resources CAD_WHISPER_MODEL=/data/modelle/ggml-large-v3-turbo-q5_0.bin VIBE_STT_ORT=/data/modelle/stt VIBE_STT_PY=/opt/stt \
    VIBE_SERVER_MODE=1 VIBE_PORT=8765
EXPOSE 8765
VOLUME /data
HEALTHCHECK --interval=30s --timeout=10s --start-period=90s --retries=3 CMD [ "${VIBE_ROLLE:-}" = rechner ] && U=${RECHNER_PORT:-8095}/gesund || U=$VIBE_PORT/api/server; curl -fsS -m 8 "http://127.0.0.1:$U" > /dev/null
WORKDIR /app
ENTRYPOINT ["/usr/local/bin/start.sh"]
