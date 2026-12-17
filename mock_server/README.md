# Server giả lập

Chạy hợp đồng API trong [`docs/api-contract.md`](../docs/api-contract.md) trên SQLite, để phát triển và test app khi chưa có server thật.

```bash
python3 -m mock_server.server --reset
```

```bash
SMARTCABINET_API_BASE=http://127.0.0.1:8099/api.smartcabinet python3 main.py
```

Dữ liệu mẫu (`seed.py`): 34 thiết bị, tem `RFID0001`…`RFID0034`. 33 thiết bị đầu có `Cabinet_Slot` dạng `Lx-S0y` (tầng 1–3: 8 Ô, tầng 4: 9 Ô); `RFID0034` không có `Cabinet_Slot`: "ngoài sơ đồ", không hiện trên lưới nhưng vẫn quẹt Mượn / Trả được. Nhân viên mẫu, quẹt bằng mã thẻ: `11326` (175885), `22001` (136392), `22002` (100001).

Xem lịch sử: `GET /api.smartcabinet/apiGet/getHistory`.
