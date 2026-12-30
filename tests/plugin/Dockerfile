ARG OCTOPRINT_IMAGE
FROM ${OCTOPRINT_IMAGE}
RUN PIP_USER=false pip install --no-cache-dir "pytest>=8,<10"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/work/plugin
WORKDIR /work
ENTRYPOINT ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]
