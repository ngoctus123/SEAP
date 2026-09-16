# SEAP — Hướng dẫn Triển khai & Vận hành Môi trường Linux (G1.1 & G1.3 Runbook)

**Tài liệu:** `deploy/RUNBOOK_LINUX.md`  
**Phiên bản:** 2.0.0 (Native WSL2 Debian 12 & Docker Baseline)  
**Mục tiêu:** Cung cấp quy trình tái lập đầy đủ, kiểm chứng độc lập trên môi trường Linux Native (WSL2 Debian 12) và quy chuẩn đối chiếu với baseline Docker / Production.

---

## 1. Bảng Đối chiếu Phiên bản: Planned (Docker Baseline) vs Observed (Native WSL2)

| Thành phần | Planned (Docker Baseline) | Observed (Native WSL2 Host) | Giới hạn Công nhận & Đánh giá Kỹ thuật |
| :--- | :--- | :--- | :--- |
| **Hệ điều hành / Distro** | `python:3.11.9-slim-bookworm` (Docker) | `Debian GNU/Linux 12 (bookworm)` (WSL2) | **Tương thích**: Cùng nhân Debian 12 (glibc 2.36). Kernel WSL2 `5.10.16.3-microsoft-standard-WSL2`. |
| **Python Runtime** | CPython `3.11.9` | CPython `3.11.2` (`/usr/bin/python3.11`) | **Hợp lệ**: Thỏa mãn dải yêu cầu `requires-python = ">=3.11,<3.12"` trong `pyproject.toml`. Chênh lệch patch 3.11.2 vs 3.11.9 không gây sai khác ABI hay cú pháp. |
| **PostgreSQL Engine** | PostgreSQL `16.4-alpine` | PostgreSQL `16.15-1.pgdg12+2` (Debian PGDG) | **Tương thích hoàn toàn**: Cùng PostgreSQL major 16. Cluster khởi tạo với encoding `UTF8`, locale `en_US.UTF-8`, extension `pgcrypto` được kích hoạt. |
| **RabbitMQ Broker** | RabbitMQ `3.13.7-management-alpine` | RabbitMQ `3.10.8-1.1` (Debian standard) | **Tương thích giao thức**: Cùng tuân thủ chuẩn AMQP 0-9-1. Erlang/OTP `25.2.3`. Phục vụ đầy đủ queue declaration và message exchange. |
| **Driver DB (Ingestion)** | `asyncpg==0.30.0` | `asyncpg==0.30.0` | Driver phi đồng bộ cho FastAPI HTTP ingestion. |
| **Driver DB (DDL/Worker)**| `psycopg2-binary==2.9.10` | `psycopg2-binary==2.9.10` | Driver đồng bộ cho Celery worker và Alembic migration. |
| **Tài nguyên Khống chế** | Docker resource limits (2 CPU, 2 GB) | `.wslconfig` (`memory=2GB`, `processors=2`, `swap=2GB`) | Khống chế nghiêm ngặt cấp ảo hóa phần cứng Windows Host. |

> [!NOTE]
> Môi trường Native WSL2 Debian 12 được công nhận chính thức cho mục đích phát triển, kiểm thử integration và demo nội bộ G1.1–G1.3. Baseline Docker Compose giữ nguyên vai trò quy chuẩn đóng gói phân phối và CI/CD độc lập.

---

## 2. Cảnh báo Quan trọng về An toàn Dữ liệu & Phân quyền Database

> [!IMPORTANT]
> 1. **Tuyệt đối không chạy migration mặc định lên database vận hành (`seap`)**: Lệnh `alembic upgrade head` chỉ được chạy thông qua test harness hoặc sau khi đã cấu hình tường minh schema cô lập.
> 2. **PostgreSQL Roles là đối tượng cấp Cluster (Cluster-level Objects)**:
>    Trong PostgreSQL, các role (`seap_admin`, `seap_app_role`, `seap_app_user`) tồn tại ở cấp toàn bộ cụm database (cluster-level). Việc tạo database riêng `seap_test` **KHÔNG** cô lập các role; mọi thay đổi về mật khẩu, quyền hạn role hoặc gán role sẽ ảnh hưởng toàn cluster.
> 3. **Quy tắc Phân quyền Tối thiểu (Least Privilege)**:
>    - `seap_admin`: Superuser / schema owner, chỉ dùng cho migrations DDL và harness setup/teardown.
>    - `seap_app_role`: Role nghiệp vụ của ứng dụng (`api` và `worker`), sở hữu quyền DML (`SELECT, INSERT, UPDATE, DELETE`) trên các bảng nghiệp vụ.
>    - `audit_events`: Nghiêm cấm `UPDATE`, `DELETE`, `TRUNCATE` đối với `seap_app_role` (SQLSTATE `42501`).
> 4. **An toàn Bảo mật Credentials**: Không bao giờ đưa mật khẩu thật vào tài liệu, repo commit hoặc log kiểm thử. Sử dụng biến môi trường hoặc prompt an toàn khi khởi tạo.

---

## 3. Quy trình Tái lập trên Native WSL2 Debian 12

### 3.1. Quản lý Dịch vụ Native (SysVinit / Service)

Debian 12 trên WSL2 sử dụng SysVinit để quản lý dịch vụ nền:

```bash
# PostgreSQL 16
sudo service postgresql start
sudo service postgresql status
sudo service postgresql stop

# RabbitMQ Server
sudo service rabbitmq-server start
sudo service rabbitmq-server status
sudo service rabbitmq-server stop
```

### 3.2. Khởi tạo Database & Roles (Chạy một lần khi dựng mới)

Khởi tạo database `seap_test` và các roles thông qua `psql` (thay thế mật khẩu bằng chuỗi bảo mật cục bộ của bạn):

```bash
sudo -u postgres psql << 'EOF'
-- Bật extension mã hóa
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- Tạo roles cấp cluster
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'seap_admin') THEN
        CREATE ROLE seap_admin WITH LOGIN SUPERUSER PASSWORD 'seap_admin_local_secret';
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'seap_app_role') THEN
        CREATE ROLE seap_app_role NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'seap_app_user') THEN
        CREATE USER seap_app_user WITH PASSWORD 'seap_app_dev_password_only';
        GRANT seap_app_role TO seap_app_user;
    END IF;
END $$;

-- Tạo database thử nghiệm seap_test
SELECT 'CREATE DATABASE seap_test OWNER seap_admin ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'seap_test')\gexec

\c seap_test
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
EOF
```

### 3.3. Khởi tạo RabbitMQ User & Vhost Thử nghiệm

```bash
# Tạo user cho broker
sudo rabbitmqctl add_user seap_broker 'seap_broker_local_secret' || true
sudo rabbitmqctl set_user_tags seap_broker management

# Tạo vhost riêng biệt cho kiểm thử
sudo rabbitmqctl add_vhost /seap_test || true
sudo rabbitmqctl set_permissions -p /seap_test seap_broker ".*" ".*" ".*"
```

### 3.4. Thiết lập Virtualenv Sạch & Cài đặt Dependencies

Để nghiệm thu độc lập không ảnh hưởng môi trường hiện tại:

```bash
# 1. Tạo venv sạch độc lập
python3.11 -m venv ~/.venvs/seap-g1-audit
source ~/.venvs/seap-g1-audit/bin/activate

# 2. Cài đặt toàn bộ dependencies khép kín từ lock file (48 packages)
pip install --no-cache-dir -r /mnt/g/NCKH_SEAP/deploy/requirements.lock

# 3. Cài đặt chính project ở chế độ editable không kéo dependencies ngoài lock
pip install --no-deps -e /mnt/g/NCKH_SEAP

# 4. Kiểm tra toàn vẹn phụ thuộc (bắt buộc trả về 'No broken requirements found.')
pip check
```

---

## 4. Quy trình Thực thi Kiểm thử & Thu thập Telemetry

### 4.1. Thiết lập Biến Môi trường Kết nối (Sanitized)

```bash
# Thiết lập connection string trỏ về DB và vhost test
export TEST_DATABASE_URL="postgresql://seap_admin:seap_admin_local_secret@localhost:5432/seap_test"
export TEST_CELERY_BROKER_URL="amqp://seap_broker:seap_broker_local_secret@localhost:5672//seap_test"
```

### 4.2. Chạy Unit Tests

```bash
cd /mnt/g/NCKH_SEAP
python -m unittest discover -s tests/unit -p "test_g1_*.py" -v
```

### 4.3. Chạy Integration Tests Thực tế

Bộ test integration sẽ:
1. Tạo schema cô lập dạng `seap_test_run_<uuid12>`.
2. Chạy `alembic upgrade head` lên schema cô lập.
3. Kiểm tra revision `001_g1_core_schema`, composite foreign keys, unique constraints, và least privilege.
4. Kiểm tra kết nối AMQP broker và khai báo transient queue.
5. Tự động dọn dẹp (`DROP SCHEMA CASCADE`) schema của lượt chạy và báo lỗi nếu dọn dẹp thất bại.

```bash
python -m unittest tests/integration/test_g1_pg_broker_integration.py -v
```

### 4.4. Đo đạc Telemetry Lúc Chạy Test

Sử dụng lệnh sau để lấy snapshot tài nguyên trước, trong và sau test:

```bash
# Thu thập thông số RAM & Swap
free -m

# Kiểm tra log kernel xem có sự kiện OOM hay không
dmesg | grep -i -E "oom|out of memory|killed process" || echo "No OOM events detected."

# Kiểm tra trạng thái dịch vụ sau test
sudo service postgresql status
sudo service rabbitmq-server status
```
