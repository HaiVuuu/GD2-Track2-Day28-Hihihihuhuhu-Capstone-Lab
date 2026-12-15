"""Cấu hình pipeline: chỉ đọc từ biến môi trường (không hardcode bí mật)."""
import os

MINIO_ENDPOINT = os.environ.get("MINIO_ENDPOINT", "minio:9000")
MINIO_ACCESS_KEY = os.environ.get("MINIO_ROOT_USER", "minio")
MINIO_SECRET_KEY = os.environ.get("MINIO_ROOT_PASSWORD", "")
BUCKET = os.environ.get("LAKE_BUCKET", "lake")

KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "kafka:9092")
TOPICS = {
    "accounts": "vin.crm.accounts",
    "orders": "vin.erp.orders",
    "credit_requests": "vin.erp.credit_requests",
}
ID_PREFIX = {"accounts": "C", "orders": "O", "credit_requests": "R"}

PIPELINE_TOKEN = os.environ.get("PIPELINE_TOKEN", "")
SERVING_DB_URL = os.environ.get("SERVING_DB_URL", "")  # role ingest, db capstone

DOCS_PATH = os.environ.get("DOCS_PATH", "/data/docs.json")
QDRANT_URL = os.environ.get("QDRANT_URL", "http://qdrant:6333").rstrip("/")
QDRANT_API_KEY = os.environ.get("QDRANT_API_KEY", "")
QDRANT_COLLECTION = "docs"
LITELLM_URL = os.environ.get("LITELLM_URL", "http://litellm:4000").rstrip("/")
LITELLM_KEY = os.environ.get("PIPELINE_LITELLM_KEY", os.environ.get("LITELLM_MASTER_KEY", ""))
EMBED_DIM = 384

KAFKA_MAX_MESSAGES = int(os.environ.get("KAFKA_MAX_MESSAGES", "20000"))
KAFKA_TIMEOUT_S = float(os.environ.get("KAFKA_TIMEOUT_S", "15"))

# Định nghĩa doanh thu xác nhận (xem docs/GOLD-DEFINITION.md): confirmed + paid
CONFIRMED_STATUSES = ("confirmed", "paid")
