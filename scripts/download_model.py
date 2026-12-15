"""Tải mô hình embedding 384 chiều vào ./models (chạy 1 lần qua `make models`)."""
import sys
from huggingface_hub import snapshot_download

REPO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
dest = sys.argv[1] if len(sys.argv) > 1 else "/models/multilingual-minilm"
snapshot_download(repo_id=REPO, local_dir=dest,
                  allow_patterns=["*.json", "*.txt", "*.safetensors", "tokenizer*", "sentencepiece*", "*.model"])
print("đã tải", REPO, "->", dest)
