# Dữ liệu thật và cách triển khai

Kiểm tra lần cuối: 23/12/2026.

## 1. Hệ thống gồm những gì

| Phần | Làm gì |
|---|---|
| PostGIS | Đường, nhà, hồ, công viên, địa điểm, trạm và tuyến xe buýt |
| Valhalla | Tính đường đi, khớp GPS vào đường |
| API (`app/`) | Dẫn đường, tìm kiếm, ô bản đồ (`/tiles`), kiểu bản đồ (`/style.json`), trang web (`/ui`) |
| Web (`web/`) | Bản đồ 3D, tìm kiếm, dẫn đường. Có manifest để thêm vào màn hình chính |
| Android (`android/`) | Ứng dụng native, chạy hoàn toàn trên điện thoại, không cần máy chủ và không cần mạng |

Bản đồ nền lấy từ PostGIS của chính dự án, không gọi `tile.openstreetmap.org`.
Máy chủ đó [cấm dùng offline và tải hàng loạt](https://operations.osmfoundation.org/policies/tiles/),
nên không hợp để phát hành ứng dụng.

## 2. Dữ liệu hiện có

Đếm từ bản OSM ngày 21/12/2026 đang nằm trong `data/osm`:

| Loại | Số lượng | Nhận xét |
|---|---:|---|
| Đoạn đường | 359.686 | Đủ để dẫn đường |
| Có tốc độ tối đa | 15.340 | Khoảng 4%, nhưng dày ở đường lớn. Bản tháng 9 có 6.164 |
| Có số làn | 17.288 | Khoảng 5% |
| Có mũi tên rẽ theo làn | 1.005 | Vẫn ít. Chỗ khác ứng dụng ước đoán và nói rõ |
| Lượt cấm rẽ Android áp dụng | 1.074 | Có loại trừ xe máy. Loại đi qua nhiều đoạn đường chưa áp dụng |
| Đèn giao thông | 2.034 | Khá tốt ở nội thành |
| Gờ giảm tốc | 4.292 | |
| Tòa nhà | 268.023 | Khu trung tâm khá dày |
| Tòa nhà có chiều cao hoặc số tầng thật | 15.031 | Khoảng 6%. Số còn lại đang được vẽ cao 7 m, chỉ là ước lượng |
| Mục tìm kiếm | 85.455 | Địa điểm, đường, địa chỉ, trạm |
| Điểm bắn tốc độ | 16 | 8 từ OSM, 8 là nơi từng ghi nhận vi phạm, chưa kiểm chứng |
| Nút có camera phạt nguội | 311 | Danh sách Công an Hà Nội công bố, xem mục 2.1 |
| Số nhà | 33.046 | Chỉ một phần nhỏ số nhà trong thành phố |
| Cây | 33.221 | 15.195 cây được vẽ riêng, còn lại rải đều theo hàng cây. Kích thước tán là ước lượng |
| Vạch sang đường | 19.013 | |
| Bãi đỗ xe | 839 | Không biết còn chỗ hay không |
| Cọc biển báo | 422 | 377 cọc không ghi là biển gì nên không dùng được |
| Trạm / tuyến xe buýt | 5.489 / 164 | Thu từ Timbus |

### 2.1 Làn, tốc độ, camera: ứng dụng biết được gì

- **Làn.** Có mũi tên trên bản đồ thì nói "đi làn…". Chỉ có số làn thì nói "nên…", vẽ khung nét đứt. Không có gì thì im lặng.
- **Tốc độ.** Vòng đỏ là biển đã có trên bản đồ. Vòng xám là mức theo Điều 6 Thông tư 38/2024/TT-BGTVT cho khu đông dân cư,
  dùng cả ở ngoài khu đông dân cư cho an toàn. Chỉ vòng đỏ mới được đọc thành tiếng khi chạy quá.
- **Camera.** `seed/cameras_hanoi.txt` gồm 436 ngã tư, đặt được 311 lên bản đồ. Nguồn chính là danh sách Công an TP Hà Nội
  đăng trên [báo Tiền Phong 02/04/2026](https://tienphong.vn/cong-bo-vi-tri-1837-camera-ai-tai-ha-noi-va-cac-diem-du-kien-lap-them-post1832350.tpo),
  lấy từ bản chép tay trong [muoi-data](https://github.com/XuanNguyen03513/muoi-data) (ODbL). Chưa đối chiếu từng dòng với bài báo gốc.
  Đợt 1 (đang chạy): báo "có camera". Đợt 2 (dự kiến từ 7/2026) và nguồn đơn lẻ: "có thể có camera".
  Chưa đặt được: điểm ghi theo số km, tên tòa nhà hoặc đường chưa có trên bản đồ, xem `data/work/cameras_not_found.txt`.
  Vị trí là tâm ngã tư, không phải đúng chỗ gắn camera. So 259 ngã tư với muoi-data: lệch trung vị 3 m.
- **Biển báo.** Cấm rẽ lấy từ quy định cấm rẽ trong OSM và chỉ hiện trên hình. Biển cấm giờ, cấm tải, cấm đỗ gần như chưa có dữ liệu.
- Người lái thêm điểm bằng nút **＋📷**. Điểm lưu trên máy đó. Giữ nút để xem và xóa.

Quy tắc nằm ở `app/roads.py` (web) và `LaneAdvisor.java` (Android), cùng chạy bộ mẫu `seed/lane_cases.json`.

### 2.2 Kiểu bản đồ và lớp bản đồ

- `app/basemap.py` tạo hai kiểu **sáng** và **tối** (`/style.json?theme=dark`), dùng chung cho web và Android.
- Danh sách lớp trong bảng "Lớp bản đồ" là `LAYER_GROUPS` trong cùng tệp. Thêm lớp ở đó thì cả hai nơi đều có.
- Loại địa điểm, màu và biểu tượng nằm ở `app/poi_groups.py`. Sửa xong chạy `scripts/build_sprites.py`. Hình lấy từ [Maki](https://github.com/mapbox/maki) (CC0).
- Lớp tốc độ chỉ tô đường có biển trên bản đồ. Không có lớp kẹt xe, vì chưa có nguồn dữ liệu.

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
```powershell
.venv\Scripts\python.exe scripts\build_offline_pack.py
```

Lệnh cuối tạo `data/pack` cho Android và bảng cảnh báo cho web. Để APK mới dùng dữ liệu mới, đẩy `data/pack`
(nén gzip `hanoi.nav` và `places.db`) lên nhánh `data-pack` rồi chạy lại Actions.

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

Ứng dụng mang sẵn bản đồ, tìm kiếm, đường đi và cảnh báo. Không có máy chủ, không xin quyền mạng.

1. Mở mục [Releases](https://github.com/HongTrung213/hanoi-nav-starter/releases) trên GitHub, tải `HanoiNav-….apk`. Tệp `may-cu` chỉ dành cho máy 32-bit đời cũ.
2. Chép vào điện thoại, mở tệp, cho phép cài từ nguồn này. Cần Android 8 trở lên và khoảng 400 MB trống.
3. Lần mở đầu chép dữ liệu mất một lúc. Cho phép quyền vị trí chính xác.
4. Giọng đọc tiếng Việt có sẵn trong ứng dụng, không cần cài gì thêm. Âm lượng theo nút âm lượng đa phương tiện.

Giọng đọc: [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) và giọng Piper huấn luyện từ bộ VAIS-1000 (CC BY 4.0, phải ghi nguồn).
`scripts/get_voice.py` tải hai tệp này khi build. `nav/Speech.java` đổi số, mã đường ra chữ; `assets/voice/syllables.txt` ghi cách phát âm.
Khi bản đồ có tên đường mới, chạy lại `scripts/build_syllables.py`.

Phát hành bản mới: tăng `versionCode` và `versionName`, rồi đẩy thẻ, ví dụ `git tag v0.14.0` và `git push origin v0.14.0`.
Actions build, chạy thử trên máy ảo, rồi mới đăng APK lên Releases.

- **Bắt đầu**: dẫn đường theo GPS. **Chạy thử**: xem trước ở nhà. **Cảnh báo khi lái**: không cần điểm đến.
- **Gọi xe**: mở Green SM, Grab hoặc be. Grab nhận sẵn điểm đến qua một đường dẫn không có trong tài liệu của Grab, nên có thể ngừng chạy.
  Hai ứng dụng kia thì điểm đến được sao chép để dán. Người dùng tự xem giá và bấm đặt. Đặt xe tự động cần hợp đồng đối tác với từng hãng.
- Chỉ chạy khi ứng dụng đang mở trên màn hình.
- Thời gian đi là ước lượng, chưa tính tắc đường.
- Ô tô chỉ đi qua phà khi bản đồ ghi rõ phà chở ô tô.
- Lên Google Play cần khóa ký riêng, bản AAB, và chính sách quyền riêng tư vì có dùng vị trí.

Kiểm tra bộ dẫn đường trên máy tính (cần Valhalla đang chạy):

```powershell
.venv\Scripts\python.exe scripts\test_nav_core.py
```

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
