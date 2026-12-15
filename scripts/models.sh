#!/bin/sh
# make models: tải mô hình embedding vào ./models (idempotent).
set -eu
mkdir -p models
if [ -f models/multilingual-minilm/config.json ]; then echo "mô hình đã có"; exit 0; fi
docker run --rm -v "$(pwd)/models:/models" -v "$(pwd)/scripts:/scripts:ro" python:3.12-slim \
  sh -c "pip install -q huggingface_hub && python /scripts/download_model.py /models/multilingual-minilm"
