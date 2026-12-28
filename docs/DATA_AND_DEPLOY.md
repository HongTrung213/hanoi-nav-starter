# Dữ liệu thật và cách triển khai

Kiểm tra lần cuối: 28/12/2026.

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

Có hai vùng: **miền Bắc** (mặc định) và **miền Nam**. Mỗi vùng có cơ sở dữ liệu, dữ liệu tìm đường, gói cho điện thoại và ứng dụng Android riêng.
Biến môi trường `REGION=north` hoặc `REGION=south` chọn vùng cho mọi lệnh. Xem miền Nam ở mục 2.4.

Miền Bắc: 25 tỉnh thành cũ của miền Bắc, tới hết thành phố Thanh Hóa. Khung nằm ở `app/region.py`, cắt theo biên giới và phần biển của Việt Nam.
Đếm từ bản OSM ngày 22/12/2026:

| Loại | Số lượng | Nhận xét |
|---|---:|---|
| Đoạn đường | 1.471.545 | Đủ để dẫn đường. 80/80 tuyến thử giữa 30 thành phố đều tìm được |
| Có tốc độ tối đa | 21.655 | Khoảng 1,5%. 15.000 trong số này ở quanh Hà Nội |
| Có số làn | 26.151 | Khoảng 2%, chủ yếu cao tốc và thành phố lớn |
| Có mũi tên rẽ theo làn | 917 | Vẫn ít. Chỗ khác ứng dụng ước đoán và nói rõ |
| Quy định cấm rẽ áp dụng được | 1.291 | Có loại trừ xe máy. Loại đi qua nhiều đoạn đường chưa áp dụng |
| Đèn giao thông | 2.698 | Khá tốt ở nội thành Hà Nội, thưa ở tỉnh |
| Gờ giảm tốc / giao đường sắt / trạm thu phí | 5.166 / 2.683 / 286 | |
| Cảnh báo khúc cua gấp / dốc xuống dài | khoảng 34.000 / 5.900 | Tính ra từ hình dạng đường và độ cao, xem mục 2.3 |
| Tòa nhà | 384.893 | 16.484 có chiều cao hoặc số tầng thật. Số còn lại vẽ theo ước lượng |
| Mục tìm kiếm | 188.184 | 68.760 địa điểm lấy thêm từ Overture Maps |
| Nút có camera phạt nguội | 352 | 311 ở Hà Nội, 38 ở Ninh Bình và Tuyên Quang (gồm Hà Giang), 3 điểm ở Vĩnh Yên chưa kiểm chứng |
| Trạm / tuyến xe buýt | 5.489 / 164 | Chỉ có Hà Nội, thu từ Timbus |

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

### 2.2b Xe buýt, metro và mặt bằng tầng

- `scripts/transit.py` đọc tuyến xe buýt và metro trong OpenStreetMap (439 chiều tuyến, 6.095 trạm), ghi `assets/transit.txt`. Cần Docker và Valhalla đang chạy: tuyến vẽ thiếu đoạn thì được dẫn theo đường thật.
- Không có bảng giờ và không có vị trí xe trực tiếp. Giờ chờ tính bằng nửa khoảng cách giữa hai chuyến, xe chạy khoảng 16 km/h. Nhiều tuyến chưa có giá vé trong OpenStreetMap.
- Người vẽ bản đồ hay thêm trạm mới vào cuối danh sách; script xếp lại những trạm đó về chỗ ít đường vòng nhất.
- Điện thoại (`Transit.java`) và web (`app/transit.py`) tính riêng; `scripts/test_transit.py` so 200 chuyến và phải giống nhau.
- `scripts/indoor.py` lấy mặt bằng tầng: Royal City, Times City, AEON Mall Long Biên, Vincom Smart City, Bảo tàng Hồ Chí Minh. Muốn thêm tòa nhà thì vẽ trong OpenStreetMap (thẻ `indoor`, `level`) rồi thêm một dòng vào `PLACES`. OSM gọi tầng trệt là 0, app ghi là 1.

### 2.3 Cảnh báo đường đèo

`scripts/mountain.py` nối các đoạn đường thành tuyến rồi tính:

- **Khúc cua gấp:** đổi hướng hơn 75 độ trong 60 m. Từ ba khúc trở lên cách nhau dưới 600 m thì gộp thành một câu. Bỏ qua trong phố và ở ngã rẽ.
- **Dốc xuống dài:** dốc trung bình trên khoảng 6 đến 7%, dài từ 600 m. Chỉ báo cho chiều xuống. Bỏ qua cầu và hầm.

Đây là tính toán, không phải biển báo thật. Độ cao là giá trị trung bình ô 30 m nên con số phần trăm chỉ gần đúng.

### 2.4 Miền Nam (app TrGIS2)

Vùng phủ: TP HCM, Đông Nam Bộ, đồng bằng sông Cửu Long, Phú Quốc, Côn Đảo, và phía bắc tới Đà Lạt, Phan Thiết, Nha Trang, Buôn Ma Thuột.
Đếm từ bản OSM tải ngày 28/12/2026: 1.063.983 đoạn đường (15.062 có tốc độ tối đa, 28.760 có số làn), 353.337 tòa nhà, 247.424 mục tìm kiếm,
4.651 đèn giao thông, khoảng 5.700 cảnh báo khúc cua gấp, 424 chiều tuyến xe buýt và metro số 1. 79/80 chuyến thử giữa 25 thành phố khớp với Valhalla.

- **Camera TP HCM:** 28 điểm trong danh sách 31 camera AI của Phòng CSGT TP HCM, đăng trên [Tuổi Trẻ 25/11/2025](https://tuoitre.vn/nld/danh-sach-1395-xe-bi-camera-ghi-hinh-o-tphcm-196251125161811628.htm). App báo "có camera".
- **Camera nơi khác:** chưa tìm thấy danh sách chính thức. Lấy nơi từng ghi nhận vi phạm trên kiemtraphatnguoi.com và báo, trang địa phương. Chưa kiểm chứng, app báo "có thể có camera". Chưa xem được điều khoản sử dụng của trang này, cần hỏi trước khi phát hành công khai. Nơi chỉ ghi số km thì chưa đặt lên bản đồ được.
- **Vùng phát thải thấp:** chưa nơi nào ở miền Nam áp dụng (dự thảo tháng 12/2026 mới nói thí điểm ở Côn Đảo từ 1/1/2028), nên bản miền Nam ẩn mục này. Khi có, điền vào `seed/low_emission_south.json`, `android/app/src/south/assets/low_emission.txt` và bật `has_zones`.
- **Mặt bằng tầng:** OpenStreetMap chỉ có Vincom+ Nam Long, Đại học Kiến trúc (Thủ Đức), Đại học FPT và Trung tâm đào tạo Khu công nghệ cao. Chưa có trung tâm thương mại lớn nào.
- **Xe buýt:** không tìm thấy dữ liệu mở chính thức của TP HCM, nên dùng tuyến trong OpenStreetMap. Không có bảng giờ.

## 3. Lấy thêm dữ liệu ở đâu

| Cần | Nguồn | Giấy phép | Ghi chú |
|---|---|---|---|
| Đường, nhà, địa điểm | [OpenStreetMap, bản Việt Nam của Geofabrik](https://download.geofabrik.de/asia/vietnam.html) (320 MB) | [ODbL](https://www.openstreetmap.org/copyright) | Phải ghi nguồn. Cơ sở dữ liệu sửa từ OSM mà phát hành thì phải theo cùng giấy phép |
| Thêm địa điểm (đang dùng) | [Overture Maps](https://docs.overturemaps.org/attribution/) | CDLA Permissive 2.0, một phần Apache 2.0 | Phần lớn từ trang Facebook. Chỉ lấy điểm có độ tin cậy từ 0,75 và OSM chưa có |
| Độ cao, có dùng LiDAR vệ tinh (đang dùng) | [GEDTM30](https://github.com/openlandmap/GEDTM30) | CC BY 4.0 | Ô 30 m, mô hình mặt đất huấn luyện bằng ICESat-2 và GEDI. Dùng cho dốc và bóng núi |
| LiDAR bay chụp chi tiết | Cục Đo đạc, Bản đồ và Thông tin địa lý Việt Nam | Cần hỏi cơ quan này | Không tìm thấy bộ nào của miền Bắc cho tải tự do |
| Bờ biển (đang dùng) | [osmdata.openstreetmap.de](https://osmdata.openstreetmap.de/) | ODbL | |
| Camera các tỉnh (đang dùng) | [muoi-data](https://github.com/XuanNguyen03513/muoi-data) | ODbL | Mới có Hà Nội, Tuyên Quang, Phú Thọ, Ninh Bình. Nhiều điểm chỉ ghi số km nên chưa đặt lên bản đồ được |
| Xe buýt | [GTFS Hà Nội của World Bank](https://datacatalog.worldbank.org/search/dataset/0038236) | CC BY 4.0 | Tệp từ 2020, lịch chạy có thể đã cũ |
| Xe buýt mới | Trung tâm quản lý giao thông công cộng Hà Nội | Cần xin phép | Dữ liệu Timbus đang có: chưa xác nhận được điều khoản sử dụng. Hỏi trước khi phát hành công khai |
| Tốc độ, làn, biển báo, camera | Tự khảo sát, rồi đóng góp vào OSM | Của bạn / ODbL | Đây là chỗ thiếu nhất và cũng là lợi thế nếu làm tốt |
| Tắc đường | Vị trí ẩn danh của người dùng, hoặc mua API | Theo hợp đồng | Chưa có. Thời gian đi hiện chưa tính tắc đường |

Không sao chép dữ liệu, mô hình 3D hay ảnh từ 2GIS, Google Maps. Chỉ học cách thiết kế.
Các mô hình công trình chi tiết như 2GIS phải tự dựng, nên bắt đầu với vài công trình nổi bật.

### Cập nhật từ OSM

Miền Nam: `scripts\RUN_SOUTH.bat` làm hết các bước, rồi đẩy `data/pack-south` lên nhánh `data-pack-south` theo cùng cách. Miền Bắc:

Chạy lần lượt trong thư mục dự án, khi Docker Desktop đang mở. Lệnh đầu tải bản đồ mới, cắt miền Bắc và nạp vào cơ sở dữ liệu:

```powershell
scripts\RUN_NORTH.bat
```
```powershell
scripts\RUN_VALHALLA_REBUILD.bat
```
```powershell
.venv\Scripts\python.exe scripts\build_offline_pack.py
```

Lần đầu tiên, tải độ cao trước: `.venv\Scripts\python.exe scripts\get_elevation.py`. Cần thêm các gói `duckdb pyshp rasterio pillow scipy`.

Lệnh cuối tạo `data/pack` cho Android và bảng cảnh báo cho web. Để APK mới dùng dữ liệu mới, đẩy `data/pack` lên nhánh `data-pack`
(trừ `dem.mbtiles`; nén gzip `hanoi.nav` và `places.db`, tệp trên 95 MB cắt thành `.part-aa`, `.part-ab`) rồi chạy lại Actions.

App đọc `hanoi.nav` (đường, `scripts/pack_nav.py`) và `hanoi.tiles` (bản đồ, `scripts/pack_tiles.py`) ngay trong APK, chỉ chép `places.db` ra máy.
Phần tìm đường nằm ở `rust/navcore`, Actions build cho từng loại chip. `nav/Router.java` giữ bản Java làm dự phòng và để đối chiếu:
đổi cách tính thì sửa cả hai, job `core` trên Actions so 400 chuyến và báo lỗi nếu khác nhau.

### Thêm vùng khác

Thêm một mục trong `app/region.py`, tệp camera và tên thành phố trong `seed/`, một `productFlavor` trong `android/app/build.gradle.kts` với `src/<vùng>/`, và một dòng trong ma trận của `.github/workflows/build.yml`.

## 4. Chạy trên máy

```powershell
scripts\RUN_NAV_API.bat
```

Miền Nam: `scripts\RUN_NAV_API.bat -Region south`. Mỗi lúc chạy một vùng, vì Valhalla dùng chung cổng 8002.

Mở http://127.0.0.1:8088/ui. Kiểm tra tự động, khi API đang chạy:

```powershell
.venv\Scripts\python.exe scripts\test_app_v012.py
```

## 5. Android

Ứng dụng mang sẵn bản đồ, tìm kiếm, đường đi và cảnh báo. Không có máy chủ, không xin quyền mạng.

1. Mở mục [Releases](https://github.com/HongTrung213/hanoi-nav-starter/releases) trên GitHub, tải `TrGIS-….apk` (miền Bắc) hoặc `TrGIS2-….apk` (miền Nam). Hai app cài cùng lúc được, mỗi app có số phiên bản, lịch sử và địa điểm lưu riêng. Tệp `may-cu` chỉ dành cho máy 32-bit đời cũ.
2. Chép vào điện thoại, mở tệp, cho phép cài từ nguồn này. Cần Android 8 trở lên và khoảng 700 MB trống lúc cài (cài xong chiếm khoảng 400 MB).
3. Cho phép quyền vị trí chính xác.
4. Giọng đọc tiếng Việt có sẵn trong ứng dụng, không cần cài gì thêm. Âm lượng theo nút âm lượng đa phương tiện.

Giọng đọc: [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) và giọng Piper huấn luyện từ bộ VAIS-1000 (CC BY 4.0, phải ghi nguồn).
`scripts/get_voice.py` tải hai tệp này khi build. `nav/Speech.java` đổi số, mã đường ra chữ; `assets/voice/syllables.txt` ghi cách phát âm.
Khi bản đồ có tên đường mới, chạy lại `scripts/build_syllables.py`.

Phát hành bản mới: tăng `versionCode` và `versionName` của đúng app đó trong `android/app/build.gradle.kts` (`north` là TrGIS, `south` là TrGIS2), đẩy nhánh lên, rồi đẩy thẻ trên đúng commit đó: `v<versionName>` cho TrGIS, `trgis2-v<versionName>` cho TrGIS2. App nào không đổi thì giữ nguyên số. Không có thẻ thì Actions chỉ thử, không đăng.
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

Máy chủ cho miền Nam: xuất cơ sở dữ liệu `south_nav`, chép `data/valhalla-south`, và mở ba dòng cuối trong `deploy/.env`.

Giới hạn hiện tại: phiên dẫn đường nằm trong bộ nhớ của một tiến trình, nên khởi động lại API sẽ mất phiên đang chạy.
Chưa có đăng nhập và giới hạn lượt gọi; cần thêm trước khi mở cho nhiều người.

## 7. Pháp lý cần kiểm tra trước khi công bố

- Bản đồ Việt Nam phải thể hiện đúng chủ quyền, gồm Hoàng Sa và Trường Sa. Ứng dụng đang khóa trong từng miền,
  không phải bản đồ cả nước và không vẽ đường biên giới. Trước khi phát hành công khai cần hỏi lại việc này. Nghị định 228/2026/NĐ-CP sửa mức phạt về đo đạc và bản đồ.
- Vị trí người dùng là dữ liệu cá nhân: cần xin đồng ý, nói rõ mục đích và thời gian lưu. API hiện không ghi vị trí xuống đĩa.
- Phần này là danh sách cần hỏi, không phải tư vấn pháp lý.

## Vùng phát thải thấp Hà Nội

- Luật nằm trong `seed/low_emission_rules.json` (khu vực, loại xe, ngày, giờ). Nguồn: báo chí về Quyết định 3273/QĐ-UBND ngày 29/6/2026; chưa đọc được văn bản gốc và bản đồ kèm theo.
- `scripts/low_emission.py` dò ranh giới theo tên phố, ghi ra `seed/low_emission_hanoi.json` (web) và `android/app/src/north/assets/low_emission.txt` (điện thoại).
- Đổi luật hoặc tên phố: chạy `scripts/low_emission.py`, `scripts/build_offline_pack.py --styles`, `scripts/test_low_emission.py --web`.
- Khu vực 1 tính cả các phố bao quanh. Khu vực 2, 3 và Vành đai 1 coi phố bao quanh là đi được; báo chí không nói rõ điểm này.
- Hết ngày 31/12/2029 thì chưa có luật nào trong tệp, phải cập nhật.
