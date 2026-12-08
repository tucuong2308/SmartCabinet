# Hợp đồng API Smart Cabinet

Tài liệu cho người viết **server thật**. Server giả lập (`mock_server/`) chạy đúng hợp đồng này. Nguồn quyết định: [ADR 0001](adr/0001-history-borrow-and-return-as-separate-rows.md), file hỏi đáp [`docs/grilling/2026-12-case-logic.md`](grilling/2026-12-case-logic.md).

- Gốc URL: `http://<host>:<port>/api.smartcabinet`. App đổi được bằng biến môi trường `SMARTCABINET_API_BASE`.
- Body và phản hồi là JSON. Thời gian là chuỗi `YYYY-MM-DD HH:MM:SS` (giờ địa phương của tủ).
- Lỗi trả về `{"message": "..."}` kèm mã HTTP: `400` thiếu trường, `404` không tìm thấy, `409` sai trạng thái, `5xx` lỗi server.
- Bảng lịch sử gọi là **LendingHistory**, bảng current gọi là **Equipment**. Tên thật trong SQL Server có thể khác; cột thì giữ nguyên.

## Thay đổi so với server hiện tại

1. **Trả không còn điền vào dòng mượn cũ.** Mỗi lần trả **thêm một dòng mới** vào bảng lịch sử. Trường `historyClosed` trong phản hồi không còn cần.
2. Mượn và Trả nhận thêm `NGName`. Trả nhận thêm `Borrow_Name`, `Location` và `returnVerifier`.
3. Endpoint mới `POST /apiPost/openCabinet` cho Phiên mở tủ mà không lấy hay trả thiết bị nào.
4. Người trên mọi dòng lịch sử là người **thực sự thao tác**. Trả hộ thì dòng trả đứng tên người trả, không phải người mượn.
5. App chỉ gửi giao dịch **khi Phiên kết thúc**, với `NGName` đã đầy đủ. Mỗi dòng chỉ được ghi một lần, không có cập nhật về sau.

## Đọc (giữ nguyên như hiện tại)

| Endpoint | Tham số | Phản hồi 200 | Ghi chú |
|---|---|---|---|
| `GET /apiGet/CabinetCount` | – | `{"result":"OK","data":[{"Cabinet","TotalEquipment"}]}` | |
| `GET /apiGet/getEquipment_table` | `Cabinet` | `data`: các dòng Equipment của tủ | `404` nếu tủ không có thiết bị |
| `GET /apiGet/getEquipment_lending` | `Cabinet` | `data`: các dòng Equipment có `Using_Status='Lending'`, kèm `Borrow_Name` | `404` nếu không có thiết bị đang mượn |
| `GET /apiGet/getUser` | `Code_Solenoid` | `{"result":"OK","data":[{"Code","FullName","Dept","Code_Solenoid"}]}` | `404` nếu không có |

## Mượn — `POST /apiPost/borrowEquipment`

Body:

| Trường | Bắt buộc | Ý nghĩa |
|---|---|---|
| `RFID_codes` | ✔ | Tem của thiết bị |
| `Code` | ✔ | Mã NV người mượn (người của Phiên) |
| `Borrow_Name` | | Tên người mượn |
| `Code_Solenoid` | | Mã thẻ |
| `Dept` | | Bộ phận |
| `Location` | | Tên tủ |
| `time` | ✔ | Thời điểm mượn |
| `NGName` | | Chuỗi lỗi, ví dụ `Taken without scan, Door not closed`; rỗng hoặc null là OK |

Server làm:
- `409` nếu thiết bị đang `Lending`; `404` nếu không có RFID.
- **Thêm** một dòng LendingHistory: `controlNo`, `Category` (= `Category1`), `equipmentName` (= `NameOf_Equipment`), `borrower` = `Code`, `Borrow_Name`, `Code_Solenoid`, `Dept`, `Location`, `borrowDate` = `time`, `NGName`. Các cột `return*` để NULL.
- Cập nhật Equipment: `Using_Status='Lending'`, `LENDING_Requester` = `Code`, `LENDING_requestDept` = `Dept`, `LENDING_requestDate` và `LENDING_verifyDate` = `time`.

Phản hồi: `{"result":"OK","historyId":<ID dòng mới>}`.

## Trả — `PUT /apiPut/updateStatusReturned`

Body: như Mượn, thêm:

| Trường | Bắt buộc | Ý nghĩa |
|---|---|---|
| `returnVerifier` | | Mã người kiểm tra thiết bị (hiện cố định `175885`) |

`Code`, `Borrow_Name`, `Code_Solenoid` và `Dept` là người **thực sự trả**.

Server làm:
- `409` nếu thiết bị không ở trạng thái `Lending`; `404` nếu không có RFID.
- **Thêm** một dòng LendingHistory: `controlNo`, `Category`, `equipmentName`, `borrower` = `Code`, `Borrow_Name`, `Code_Solenoid`, `Dept`, `Location`, `returnStatus='Returned'`, `returnDate` và `verifyReturnDate` = `time`, `returnVerifier`, `NGName`. `borrowDate` để NULL.
- **Không** sửa dòng mượn trước đó.
- Cập nhật Equipment: `Using_Status='In Use'`, `RETURN_Requester` = `Code`, `RETURN_requestDept` = `Dept`, `RETURN_requestDate` và `RETURN_verifyDate` = `time`; **xóa** `LENDING_Requester`, `LENDING_requestDept`, `LENDING_requestDate`, `LENDING_verifyDate` (đặt NULL). Có chương trình khác đọc `LENDING_Requester` có giá trị là thiết bị đang được mượn. Ai mượn lần cuối vẫn xem được ở dòng mượn trong LendingHistory.

Phản hồi: `{"result":"OK","historyId":<ID dòng mới>}`.

## Mở tủ không có thiết bị — `POST /apiPost/openCabinet` (mới)

Body: `Code` ✔, `Borrow_Name`, `Code_Solenoid`, `Dept`, `Location` ✔, `time` ✔ (giờ mở tủ), `NGName` (ví dụ `Door not closed`).

Server **thêm** một dòng LendingHistory: `borrower` = `Code`, `Borrow_Name`, `Code_Solenoid`, `Dept`, `Location`, `borrowDate` = `time`, `NGName`. Các cột `controlNo`, `equipmentName`, `Category` và `return*` để NULL. Equipment không đổi.

Phản hồi: `{"result":"OK","historyId":<ID dòng mới>}`.

## `NGName`

Các giá trị cố định, nối bằng `, `; lỗi của thiết bị trước, `Door not closed` sau cùng:

`Door not closed` · `Taken without scan` · `Wrong return position` · `Returned without scan` · `Returned by another person`

## Cột không ghi

LendingHistory: `historyNo`, `Cabinet`, `returnNGReason`, `Flag`, `MasterKey_Time`, `LENDING_SPECIAL_*`. Equipment: `Status_RFID`. Dữ liệu cũ (một dòng có cả mượn lẫn trả) giữ nguyên.

## Chỉ có ở server giả lập

`GET /apiGet/getHistory?Location=<tủ>`: xem toàn bộ dòng lịch sử, phục vụ kiểm thử.
