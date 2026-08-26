import asyncio
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import List, Optional
from sqlalchemy import create_engine, Column, Integer, Float, String
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session

import io
import csv
from fastapi.responses import StreamingResponse
from geoalchemy2 import Geometry
from geoalchemy2.shape import to_shape

# ==========================================
# PHẦN 1: CẤU HÌNH CƠ SỞ DỮ LIỆU POSTGIS
# ==========================================
# File CSDL sẽ được tạo tại thư mục hiện tại với tên uav_telemetry.db
SQLALCHEMY_DATABASE_URL = "postgresql://postgres:123456@localhost:5432/uav_telemetry"
# Lệnh check_same_thread=False chỉ dùng riêng cho SQLite
engine = create_engine(SQLALCHEMY_DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# ==========================================
# PHẦN 2: ĐỊNH NGHĨA BẢNG TRONG CSDL (Model)
# ==========================================
class TelemetryRecord(Base):
    __tablename__ = "telemetry_data" # Tên bảng trong CSDL
    
    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(String, index=True)
    geom = Column(Geometry(geometry_type='POINT', srid=4326))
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
# Cấu hình CORS để mở cửa cho mạng LAN (TV4) kết nối
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Chấp nhận mọi IP gọi tới
    allow_credentials=True,
    allow_methods=["*"],  # Cho phép mọi phương thức HTTP (GET, POST,...)
    allow_headers=["*"],
)
# ----------------------------------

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

# ==========================================
# PHẦN 4: API TIẾP NHẬN & GHI CSDL (Cập nhật)
# ==========================================
@app.post("/api/telemetry")
async def receive_telemetry(data: TelemetryData, db: Session = Depends(get_db)):
    # 1. Ghi vào CSDL PostGIS
    db_record = TelemetryRecord(
        timestamp=data.timestamp,
        # Đóng gói tọa độ thành chuỗi WKT (Well-Known Text) để đưa vào PostGIS
        geom=f"SRID=4326;POINT({data.lon} {data.lat})", 
        alt=data.alt,
        fix_status=data.fix_status,
        num_sats=data.num_sats
    )
    db.add(db_record)
    db.commit() # Chốt lưu vào ổ cứng
    db.refresh(db_record)
    
    # 2. Đóng gói dữ liệu vừa nhận thành JSON để phát Live
    live_data = {
        "id": db_record.id,
        "lat": data.lat, # Lấy trực tiếp từ gói tin gửi đến thay vì db_record
        "lon": data.lon,
        "alt": data.alt,
        "timestamp": data.timestamp,
        "fix_status": data.fix_status,
        "num_sats": data.num_sats
    }
    
    # 3. Phát sóng trực tiếp cho tất cả các giao diện đang mở
    await manager.broadcast(live_data)

    return {
        "status": "success",
        "message": "Đã nhận, lưu PostGIS và phát sóng thành công",
        "data_id": db_record.id
    }

@app.get("/api/telemetry")
async def get_all_telemetry(
    start_time: Optional[str] = None, 
    end_time: Optional[str] = None, 
    db: Session = Depends(get_db)
):
    """Lấy dữ liệu quỹ đạo, bóc tách tọa độ từ PostGIS"""
    query = db.query(TelemetryRecord)
    if start_time:
        query = query.filter(TelemetryRecord.timestamp >= start_time)
    if end_time:
        query = query.filter(TelemetryRecord.timestamp <= end_time)
        
    records = query.all()
    results = []
    
    for r in records:
        point = to_shape(r.geom) # Giải mã cột geom
        results.append({
            "id": r.id,
            "timestamp": r.timestamp,
            "lat": point.y, # Lấy Vĩ độ
            "lon": point.x, # Lấy Kinh độ
            "alt": r.alt,
            "fix_status": r.fix_status,
            "num_sats": r.num_sats
        })
        
    return {"total_records": len(results), "data": results}

@app.get("/api/telemetry/geojson")
async def get_telemetry_geojson(db: Session = Depends(get_db)):
    """Xuất dữ liệu quỹ đạo theo chuẩn bản đồ GeoJSON cho TV4"""
    records = db.query(TelemetryRecord).all()
    features = []
    
    for r in records:
        point = to_shape(r.geom)
        feature = {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [point.x, point.y, r.alt] # [Kinh độ, Vĩ độ, Độ cao]
            },
            "properties": {
                "id": r.id,
                "timestamp": r.timestamp,
                "fix_status": r.fix_status,
                "num_sats": r.num_sats
            }
        }
        features.append(feature)
        
    return {"type": "FeatureCollection", "features": features}

@app.get("/api/telemetry/csv")
async def export_telemetry_csv(
    start_time: Optional[str] = None, 
    end_time: Optional[str] = None, 
    db: Session = Depends(get_db)
):
    """Xuất dữ liệu quỹ đạo ra file CSV để tải về"""
    query = db.query(TelemetryRecord)
    if start_time:
        query = query.filter(TelemetryRecord.timestamp >= start_time)
    if end_time:
        query = query.filter(TelemetryRecord.timestamp <= end_time)
        
    records = query.all()
    stream = io.StringIO()
    csv_writer = csv.writer(stream)
    csv_writer.writerow(["ID", "Thoi gian (Timestamp)", "Vi do (Lat)", "Kinh do (Lon)", "Do cao (Alt)", "Trang thai Fix", "So ve tinh"])
    
    for r in records:
        point = to_shape(r.geom)
        csv_writer.writerow([r.id, r.timestamp, point.y, point.x, r.alt, r.fix_status, r.num_sats])
        
    stream.seek(0)
    response = StreamingResponse(iter([stream.getvalue()]), media_type="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=uav_telemetry_export.csv"
    return response

@app.get("/api/telemetry/stats")
async def get_telemetry_stats(db: Session = Depends(get_db)):
    """Thống kê tổng quan dữ liệu toàn bộ phiên bay"""
    records = db.query(TelemetryRecord).all()
    if not records:
        return {"status": "empty", "message": "Chưa có dữ liệu bay nào trong hệ thống"}
        
    total = len(records)
    first_time = records[0].timestamp
    last_time = records[-1].timestamp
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
        records = db.query(TelemetryRecord).order_by(TelemetryRecord.timestamp).all()
        if not records:
            await websocket.send_json({"message": "Hệ thống trống, không có dữ liệu để phát lại"})
            await websocket.close()
            return

        await websocket.send_json({"message": f"Bắt đầu phát lại {len(records)} điểm tọa độ..."})
        
        for r in records:
            point = to_shape(r.geom)
            playback_data = {
                "id": r.id,
                "lat": point.y,
                "lon": point.x,
                "alt": r.alt,
                "timestamp": r.timestamp,
                "type": "playback"
            }
            await websocket.send_json(playback_data)
            await asyncio.sleep(1) 
            
        await websocket.send_json({"message": "Đã phát lại xong toàn bộ chuyến bay!"})
        await websocket.close()
    except WebSocketDisconnect:
        pass
