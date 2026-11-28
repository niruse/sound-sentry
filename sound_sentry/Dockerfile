# Sound Sentry as a Home Assistant App. Debian (not Alpine): PyTorch ships manylinux wheels.
FROM python:3.11-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc libc6-dev portaudio19-dev libasound2-plugins alsa-utils pulseaudio-utils \
    && rm -rf /var/lib/apt/lists/*

# CPU-only PyTorch (the model is 140 KB; no GPU on the box). numpy<2 for torch 2.2.
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
        torch==2.2.2 torchaudio==2.2.2 \
    && pip install --no-cache-dir "numpy<2" pyaudio==0.2.14 pyargus==1.1.post1 matplotlib "paho-mqtt>=2,<3"

# A static ffmpeg (no system packages): puts the microphone's sound into the videos.
RUN pip install --no-cache-dir "imageio-ffmpeg>=0.5,<0.7"

# LiteRT (TensorFlow Lite) runs YAMNet for the "second opinion". numpy stays below 2 for torch.
RUN pip install --no-cache-dir "ai-edge-litert==2.4.1" "numpy<2"

# The Supervisor passes the App's version to the build; the page shows it.
ARG BUILD_VERSION=dev
ENV SENTRY_VERSION=$BUILD_VERSION

COPY rootfs /
# One thread for the models' arithmetic. PyTorch otherwise starts a helper thread per
# processor core in every thread that uses it, and those helpers wait by spinning:
# three cores were kept busy doing nothing (seen with api/profile on a Raspberry Pi 5).
ENV PYTHONUNBUFFERED=1 MPLBACKEND=Agg     OMP_NUM_THREADS=1 OMP_WAIT_POLICY=PASSIVE OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
WORKDIR /opt/sound_sentry
CMD ["python3", "sentry.py"]
