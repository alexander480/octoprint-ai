FROM python:3.13-slim-trixie AS base

RUN apt-get update \
 && apt-get install -y --no-install-recommends openscad \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "numpy>=2,<3" "trimesh>=4,<5" "networkx>=3,<4"

# The headless CLI needs the preset bundles, but not the GUI's fonts or artwork.
RUN printf '%s\n' 'path-exclude=/usr/share/fonts/*' 'path-exclude=/usr/share/PrusaSlicer/icons/*' \
    'path-exclude=/usr/share/PrusaSlicer/profiles/*/*' > /etc/dpkg/dpkg.cfg.d/headless \
 && apt-get update \
 && apt-get install -y --no-install-recommends prusa-slicer \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY worker/slicer.py plugin/octoprint_ai/slice_settings.py ./
# Index the bundled machines once, keeping the first tab visit fast on small hosts.
RUN python -c 'import json, slicer; print(json.dumps(slicer.discover_printers()))' > printers.json
COPY worker/worker.py ./
ENV HOME=/tmp PYTHONUNBUFFERED=1
USER nobody

FROM base AS test
USER root
RUN pip install --no-cache-dir "pytest>=8,<10"
USER nobody
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "/tests"]

FROM base AS worker
CMD ["python", "worker.py"]
