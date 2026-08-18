# Phân hệ Backend API & WebSocket - Giám sát UAV
*Tác giả: Hoàng Ngọc Duy (MSSV: 20223931) - Thành viên 5 (Khối Ứng dụng)*

## 1. Môi trường và Yêu cầu
- Python 3.9+
- Các thư viện cốt lõi: FastAPI, Uvicorn, SQLAlchemy

## 2. Hướng dẫn cài đặt cục bộ
1. Cài đặt các thư viện cần thiết:
   `pip install -r requirements.txt`
2. Khởi chạy Server:
   `uvicorn main:app --reload`
3. Truy cập tài liệu API (Swagger UI): `http://localhost:8000/docs`

## 3. Các luồng dữ liệu chính
- **REST API:** `POST /api/telemetry` (Nhận dữ liệu) | `GET /api/telemetry/geojson` (Xuất bản đồ)
- **WebSocket:** `ws://localhost:8000/ws/telemetry/live` (Phát sóng trực tiếp)

## 4. Kết nối Cơ sở dữ liệu PostGIS (Phối hợp TV3)
Mặc định hệ thống sử dụng bản test nhẹ là SQLite (`uav_telemetry.db`). Khi chạy tích hợp chính thức trên cùng một máy, cần kết nối vào hệ quản trị PostgreSQL do TV3 thiết lập.

**Cách chuyển đổi:**
1. Yêu cầu TV3 cài đặt PostgreSQL/PostGIS và tạo CSDL trên máy đang chạy demo.
2. Mở file `main.py`.
3. Thay thế biến `SQLALCHEMY_DATABASE_URL` thành chuỗi kết nối Localhost của TV3:
   `SQLALCHEMY_DATABASE_URL = "postgresql://<user>:<password>@localhost:5432/<database_name>"`
4. Khởi động lại Server Backend bằng lệnh `uvicorn` để hệ thống tự động lưu tọa độ vào PostGIS.

## 5. Hướng dẫn chạy Tích hợp End-to-End
Để kiểm thử toàn bộ hệ thống từ mô phỏng đến giao diện, các thành viên thực hiện theo thứ tự sau trên cùng một máy tính (Localhost):

- **Bước 1 (TV5 - Backend):** Khởi chạy server Backend như Hướng dẫn ở mục 2. Đảm bảo Terminal không báo lỗi.
- **Bước 2 (TV4 & TV6 - Web GIS):** Mở file giao diện bản đồ trên trình duyệt. Đảm bảo mã nguồn Frontend đã kết nối thành công tới luồng WebSocket tại `ws://localhost:8000/ws/telemetry/live`.

- **Bước 3 (TV1 & TV2 - Khối RTK):** Khởi chạy kịch bản Python sinh dữ liệu mô phỏng. Đảm bảo script đã được cấu hình để bắn tọa độ liên tục (HTTP POST) vào địa chỉ: `http://localhost:8000/api/telemetry`.

- **Bước 4 (Săn lỗi & Nghiệm thu):** TV5 giám sát Terminal xem các gói tin trả về trạng thái `200 OK` hay không. Nhóm tiến hành quan sát chấm UAV di chuyển trên bản đồ và dùng OBS Studio quay lại màn hình toàn bộ quá trình để lập biên bản nghiệm thu.