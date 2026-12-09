# 0001 — Mượn và Trả là hai dòng riêng trong bảng lịch sử

- Trạng thái: Chấp nhận
- Ngày: 2026-12-08

## Bối cảnh

Bảng lịch sử có cả `borrowDate` lẫn `returnDate`, và server hiện tại ghi theo kiểu "một dòng một lần mượn": khi Trả thì tìm dòng Mượn cũ rồi điền giờ trả (`updateStatusReturned`, trường `historyClosed`).

Các trường hợp lỗi mới (Taken without scan, Returned without scan, Returned by another person, Door not closed, phiên mở tủ không lấy gì) không phải lúc nào cũng có một dòng Mượn tương ứng để điền vào, và mỗi lỗi cần một chỗ ghi `NGName` rõ ràng.

## Quyết định

Bảng lịch sử là nhật ký thao tác: mỗi lần Mượn, mỗi lần Trả, và mỗi Phiên không lấy thiết bị là **một dòng riêng**.

- Dòng Mượn: có `borrowDate`; các cột `return*` để NULL.
- Dòng Trả: có `returnStatus='Returned'`, `returnDate`, `returnVerifier` (người kiểm tra thiết bị, hiện cố định `175885`); `borrowDate` để NULL.
- Mọi dòng: `borrower`/`Borrow_Name`/`Code_Solenoid`/`Dept` là người thực sự thao tác (người của Phiên).
- Dòng Phiên không lấy thiết bị: `controlNo` NULL.
- Lỗi ghi vào `NGName` (tiếng Anh, cách nhau bởi `, `).
- Ai đang giữ thiết bị nào thì xem ở bảng current, không suy ra từ lịch sử.
- Dữ liệu cũ (một dòng có cả mượn lẫn trả) giữ nguyên.

## Hệ quả

- Phải sửa server: endpoint Trả thêm dòng mới thay vì đóng dòng cũ; các endpoint nhận thêm `NGName`; thêm cách ghi dòng Phiên không lấy thiết bị.
- Báo cáo hoặc truy vấn ghép cặp mượn–trả phải ghép theo `controlNo` và thời gian, không còn nằm trên một dòng.
- Bảng có hai kiểu dòng (cũ và mới) cùng tồn tại.

## Bổ sung 2026-12-09 (Q45)

Dòng lịch sử của một Phiên được **chốt theo trước / sau** khi Phiên kết thúc (trạng thái DB lúc mở Phiên so với Cảm biến ô lúc kết thúc), không theo từng lượt quẹt hay từng lần Ô đổi. Mỗi thiết bị có nhiều nhất một dòng mỗi Phiên; mượn rồi trả lại (hoặc ngược lại) trong cùng Phiên không sinh dòng. Mọi điều khác của quyết định này giữ nguyên.
