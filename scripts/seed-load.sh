#!/bin/sh
# Nạp seed vào Postgres (dùng khi volume đã có mà bảng rỗng). Lần đầu: seed.sql đã được mount vào init.
set -eu
docker compose -p vin-day28 exec -T postgres psql -U postgres -d capstone -v ON_ERROR_STOP=1 < seed/out/seed.sql
