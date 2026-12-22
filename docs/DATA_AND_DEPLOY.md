# Dữ liệu thật và cách triển khai

Kiểm tra lần cuối: 22/12/2026.

## 1. Hệ thống gồm những gì

| Phần | Làm gì |
|---|---|
| PostGIS | Đường, nhà, hồ, công viên, địa điểm, trạm và tuyến xe buýt |
| Valhalla | Tính đường đi, khớp GPS vào đường |
| API (`app/`) | Dẫn đường, tìm kiếm, ô bản đồ (`/tiles`), kiểu bản đồ (`/style.json`), trang web (`/ui`) |
| Web (`web/`) | Bản đồ 3D, tìm kiếm, dẫn đường. Có manifest để thêm vào màn hình chính |
| Android (`android/`) | Ứng dụng native, dùng chung API và bản đồ với web |

Bản đồ nền lấy từ PostGIS của chính dự án, không gọi `tile.openstreetmap.org`.
Máy chủ đó [cấm dùng offline và tải hàng loạt](https://operations.osmfoundation.org/policies/tiles/),
nên không hợp để phát hành ứng dụng.

## 2. Dữ liệu hiện có

Đếm từ bản OSM tháng 9/2026 đang nằm trong `data/osm`:

| Loại | Số lượng | Nhận xét |
|---|---:|---|
| Đoạn đường | 347.369 | Đủ để dẫn đường |
| Có tốc độ tối đa | 6.164 | Khoảng 2%, thiếu nhiều |
| Có số làn | 11.859 | Khoảng 3% |
| Có hướng rẽ theo làn | 474 | Rất ít |
| Tòa nhà | 255.906 | Khu trung tâm khá dày |
| Tòa nhà có chiều cao hoặc số tầng thật | 14.419 | Khoảng 6%. Số còn lại đang được vẽ cao 7 m, chỉ là ước lượng |
| Mục tìm kiếm | 81.683 | Địa điểm, đường, địa chỉ, trạm |
| Camera phạt nguội | 8 | Chưa đủ để cảnh báo tin cậy |
| Trạm / tuyến xe buýt | 5.489 / 164 | Thu từ Timbus |

## 3. Lấy thêm dữ liệu ở đâu

| Cần | Nguồn | Giấy phép | Ghi chú |
|---|---|---|---|
| Đường, nhà, địa điểm | [OpenStreetMap, bản Việt Nam của Geofabrik](https://download.geofabrik.de/asia/vietnam.html) (320 MB) | [ODbL](https://www.openstreetmap.org/copyright) | Phải ghi nguồn. Cơ sở dữ liệu sửa từ OSM mà phát hành thì phải theo cùng giấy phép |
| Thêm nhà và địa điểm | [Overture Maps](https://docs.overturemaps.org/attribution/) | Nhà: ODbL. Địa điểm: tùy nguồn, có CDLA Permissive 2.0 | Chưa đo độ phủ ở Hà Nội. Nên thử một quận rồi so với OSM |
| Xe buýt | [GTFS Hà Nội của World Bank](https://datacatalog.worldbank.org/search/dataset/0038236) | CC BY 4.0 | Tệp từ 2020, lịch chạy có thể đã cũ |
| Xe buýt mới | Trung tâm quản lý giao thông công cộng Hà Nội | Cần xin phép | Dữ liệu Timbus đang có: chưa xác nhận được điều khoản sử dụng. Hỏi trước khi phát hành công khai |
| Tốc độ, làn, biển báo, camera | Tự khảo sát, rồi đóng góp vào OSM | Của bạn / ODbL | Đây là chỗ thiếu nhất và cũng là lợi thế nếu làm tốt |
| Tắc đường | Vị trí ẩn danh của người dùng, hoặc mua API | Theo hợp đồng | Chưa có. Thời gian đi hiện chưa tính tắc đường |

Không sao chép dữ liệu, mô hình 3D hay ảnh từ 2GIS, Google Maps. Chỉ học cách thiết kế.
Các mô hình công trình chi tiết như 2GIS phải tự dựng, nên bắt đầu với vài công trình nổi bật.

### Cập nhật từ OSM

Chạy lần lượt trong thư mục dự án, khi Docker Desktop đang mở:

```powershell
.venv\Scripts\python.exe scripts\osm_auto.py --refresh-vietnam
```
```powershell
scripts\RUN_VALHALLA_REBUILD.bat
```
```powershell
scripts\RUN_BASEMAP.bat
```

### Mở rộng ra cả nước

Bản đồ và tìm kiếm đang khóa trong khung Hà Nội. Muốn mở rộng, dùng thẳng `vietnam-latest.osm.pbf`,
dựng lại Valhalla, và tạo sẵn ô bản đồ bằng Planetiler thay vì tính từ PostGIS mỗi lần.

## 4. Chạy trên máy

```powershell
scripts\RUN_NAV_API.bat
```

Mở http://127.0.0.1:8088/ui. Kiểm tra tự động, khi API đang chạy:

```powershell
.venv\Scripts\python.exe scripts\test_app_v012.py
```

## 5. Android

Mỗi lần đẩy code, GitHub tự build APK thử: mở tab **Actions**, chọn lần chạy mới nhất, tải `hanoi-android-debug`.
Muốn gắn sẵn địa chỉ máy chủ: **Run workflow**, điền `backend_url` (cần file workflow có trên nhánh `main`).

Thử với máy tính ở nhà: cho điện thoại và máy tính dùng chung Wi-Fi, chạy `scripts\SHOW_LAN_IP.bat` và
`scripts\ALLOW_NAV_API_LAN.bat`, rồi nhập `http://IP-MÁY-TÍNH:8088` vào ô địa chỉ trong ứng dụng.

- Bản debug cho phép HTTP. Bản release chỉ chấp nhận HTTPS.
- Chữ trên bản đồ Android cần tệp phông glyph đặt tại `data/fonts/Noto Sans Regular/0-255.pbf`, `256-511.pbf`, `7680-7935.pbf`, v.v.
  Chưa có thì ứng dụng vẽ bản đồ không có tên đường. Web không cần.
- Dẫn đường chỉ chạy khi ứng dụng đang mở trên màn hình.
- Lên Google Play cần khóa ký riêng, bản AAB, và chính sách quyền riêng tư vì có dùng vị trí.

## 6. Đưa lên máy chủ

Cần một máy ảo Linux có Docker và một tên miền trỏ về nó. Gợi ý ban đầu 2 vCPU, 4 GB RAM, 40 GB SSD (ước lượng, chưa đo tải thật).
GPS trên trình duyệt chỉ chạy qua HTTPS; Caddy tự xin chứng chỉ.

1. Trên máy tính, xuất cơ sở dữ liệu:

   ```powershell
   docker compose exec -T db pg_dump -U nav -d hanoi_nav -Fc -f /tmp/hanoi.dump
   ```
   ```powershell
   docker compose cp db:/tmp/hanoi.dump data/hanoi.dump
   ```

2. Trên máy chủ: clone repo, chép `data/valhalla` và `data/hanoi.dump` vào đúng chỗ.
3. Tạo cấu hình: `cp deploy/.env.example deploy/.env`, rồi sửa tên miền và mật khẩu.
4. Nạp dữ liệu, rồi chạy tất cả:

   ```sh
   C="docker compose -f deploy/docker-compose.yml --env-file deploy/.env"
   $C up -d --wait db
   $C exec -T db pg_restore -U nav -d hanoi_nav --clean --if-exists --no-owner < data/hanoi.dump
   $C up -d --build
   ```

   Lệnh nạp báo một lỗi `cannot drop extension postgis`; đó là bình thường, dữ liệu vẫn vào đủ.

5. Mở `https://TÊN-MIỀN/ui`.

Giới hạn hiện tại: phiên dẫn đường nằm trong bộ nhớ của một tiến trình, nên khởi động lại API sẽ mất phiên đang chạy.
Chưa có đăng nhập và giới hạn lượt gọi; cần thêm trước khi mở cho nhiều người.

## 7. Pháp lý cần kiểm tra trước khi công bố

- Bản đồ Việt Nam phải thể hiện đúng chủ quyền, gồm Hoàng Sa và Trường Sa. Ứng dụng đang khóa trong Hà Nội
  nên không hiện bản đồ cả nước; khi mở rộng phải xử lý việc này. Nghị định 228/2026/NĐ-CP sửa mức phạt về đo đạc và bản đồ.
- Vị trí người dùng là dữ liệu cá nhân: cần xin đồng ý, nói rõ mục đích và thời gian lưu. API hiện không ghi vị trí xuống đĩa.
- Phần này là danh sách cần hỏi, không phải tư vấn pháp lý.
