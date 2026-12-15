# Bàn giao phần Nguyễn Đình Minh

## Phạm vi đã triển khai

- `docker-compose.yml`: project `vin-day28`, 4 profile, 5 mạng, bind localhost, RAM và healthcheck; 22 service thường trực + job `register-cdc`. File dùng cú pháp JSON hợp lệ trong YAML để các kiểm tra offline chỉ cần thư viện chuẩn Python.
- `scripts/day28.py` và `Makefile`: env, model, lifecycle, bootstrap MinIO/virtual key, acceptance 3 lần, thu số đo.
- `infra/litellm/`: alias `llm`, `embed`, giá USD/token, forward JWT từng MCP server, Prometheus và Langfuse callback.
- `infra/prometheus/`: 10 targets; SLO availability/latency có ngưỡng lượng chat; lỗi pipeline và scrape; heartbeat bronze thay vì tuổi Gold.
- `infra/grafana/`: datasource, dashboard 16 panel. Số panel có mẫu thật chỉ được công nhận sau `make cp6`.
- Langfuse v3 + ClickHouse + Redis có password + MinIO; headless init org/project/user/API key.

## Data đã pull và ghép vào Compose chính

Đã pull `a8aa504` (Data `c877f2c`). Compose chính đã đồng bộ build context `./services/pipeline`, biến môi trường đúng `config.py`, mount `airflow/dags`, schema/seed vào `capstone`, Kafka JSON converter không có schema envelope và topic một partition. `infra/postgres/init/10-data.sh` dùng trực tiếp SQL/seed của Hùng, không chạy thêm script tạo role/DB lần hai. Model giữ ở `models/embed`, bổ sung `/dev/shm=1g` và flag max length. MinIO/client dùng tag Bitnami legacy theo phần Data.

Các dòng bên dưới là hợp đồng ban đầu; đường dẫn/tên biến thực tế sau tích hợp lấy từ Compose chính và `services/pipeline/config.py`.

## Hợp đồng Data sau tích hợp

- Pipeline build từ `./services/pipeline`, cổng 8000; mount `seed/out/docs.json` vào `/data/docs.json`. Env thực: `MINIO_ENDPOINT`, `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`, `KAFKA_BOOTSTRAP`, `SERVING_DB_URL`, `DOCS_PATH`, `PIPELINE_LITELLM_KEY` cùng các URL/token/API key. Pipeline dùng embedding virtual key giới hạn alias `embed`.
- DAG dùng `airflow/dags`, `PIPELINE_URL`/`PIPELINE_TOKEN`, được unpause lúc tạo. Bronze tăng counter `outcome=ok` kể cả changed=false; alert lỗi bao gồm `error`, `failed`, `contract_violation`, `precondition`.
- `00-platform.sh` tạo 5 DB/7 role/pgvector; `10-data.sh` nạp SQL/seed gốc của Hùng vào capstone. Không chạy thêm `postgres/init/00-roles-dbs.sh` lần hai. Init chỉ chạy trên volume trống; volume đã dùng cần migration được review.
- CDC connector `day28-postgres`, slot `day28_slot`, publication `day28_publication`, JsonConverter schemas=false, topic một partition.
- Định nghĩa doanh thu đã chốt tại [GOLD-DEFINITION.md](GOLD-DEFINITION.md): confirmed + paid. API/Gold/serving/Agent phải dùng thống nhất.
- `docker-compose.data.yml` còn giữ nguyên làm cấu hình standalone của Hùng; chạy toàn hệ dùng Compose chính đã ghép, không chồng hai file có các service trùng nhau.
- Hai alias trong `.env` phục vụ standalone: `AIRFLOW_SECRET_KEY` và `PIPELINE_LITELLM_KEY`; Compose chính dùng `AIRFLOW_WEB_SECRET` và `EMBED_LITELLM_KEY`.

## Hợp đồng Agent với Hải

Agent sử dụng key ngân sách USD 1.0, Research USD 0.5; key embedding chỉ cho model `embed` (USD 0.1, embedding cost 0). Secret sinh trước và được đăng ký vào LiteLLM, lookup trước khi tạo để không reset spend khi `make up` lại.

Gateway `/mcp` dùng alias `mcp_data`, `mcp_knowledge`, `mcp_actions`. Client gửi `x-litellm-api-key: Bearer <virtual key>`, `x-mcp-<alias>-authorization: Bearer <JWT user>`; tên call `<alias>-<tool>`. MCP xác thực JWT lại. Đã sửa client cho đúng tiền tố và cho lỗi gateway hiện rõ; direct mode còn dùng khi không cấu hình `LITELLM_MCP_URL`.

`LANGFUSE_HOST`, public/secret key được inject, session và span do code Agent phát sinh. Code Agent hiện dùng SDK Langfuse v2, backend Langfuse v3 nhận ingestion; đã kiểm chứng root `agent-chat`, session và tool span bằng case CRM thật. Agent đã chuyển sang `langchain.agents.create_agent` với dependency tương thích. Trace ID được truyền qua metadata/header riêng tới LiteLLM để callback không ghi đè tên root Agent; JWT vẫn được forward theo từng MCP server. Span approval ghi nhận cả bước chờ duyệt và từ chối.

Sandbox runner có Docker socket để tạo container tạm; container code phải giữ `network_mode=none`. Runner ở agents/obs để nhận API và được scrape; `sandbox-net` nội bộ. Không công khai Docker socket qua TCP. Runtime `auto` dùng runsc nếu có, runc cứng hóa nếu không; probe local xác nhận runtime `runc`, container không có mạng và thử kết nối Internet bị chặn (CP4–CP5).

## Kiểm chứng trước khi bàn giao

```bash
make init-env check
python -m pytest tests -q
docker compose --profile core --profile data --profile agents --profile observability config --quiet
docker run --rm --entrypoint promtool -w /etc/prometheus -v "$PWD/infra/prometheus:/etc/prometheus:ro" prom/prometheus:v3.5.0 check rules /etc/prometheus/slo.yaml
docker run --rm --entrypoint promtool -w /etc/prometheus -v "$PWD/infra/prometheus:/etc/prometheus:ro" prom/prometheus:v3.5.0 test rules /etc/prometheus/slo.test.yaml
```

CI tự kiểm Compose, scan cấu hình/secret và promtool; không cần API key. Không dùng CI này làm bằng chứng toàn hệ đã chạy.

## Tài liệu tham chiếu đã đối chiếu

- [LiteLLM MCP forwarding](https://docs.litellm.ai/docs/mcp#forwarding-custom-headers-to-mcp-servers)
- [LiteLLM metrics](https://docs.litellm.ai/docs/proxy/prometheus)
- [Langfuse Compose đúng tag v3.227.1](https://github.com/langfuse/langfuse/blob/v3.227.1/docker-compose.yml)
- [Langfuse health endpoints](https://langfuse.com/self-hosting/configuration/health-readiness-endpoints)
- [Model và revision](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)

## Apple Silicon và provider đã nghiệm thu

vLLM amd64 không sẵn sàng trên Rosetta; override ARM64 dùng Sentence Transformers native, cùng model/revision 384 chiều, offline và chỉ truy cập qua LiteLLM. Giá Gemini hiện cấu hình USD/token: input 0.00000030, output 0.00000250; đây là ước tính theo bảng giá, không khẳng định số tiền thực bị trừ ở free tier. `drop_params` bỏ temperature không được Gemini hỗ trợ.

Redis của Langfuse dùng `REDIS_SOCKET_TIMEOUT_MS=0` để socket watchdog không cắt kết nối queue đang chờ; vẫn giữ healthcheck và xác thực Redis. Cấu hình theo [tài liệu Langfuse](https://langfuse.com/self-hosting/configuration).

`make up` giờ bootstrap đầy đủ CDC/Gold/serving và tài liệu sau khi service healthy, nên `make up && make test` không phụ thuộc việc chờ DAG lần đầu. `scripts/verify-clean.py` lưu commit nguồn, xác minh namespace volume chưa tồn tại rồi kiểm clone sạch; volume cũ được giữ. `scripts/collect-runtime.py` đo RAM/CPU/health, runtime sandbox và spend theo virtual key, không lưu secret.
