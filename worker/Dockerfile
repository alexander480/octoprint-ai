FROM python:3.13-slim-trixie AS base

RUN apt-get update \
 && apt-get install -y --no-install-recommends openscad \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "numpy>=2,<3" "trimesh>=4,<5" "networkx>=3,<4"

WORKDIR /app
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
