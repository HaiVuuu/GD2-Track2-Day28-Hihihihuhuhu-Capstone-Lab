#!/usr/bin/env python3
"""Bộ sinh dữ liệu XÁC ĐỊNH cho capstone Day 28.

Cùng SEED -> cùng bytes. Chạy:  python seed/generate.py [--seed 28] [--out seed/out]
Sinh ra: seed.sql (nạp Postgres), docs.json (40+ tài liệu chính sách), CHECKSUM.
Chỉ dùng thư viện chuẩn, không đọc đồng hồ hệ thống.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from seed.policy_docs import build_docs  # chạy từ gốc repo: python -m seed.generate
except ImportError:  # chạy trực tiếp: python seed/generate.py
    from policy_docs import build_docs  # type: ignore

N_ACCOUNTS, N_ORDERS, N_REQUESTS = 200, 2000, 300
CAPS = {"sme": 400_000_000, "mid": 2_000_000_000, "enterprise": 10_000_000_000}
MILLION = 1_000_000
BASE_TS = datetime(2026, 11, 1, 0, 0, 0, tzinfo=timezone.utc)  # mốc cố định, không dùng now()

REGIONS = ["Hà Nội", "Hải Phòng", "Đà Nẵng", "Khánh Hòa", "Đắk Lắk", "TP. Hồ Chí Minh", "Bình Dương", "Cần Thơ"]
FORMS = ["Công ty TNHH", "Công ty Cổ phần", "Công ty TNHH MTV", "Tập đoàn"]
SECTORS = ["Thực phẩm", "Dệt may", "Vận tải", "Xây dựng", "Cơ khí", "Nông sản", "Thủy sản", "Điện tử", "Logistics",
           "Bao bì", "Dược phẩm", "Nội thất", "Du lịch", "Phân bón", "Thương mại", "Công nghệ", "Vật liệu", "Giáo dục"]
NAMES = ["An Phát", "Bình Minh", "Cửu Long", "Đại Việt", "Đông Á", "Gia Hưng", "Hải Âu", "Hoàng Long", "Hưng Thịnh",
         "Kim Long", "Lam Sơn", "Minh Khang", "Nam Việt", "Ngọc Lan", "Phú Thịnh", "Phương Nam", "Quang Minh",
         "Sao Mai", "Song Hồng", "Tân Hiệp", "Thái Bình", "Thành Công", "Thiên Long", "Trường An", "Việt Tiến",
         "Vạn Phúc", "Xuân Mai", "Yên Bái", "Hồng Hà", "Tây Nguyên", "Đại Dương", "Bảo An", "Cát Tường", "Đức Thành"]
REASONS = [
    "Mở rộng đơn hàng mùa cao điểm cuối năm", "Bổ sung vốn lưu động để nhập nguyên liệu",
    "Tăng hạn mức để ký hợp đồng cung ứng mới", "Chuẩn bị chương trình khuyến mại quý tới",
    "Đầu tư thêm kho vận cho khu vực miền Trung", "Thanh toán sớm cho nhà cung cấp để hưởng chiết khấu",
    "Tăng quy mô đặt hàng theo kế hoạch năm", "Mở thêm điểm bán tại khu vực mới",
]


def ts(rng: random.Random, max_days: int = 40) -> str:
    t = BASE_TS + timedelta(seconds=rng.randrange(max_days * 86400))
    return t.strftime("%Y-%m-%d %H:%M:%S+00")


def q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def generate(seed: int) -> tuple[str, list[dict]]:
    rng = random.Random(seed)
    out: list[str] = ["-- Sinh tự động bởi seed/generate.py (seed=%d). KHÔNG sửa tay." % seed, "BEGIN;"]

    # --- accounts ---
    names: set[str] = set()
    accounts: list[dict] = []
    for i in range(N_ACCOUNTS):
        while True:
            nm = f"{rng.choice(FORMS)} {rng.choice(SECTORS)} {rng.choice(NAMES)}"
            if nm not in names:
                names.add(nm)
                break
        seg = rng.choices(["sme", "mid", "enterprise"], weights=[60, 30, 10])[0]
        cap = CAPS[seg]
        credit = rng.randrange(cap // 10 // MILLION, cap // MILLION + 1) * MILLION
        accounts.append({
            "id": f"C-{1001 + i}", "name": nm, "region": REGIONS[i % len(REGIONS)] if i < 8 else rng.choice(REGIONS),
            "segment": seg, "status": rng.choices(["active", "paused", "pending"], weights=[85, 8, 7])[0],
            "credit": min(credit, cap), "ts": ts(rng),
        })
    out.append("INSERT INTO crm.accounts (id, display_name, region, segment, status, credit_vnd, updated_at) VALUES")
    out.append(",\n".join(
        f"({q(a['id'])},{q(a['name'])},{q(a['region'])},{q(a['segment'])},{q(a['status'])},{a['credit']},{q(a['ts'])})"
        for a in accounts) + ";")

    # --- orders ---
    rows = []
    for i in range(N_ORDERS):
        a = rng.choice(accounts)
        hi = {"sme": 300, "mid": 1500, "enterprise": 8000}[a["segment"]]
        amount = rng.randrange(5, hi) * MILLION
        status = rng.choices(["draft", "confirmed", "paid"], weights=[20, 35, 45])[0]
        rows.append(f"({q('O-%d' % (100001 + i))},{q(a['id'])},{amount},{q(status)},{q(ts(rng))})")
    out.append("INSERT INTO erp.orders (id, account_id, amount_vnd, status, updated_at) VALUES")
    out.append(",\n".join(rows) + ";")

    # --- credit requests (id R-2001.. để không đụng id R-<7 chữ số> do mcp-actions sinh) ---
    rows = []
    for i in range(N_REQUESTS):
        a = rng.choice(accounts)
        amount = rng.randrange(10, CAPS[a["segment"]] // MILLION // 2 + 11) * MILLION
        status = rng.choices(["submitted", "approved", "rejected"], weights=[30, 50, 20])[0]
        key = "seed-" + hashlib.sha256(f"{seed}:{i}".encode()).hexdigest()[:24]
        rows.append(f"({q('R-%d' % (2001 + i))},{q(a['id'])},{amount},{q(rng.choice(REASONS))},{q(status)},{q(key)},{q(ts(rng))})")
    out.append("INSERT INTO erp.credit_requests (id, account_id, requested_vnd, reason, status, idempotency_key, updated_at) VALUES")
    out.append(",\n".join(rows) + ";")
    out.append("COMMIT;")
    return "\n".join(out) + "\n", build_docs()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=28)
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    args = ap.parse_args()
    sql, docs = generate(args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sql_b = sql.encode("utf-8")
    docs_b = (json.dumps(docs, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    (out / "seed.sql").write_bytes(sql_b)
    (out / "docs.json").write_bytes(docs_b)
    digest = hashlib.sha256(sql_b + docs_b).hexdigest()
    (out / "CHECKSUM").write_text(f"{digest}  seed={args.seed}\n", encoding="utf-8")
    print(f"seed={args.seed} accounts={N_ACCOUNTS} orders={N_ORDERS} requests={N_REQUESTS} docs={len(docs)} sha256={digest}")


if __name__ == "__main__":
    main()
