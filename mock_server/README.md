# Server giả lập

Chạy hợp đồng API trong [`docs/api-contract.md`](../docs/api-contract.md) trên SQLite, để phát triển và test app khi chưa có server thật.

```bash
python3 -m mock_server.server --reset
```

```bash
SMARTCABINET_API_BASE=http://127.0.0.1:8099/api.smartcabinet python3 main.py
```

Dữ liệu mẫu: 33 thiết bị theo sơ đồ tủ (`cabinet_layout.py`), tem `RFID0001`…`RFID0033`, cảm biến `S1`…`S30` (3 Ô cuối không có cảm biến). Nhân viên mẫu, quẹt bằng mã thẻ: `11326` (175885), `22001` (136392), `22002` (100001).

Xem lịch sử: `GET /api.smartcabinet/apiGet/getHistory`.
