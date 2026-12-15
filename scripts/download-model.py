"""Install huggingface_hub in a venv, then run make models with that Python."""
from pathlib import Path
from huggingface_hub import snapshot_download
# Pinned revision; model never downloads at container startup.
snapshot_download('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',
    revision='e8f8c211226b894fcb81acc59f3b34ba3efd5f42', local_dir=Path('models/embed'),
    allow_patterns=['*.json', '*.safetensors', '*.model', '1_Pooling/*'])
