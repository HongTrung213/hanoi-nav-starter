# TrGIS (miền Bắc) và TrGIS2 (miền Nam): bản đồ và dẫn đường

Bản đồ 3D, tìm kiếm, dẫn đường theo làn và cảnh báo camera, biển báo và đường đèo. Hai app riêng từ cùng mã nguồn, số phiên bản riêng: **TrGIS** cho 25 tỉnh thành cũ của miền Bắc, **TrGIS2** cho miền Nam (TP HCM, Đông Nam Bộ, miền Tây, Đà Lạt, Phan Thiết, Nha Trang, Buôn Ma Thuột).
Web chạy với máy chủ của dự án. Android chạy ngay trên điện thoại, không cần mạng.
Trên Android, app đo tốc độ bằng GPS, báo khi quá tốc độ và tự ghi các chuyến đi. Bật "Tự ghi đường đi" trong mục Lịch sử thì app ghi cả khi chạy ngầm, GPS nghỉ khi máy đứng yên. Lịch sử chỉ nằm trên máy, không gửi đi đâu.

- Chạy: `scripts\RUN_NAV_API.bat`, rồi mở http://127.0.0.1:8088/ui. Miền Nam: thêm `-Region south`
- Dữ liệu, Android, triển khai: [docs/DATA_AND_DEPLOY.md](docs/DATA_AND_DEPLOY.md)
- API dẫn đường: [docs/NAVIGATION_API_V07.md](docs/NAVIGATION_API_V07.md)

Lần đầu ở miền Nam, chạy `scripts\RUN_SOUTH.bat`. Ở miền Bắc, chạy `scripts\RUN_BASEMAP.bat` rồi `.venv\Scripts\python.exe scripts\build_offline_pack.py`.

Dữ liệu bản đồ © OpenStreetMap contributors, ODbL.
