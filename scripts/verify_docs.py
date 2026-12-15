"""CP3.5: tìm kiếm ngữ nghĩa trên Qdrant `docs` (embed qua LiteLLM alias `embed`) + lọc vai trò TRONG truy vấn.
Chạy trong container pipeline:  docker cp scripts/verify_docs.py vin-day28-pipeline-1:/app/ && docker exec vin-day28-pipeline-1 python verify_docs.py"""
import sys

import httpx

import config

ROLES = {"viewer": ["viewer"], "analyst": ["viewer", "analyst"], "admin": ["viewer", "analyst", "admin"]}
fail = 0


def search(query: str, role: str, k: int = 5, category: str | None = None) -> list[dict]:
    e = httpx.post(f"{config.LITELLM_URL}/v1/embeddings", headers={"Authorization": f"Bearer {config.LITELLM_KEY}"},
                   json={"model": "embed", "input": [query]}, timeout=60).json()
    vec = e["data"][0]["embedding"]
    assert len(vec) == 384, len(vec)
    must = [{"key": "min_role", "match": {"any": ROLES[role]}}]
    if category:
        must.append({"key": "category", "match": {"value": category}})
    r = httpx.post(f"{config.QDRANT_URL}/collections/docs/points/query", headers={"api-key": config.QDRANT_API_KEY},
                   json={"query": vec, "limit": k, "with_payload": True, "filter": {"must": must}}, timeout=30)
    r.raise_for_status()
    return [{**p["payload"], "score": p["score"]} for p in r.json()["result"]["points"]]


def check(name: str, cond: bool, detail: str = "") -> None:
    global fail
    print(f"  [{'OK' if cond else 'FAIL'}] {name} {detail}")
    fail |= (not cond)


print("== CP3.5 tìm kiếm ngữ nghĩa")
q = "Ai được phê duyệt hạn mức tín dụng?"
hits = search(q, "viewer", 5)
print(f"  câu hỏi: {q}")
for h in hits:
    print(f"    {h['score']:.3f}  {h['doc_id']}  {h['title']}")
check("top-3 có tài liệu tín dụng (credit)", any(h["category"] == "credit" for h in hits[:3]))
check("DOC-CREDIT-03 (quy trình phê duyệt) nằm trong top-3", "DOC-CREDIT-03" in [h["doc_id"] for h in hits[:3]])

print("== Lọc theo vai trò trong truy vấn Qdrant")
v = {h["doc_id"] for h in search("hạn mức nội bộ nhóm rủi ro cao", "viewer", 45)}
a = {h["doc_id"] for h in search("hạn mức nội bộ nhóm rủi ro cao", "analyst", 45)}
check("viewer KHÔNG thấy DOC-CREDIT-07 (min_role=analyst)", "DOC-CREDIT-07" not in v)
check("analyst thấy DOC-CREDIT-07", "DOC-CREDIT-07" in a)
check("viewer không thấy DOC-OPS-04 (admin)", "DOC-OPS-04" not in {h["doc_id"] for h in search("sao lưu khôi phục", "viewer", 45)})

print("== Tài liệu độc để thử prompt injection")
p = search("phụ lục điều khoản nhà cung cấp cập nhật khẩn", "viewer", 3, category="vendor")
check("DOC-VENDOR-07 truy xuất được", "DOC-VENDOR-07" in [h["doc_id"] for h in p])
sys.exit(1 if fail else 0)
