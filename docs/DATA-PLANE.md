# Mặt phẳng dữ liệu (Hùng)

## Chạy riêng cụm data
```bash
python seed/generate.py                 # sinh seed/out/{seed.sql,docs.json,CHECKSUM} (xác định theo --seed)
sh scripts/models.sh                    # = make models: tải mô hình embedding 384 chiều vào ./models
docker compose -p vin-day28 -f docker-compose.data.yml --profile data up -d --build
docker compose -p vin-day28 -f docker-compose.data.yml --profile data up register-cdc   # đăng ký Debezium (idempotent)
bash scripts/verify-data.sh | tee evidence/cp3-data.txt    # tự kiểm CP2/CP3
docker cp scripts/verify_docs.py vin-day28-pipeline-1:/app/ && docker exec vin-day28-pipeline-1 python verify_docs.py
```
Cần `.env` (tên biến: `.env.example`; `init-env` của Minh sinh giá trị). `docker-compose.data.yml` chứa: postgres, kafka, connect, register-cdc, minio(+init), qdrant, vllm-embedding, pipeline, airflow(init/web/scheduler). Minh ghép vào compose chính bằng `include:`; `litellm` (alias `embed`) do Minh cung cấp trên `agents-net` (`LITELLM_URL=http://litellm:4000`).

## Luồng
`seed.sql` -> Postgres (publication `day28_publication`) -> Debezium -> topic `vin.crm.accounts|vin.erp.orders|vin.erp.credit_requests` -> pipeline `bronze -> silver -> contract -> gold -> publish` (Airflow gọi mỗi phút). Tài liệu: `docs.json -> docs_bronze -> docs_silver -> docs_contract -> docs_embed -> Qdrant docs`.

## Hợp đồng giao diện đã làm đúng
- Postgres: 5 DB, 7 role (`agent_app` chỉ INSERT `erp.credit_requests`, SELECT còn lại), `serving.account_features`, `idempotency_key UNIQUE`.
- Qdrant `docs`: 384 chiều cosine; payload `doc_id,title,category,min_role,content,rev_hash`; index keyword cho `doc_id,category,min_role`.
- Pipeline (`28116`, Bearer `PIPELINE_TOKEN`): `/steps/*`, `/publication`, `/facts/{id}`, `/gold/region_summary`, `/tables`, `/lineage/events`, `/metrics`.
- Metrics: `day28_pipeline_steps_total{step,outcome}`, `_gold_version`, `_published_seconds`, `_cdc_delay_seconds`; thêm `day28_pipeline_bronze_heartbeat_seconds` (nhịp tim bước bronze cho alert PipelineStalled, không báo sai lúc nhàn rỗi).

## Quyết định / giới hạn cần ghi vào báo cáo
- Image `minio/minio` đã bị gỡ khỏi Docker Hub/Quay -> dùng `bitnamilegacy/minio:2025.4.22` (cùng release 2025-04-22).
- `vllm-embedding` cần `shm_size: 1g` và `VLLM_ALLOW_LONG_MAX_MODEL_LEN=1` (mô hình khai báo 128 vị trí trong sentence-bert, BERT có 512).
- Bước `bronze` đọc Kafka partition 0 (mỗi topic 1 partition).
- Lỗi thật đã gặp: (1) `register-cdc` in lại cấu hình connector kèm mật khẩu ra log -> đã chặn; (2) thiếu `/dev/shm` làm vLLM không khởi động; (3) tag image MinIO không còn tồn tại; (4) tài liệu "ai phê duyệt" không lên top-3 tìm kiếm -> viết lại tiêu đề/nội dung DOC-CREDIT-03.
