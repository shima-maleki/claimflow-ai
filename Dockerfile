FROM python:3.13-slim
WORKDIR /app
COPY requirements.lock .
# pip itself bundles copies of urllib3 and msgpack; the base image's pip carried vulnerable ones, so upgrade it first
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir --require-hashes -r requirements.lock

# Run as a non-root user. /state is the folder for the claim database (mount a volume there);
# a named volume inherits this ownership the first time it is mounted.
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /state \
    && chown app:app /state /app
USER app
ENV HOME=/home/app

# Pre-package the local embedding model (about 80 MB) so a container never downloads it at start-up and
# can run with no outbound network. Done before copying the code, so code changes do not repeat the download.
RUN python -c "from chromadb.utils.embedding_functions import DefaultEmbeddingFunction as E; E()(['warm up'])" \
    && test -d /home/app/.cache/chroma

# Runtime protection against the unfixed orjson advisories: fail closed if anything ever calls orjson (see deploy/guard/sitecustomize.py).
COPY deploy/guard/sitecustomize.py /opt/guard/sitecustomize.py
ENV PYTHONPATH=/opt/guard

COPY --chown=app:app . .
EXPOSE 8000 8501
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
