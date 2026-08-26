import requests
import time
from datetime import datetime, timezone

# URL Backend của bạn
API_URL = "http://localhost:8000/api/telemetry"
FILE_PATH = "field_survey_20260821_105230.txt" # Đổi tên file cho đúng với file của Quyết

print("Bắt đầu đọc file và phát sóng dữ liệu RTK mô phỏng...")

with open(FILE_PATH, 'r', encoding='utf-16') as f:
    for line in f:
        line = line.strip()
        
        # Chỉ lấy những dòng có tọa độ RTK-FIX
        if line.startswith("[RTK-FIX]"):
            # Tách chuỗi để lấy dữ liệu
            parts = line.split('|')
            try:
                lat_str = parts[0].split('Lat:')[1].strip()
                lon_str = parts[1].split('Lon:')[1].strip()
                sats_str = parts[2].split('Common Sats:')[1].strip()
                
                # Đóng gói chuẩn ICD cho Backend của TV5
                payload = {
                    "timestamp": datetime.now(timezone.utc).isoformat(), # Tự động tạo thời gian thực
                    "lat": float(lat_str),
                    "lon": float(lon_str),
                    "alt": 15.0, # Mock tạm độ cao 15m vì log không có
                    "fix_status": 1, # 1 tương ứng với trạng thái FIX
                    "num_sats": int(sats_str)
                }
                
                # Bắn dữ liệu lên Backend
                response = requests.post(API_URL, json=payload)
                print(f"Đã gửi tọa độ: {payload['lat']}, {payload['lon']} - HTTP {response.status_code}")
                
            except Exception as e:
                print(f"Lỗi parse dữ liệu: {e}")
            
            # Chờ 1 giây để giả lập luồng chạy thực tế 1Hz
            time.sleep(1)

print("Đã phát lại xong toàn bộ chuyến bay!")