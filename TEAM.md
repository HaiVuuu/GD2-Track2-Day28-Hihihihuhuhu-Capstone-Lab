# TEAM

| Họ tên | MSSV | GitHub | Vai chính | Vai phụ |
|---|---|---|---|---|
| Nguyễn Đình Vũ Hải | 2A202603820 | [@HaiVuuu](https://github.com/HaiVuuu) | Agent, MCP/A2A, Sandbox & Security (`agent-api`, 3 MCP server, `research-agent`, `sandbox-runner`, JWT/RBAC 2 lớp) | Bộ test chấp nhận (`make test`, 10 cases) |
| Vũ Tiến Hùng | 2A202603882 | [@hungvueducation-hash](https://github.com/hungvueducation-hash) | Data, CDC & Lakehouse (Postgres/roles/schema, bộ sinh dữ liệu & 40 tài liệu, Debezium/Kafka, MinIO, Delta `pipeline`, Contract/Lineage, Airflow) | RAG & Embedding (`qdrant`, `vllm-embedding`, `make models`) |
| Nguyễn Đình Minh | 2A202603867 | [@minhh25](https://github.com/minhh25) | Platform & Observability (Docker Compose 4 profile/mạng/healthcheck, `init-env`, `Makefile`, Prometheus/SLO, Grafana, Langfuse/ClickHouse/Redis) | LiteLLM Gateway (`llm`/`embed`/`/mcp`), tích hợp `CP7` & báo cáo (`submission/REPORT.md`) |

> Chi tiết đầu việc, hợp đồng giao diện và lộ trình theo từng checkpoint xem tại [TASK.md](TASK.md).

Vai gợi ý (nhóm 3 người gộp bớt, nhóm 6 người tách riêng):
- **Platform**: compose, mạng, volume, healthcheck, `make up`, secret/env.
- **Data**: Postgres, dữ liệu mẫu, Debezium, Kafka, Airflow, Delta, contract, lineage, Qdrant.
- **Gateway/Tools**: LiteLLM, JWT/RBAC, 3 MCP server, A2A research agent.
- **Agent**: Agent API, bộ nhớ, duyệt người, idempotency, prompt, sandbox-runner.
- **Observability**: Prometheus, SLO, Grafana, Langfuse, bộ test chấp nhận.
- **Tích hợp/Báo cáo** (nhóm lớn): `make up`/`make test`, báo cáo, demo.
