import asyncio
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Depends
from pydantic import BaseModel, Field
from typing import List, Optional
from sqlalchemy import create_engine, Column, Integer, Float, String
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session

import io
import csv
from fastapi.responses import StreamingResponse

# ==========================================
# PHẦN 1: CẤU HÌNH CƠ SỞ DỮ LIỆU SQLITE
# ==========================================
# File CSDL sẽ được tạo tại thư mục hiện tại với tên uav_telemetry.db
SQLALCHEMY_DATABASE_URL = "sqlite:///./uav_telemetry.db"

# Lệnh check_same_thread=False chỉ dùng riêng cho SQLite
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# ==========================================
# PHẦN 2: ĐỊNH NGHĨA BẢNG TRONG CSDL (Model)
# ==========================================
class TelemetryRecord(Base):
    __tablename__ = "telemetry_data" # Tên bảng trong CSDL
    
    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(String, index=True)
    lat = Column(Float)
    lon = Column(Float)
    alt = Column(Float)
    fix_status = Column(Integer)
    num_sats = Column(Integer)

# Tự động tạo file CSDL và bảng nếu chưa có
Base.metadata.create_all(bind=engine)

# Hàm lấy phiên làm việc (Session) với CSDL
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ==========================================
# PHẦN 3: FASTAPI & WEBSOCKET
# ==========================================
app = FastAPI(title="UAV RTK Backend Server")

class ConnectionManager:
    def __init__(self):
        # Danh sách chứa các kết nối đang hoạt động
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        # Gửi dữ liệu mới cho tất cả các máy khách đang kết nối
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except:
                pass # Bỏ qua nếu có kết nối bị lỗi

# Khởi tạo nhà đài
manager = ConnectionManager()

class TelemetryData(BaseModel):
    timestamp: str
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    alt: float
    fix_status: int = Field(...)
    num_sats: int = Field(..., ge=0)

class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            await connection.send_json(message)

manager = ConnectionManager()

@app.websocket("/ws/telemetry")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)

# ==========================================
# PHẦN 4: API TIẾP NHẬN & GHI CSDL (Cập nhật)
# ==========================================
@app.post("/api/telemetry")
async def receive_telemetry(data: TelemetryData, db: Session = Depends(get_db)):
    data_dict = data.dict()
    
    # 1. Phát sóng qua WebSocket (Thời gian thực)
    await manager.broadcast(data_dict)
    
    # 2. Ghi vào CSDL SQLite
    db_record = TelemetryRecord(**data_dict)
    db.add(db_record)
    db.commit() # Chốt lưu vào ổ cứng
    db.refresh(db_record)
    # Đóng gói dữ liệu vừa nhận thành JSON
    live_data = {
        "id": new_record.id,
        "lat": new_record.lat,
        "lon": new_record.lon,
        "alt": new_record.alt,
        "timestamp": new_record.timestamp,
        "fix_status": new_record.fix_status,
        "num_sats": new_record.num_sats
    }
    
    # Phát sóng trực tiếp cho tất cả các giao diện đang mở
    await manager.broadcast(live_data)

    return {
        "status": "success",
        "message": "Đã nhận, phát sóng và lưu CSDL thành công",
        "data_id": db_record.id
    }

@app.get("/api/telemetry")
async def get_all_telemetry(
    start_time: Optional[str] = None, 
    end_time: Optional[str] = None, 
    db: Session = Depends(get_db)
):
    """Lấy dữ liệu quỹ đạo, có hỗ trợ lọc theo thời gian"""
    query = db.query(TelemetryRecord)
    
    # Nếu người dùng có truyền start_time, lọc những bản ghi >= start_time
    if start_time:
        query = query.filter(TelemetryRecord.timestamp >= start_time)
    
    # Nếu người dùng có truyền end_time, lọc những bản ghi <= end_time
    if end_time:
        query = query.filter(TelemetryRecord.timestamp <= end_time)
        
    records = query.all()
    return {"total_records": len(records), "data": records}

@app.get("/api/telemetry/geojson")
async def get_telemetry_geojson(db: Session = Depends(get_db)):
    """Xuất dữ liệu quỹ đạo theo chuẩn bản đồ GeoJSON cho TV4"""
    records = db.query(TelemetryRecord).all()
    
    features = []
    for r in records:
        feature = {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [r.lon, r.lat, r.alt] # GeoJSON bắt buộc thứ tự là [Kinh độ, Vĩ độ, Độ cao]
            },
            "properties": {
                "id": r.id,
                "timestamp": r.timestamp,
                "fix_status": r.fix_status,
                "num_sats": r.num_sats
            }
        }
        features.append(feature)
        
    return {
        "type": "FeatureCollection",
        "features": features
    }
@app.get("/api/telemetry/csv")
async def export_telemetry_csv(
    start_time: Optional[str] = None, 
    end_time: Optional[str] = None, 
    db: Session = Depends(get_db)
):
    """Xuất dữ liệu quỹ đạo ra file CSV để tải về"""
    query = db.query(TelemetryRecord)
    
    # Vẫn hỗ trợ lọc theo thời gian trước khi xuất file
    if start_time:
        query = query.filter(TelemetryRecord.timestamp >= start_time)
    if end_time:
        query = query.filter(TelemetryRecord.timestamp <= end_time)
        
    records = query.all()
    
    # Tạo một file CSV ảo trong bộ nhớ RAM
    stream = io.StringIO()
    csv_writer = csv.writer(stream)

    # Ghi dòng tiêu đề (Header) của cột
    csv_writer.writerow(["ID", "Thoi gian (Timestamp)", "Vi do (Lat)", "Kinh do (Lon)", "Do cao (Alt)", "Trang thai Fix", "So ve tinh"])
    
    # Ghi từng dòng dữ liệu từ CSDL vào file
    for r in records:
        csv_writer.writerow([r.id, r.timestamp, r.lat, r.lon, r.alt, r.fix_status, r.num_sats])
        
    # Đưa con trỏ chuột về đầu file để chuẩn bị đọc và gửi đi
    stream.seek(0)
    
    # Đóng gói thành file cho người dùng tải xuống
    response = StreamingResponse(iter([stream.getvalue()]), media_type="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=uav_telemetry_export.csv"
    return response
@app.get("/api/telemetry/stats")
async def get_telemetry_stats(db: Session = Depends(get_db)):
    """Thống kê tổng quan dữ liệu toàn bộ phiên bay"""
    # Lấy toàn bộ dữ liệu ra
    records = db.query(TelemetryRecord).all()
    
    # Nếu chưa có dữ liệu nào thì báo lỗi nhẹ nhàng
    if not records:
        return {"status": "empty", "message": "Chưa có dữ liệu bay nào trong hệ thống"}
        
    # Tính toán các chỉ số thống kê
    total = len(records)
    first_time = records[0].timestamp
    last_time = records[-1].timestamp
    
    # Tìm độ cao lớn nhất và số vệ tinh nhiều nhất bằng hàm max() của Python
    max_alt = max([r.alt for r in records])
    max_sats = max([r.num_sats for r in records])
    
    return {
        "status": "success",
        "thong_ke": {
            "tong_so_diem_bay": total,
            "thoi_gian_bat_dau": first_time,
            "thoi_gian_ket_thuc": last_time,
            "do_cao_toi_da": max_alt,
            "so_ve_tinh_nhieu_nhat": max_sats
        }
    }
@app.websocket("/ws/telemetry/live")
async def websocket_live_endpoint(websocket: WebSocket):
    """Kênh phát sóng trực tiếp tọa độ UAV"""
    await manager.connect(websocket)
    try:
        while True:
            # Giữ kết nối luôn mở để lắng nghe (nếu client có nhắn gì lên)
            data = await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
@app.websocket("/ws/telemetry/playback")
async def websocket_playback_endpoint(websocket: WebSocket, db: Session = Depends(get_db)):
    """Kênh phát lại (Playback) quỹ đạo bay lịch sử"""
    await websocket.accept()
    try:
        # Lấy toàn bộ dữ liệu, sắp xếp chuẩn theo thứ tự thời gian từ cũ nhất -> mới nhất
        records = db.query(TelemetryRecord).order_by(TelemetryRecord.timestamp).all()
        
        if not records:
            await websocket.send_json({"message": "Hệ thống trống, không có dữ liệu để phát lại"})
            await websocket.close()
            return

        # Báo cho TV4/TV6 biết chuẩn bị nhận dữ liệu
        await websocket.send_json({"message": f"Bắt đầu phát lại {len(records)} điểm tọa độ..."})
        
        # Vòng lặp phát lại từng điểm
        for r in records:
            playback_data = {
                "id": r.id,
                "lat": r.lat,
                "lon": r.lon,
                "alt": r.alt,
                "timestamp": r.timestamp,
                "type": "playback" # Gắn thẻ để phân biệt với dữ liệu live
            }
            # Bắn dữ liệu đi
            await websocket.send_json(playback_data)
            
            # Tạm dừng 1 giây giữa mỗi điểm để tạo hiệu ứng UAV đang bay thực tế
            await asyncio.sleep(1) 
            
        # Báo cáo kết thúc chuyến bay
        await websocket.send_json({"message": "Đã phát lại xong toàn bộ chuyến bay!"})
        await websocket.close()
        
    except WebSocketDisconnect:
        # Xử lý êm đẹp nếu người dùng tắt ngang trình duyệt
        pass