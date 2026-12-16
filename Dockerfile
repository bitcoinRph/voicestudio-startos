# The StartOS image is upstream's published image plus one layer (below).
# The tag is passed in from startos/manifest/index.ts, pinned by digest; bump
# it with startos/versions/current.ts (see UPDATING.md).
ARG IMAGE=ghcr.io/debpalash/voicestudio:0.6.1@sha256:84ceb32078bc2f6bb74940c8452ad5affcad60ad14985464f3d99bb893046a99
FROM --platform=linux/amd64 ${IMAGE}

# The one addition: PocketTTS, upstream's own optional CPU speech engine
# (`uv sync --extra pockettts` in a source install). Upstream's image leaves
# it out, its in-app installer is desktop-only, and the egress jail blocks
# PyPI at run time, so a CPU-only server has no other way to get it. Without
# it the only engine that clones a voice is OmniVoice, which needs several
# seconds of CPU time per second of speech.
#
# --no-deps and --require-hashes: two pure-Python wheels, nothing upstream
# installed is replaced. The guard fails the build if the image stops holding
# what PocketTTS needs. No app file is changed and no licence is accepted:
# VoiceStudio still asks the owner before the engine can run.
COPY image/requirements-pockettts.txt image/check_pockettts.py /tmp/pockettts/
RUN python3 -m pip install --no-cache-dir --no-deps --require-hashes \
        --only-binary :all: -r /tmp/pockettts/requirements-pockettts.txt \
    && python3 -I /tmp/pockettts/check_pockettts.py \
    && rm -rf /tmp/pockettts
