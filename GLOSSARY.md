# Smart Cabinet

Tủ thiết bị thông minh: nhân viên quẹt thẻ để mở tủ, mượn hoặc trả thiết bị, và hệ thống ghi nhận mọi sai lệch để xử lý sau.

## Con người

**Người dùng**:
Nhân viên quẹt thẻ để mở **Phiên** và mượn hoặc trả **Thiết bị**.
_Avoid_: User, khách

**Người mượn**:
**Người dùng** đang đứng tên một **Thiết bị** đã mượn mà chưa trả.

**PIC**:
Người phụ trách một **Tủ**; mỗi **Tủ** có một hoặc vài **PIC**.
_Avoid_: Admin, quản lý tủ

**G6 up**:
Quản lý từ cấp G6 trở lên thuộc bộ phận của **Người mượn**.

## Tủ và thiết bị

**Tủ**:
Một tủ khóa điện chứa nhiều **Ô**, mở bằng **Quẹt thẻ**.
_Avoid_: Cabinet, ngăn tủ

**Ô**:
Vị trí cố định của đúng một **Thiết bị** trong **Tủ**.
_Avoid_: Slot, ngăn

**Cảm biến ô**:
Cảm biến cho biết trong **Ô** đang có vật hay không; nó không biết vật đó là **Thiết bị** nào.

**Thiết bị**:
Đồ vật được mượn, mang một **Tem** và thuộc về đúng một **Ô**.
_Avoid_: Equipment, item

**Thiết bị ảo**:
**Thiết bị** chưa có **Cảm biến ô**: chỉ hiển thị, nằm ngoài phạm vi. **Quẹt thiết bị** bị từ chối (báo **PIC**), không được **Mượn**, **Trả** hay sinh **Sự cố**.

**Tem**:
Nhãn UHF RFID gắn trên **Thiết bị**.
_Avoid_: Mã thiết bị, tag

## Thao tác

**Quẹt thẻ**:
**Người dùng** đưa thẻ nhân viên vào đầu đọc thẻ để mở **Phiên**.

**Quẹt thiết bị**:
**Người dùng** đưa chính **Thiết bị** (có **Tem**) qua đầu đọc UHF để xác nhận mượn hoặc trả.
_Avoid_: Scan RFID, quét tem

**Phiên**:
Khoảng thời gian từ khi một **Người dùng** **Quẹt thẻ** mở **Tủ** đến khi cửa đóng hoặc **Người dùng** khác **Quẹt thẻ**; quá 5 phút mà cửa chưa đóng thì **Phiên** vẫn tiếp tục nhưng đã NG. Cửa đóng mà còn thiết bị người đó đã lấy chưa quẹt thì **Phiên** chờ quẹt bù tối đa 3 phút (xem Q43 trong `docs/grilling/2026-12-case-logic.md`). Cửa đang mở thì **Người dùng** khác **Quẹt thẻ** không được nhận, phải đóng cửa rồi quẹt lại (Q44). **Sự cố** và lịch sử của **Phiên** được chốt khi **Phiên** kết thúc, bằng cách so trạng thái lúc mở **Phiên** với lúc kết thúc (Q45).
_Avoid_: Session, lượt

**Mượn**:
Lấy **Thiết bị** ra khỏi **Ô** rồi **Quẹt thiết bị**.

**Trả**:
**Quẹt thiết bị** rồi đặt nó vào đúng **Ô** của nó.

## Kết quả

**OK / NG**:
Kết quả cuối của một **Phiên** hoặc một thao tác: OK là đúng quy trình, NG là có sai lệch.

**Sự cố**:
Bản ghi một NG cụ thể (ai, **Tủ** nào, **Thiết bị**/**Ô** nào, loại sai lệch, lúc nào), lưu lại để thông báo và xử lý sau.

**Kiểu lỗi**:
Loại của một **Sự cố**, lấy từ một danh sách cố định (ví dụ: không đóng cửa, lấy không quẹt, trả sai người).
_Avoid_: Mã lỗi, loại cảnh báo
_Avoid_: Lỗi, cảnh báo, incident
