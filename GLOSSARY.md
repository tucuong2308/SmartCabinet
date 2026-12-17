# Smart Cabinet

Tủ thiết bị thông minh: nhân viên quẹt thẻ để mở tủ, mượn hoặc trả thiết bị, và hệ thống ghi nhận mọi sai lệch để xử lý sau.

Bản **chỉ RFID** (nhánh `rfid-only`): **Tủ** không có cảm biến ô; mượn hay trả chỉ dựa vào **Quẹt thiết bị**.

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
Vị trí cố định của đúng một **Thiết bị** trong **Tủ**, xác định bằng tầng và số thứ tự trong tầng, lấy từ cột `Cabinet_Slot` (`Lx-S0y` = tầng x, **Ô** số y). Tầng 1–3 có 8 **Ô**, tầng 4 có 9. **Thiết bị** có `Cabinet_Slot` trống, sai dạng hoặc trùng **Ô** với thiết bị khác thì nằm "ngoài sơ đồ", không có **Ô**. Quẹt **Trả** một **Thiết bị** thì **Ô** của nó sáng vàng trên màn hình (chỉ chỗ đặt) tới khi cửa đóng; cửa có mở lại mà không **Quẹt thẻ** thì cũng không sáng lại.
_Avoid_: Slot, ngăn

**Thiết bị**:
Đồ vật được mượn, mang một **Tem** và thuộc về một **Ô** (trừ khi nằm "ngoài sơ đồ").
_Avoid_: Equipment, item

**Tem**:
Nhãn UHF RFID gắn trên **Thiết bị**.
_Avoid_: Mã thiết bị, tag

## Thao tác

**Quẹt thẻ**:
**Người dùng** đưa thẻ nhân viên vào đầu đọc thẻ để mở **Phiên**.

**Quẹt thiết bị**:
**Người dùng** đưa chính **Thiết bị** (có **Tem**) qua đầu đọc UHF; **Thiết bị** đang sẵn sàng thì là **Mượn**, đang được mượn thì là **Trả**. Trong một **Phiên**, mỗi **Thiết bị** chỉ được quẹt một lần; lượt quẹt chỉ được tính nếu cửa có mở trong **Phiên** đó.
_Avoid_: Scan RFID, quét tem

**Phiên**:
Khoảng thời gian từ khi một **Người dùng** **Quẹt thẻ** mở **Tủ** đến 1 phút sau khi cửa đóng (trong 1 phút đó **Người dùng** chỉ còn **Mượn** được, không **Trả** được; cửa đã khóa, ai **Quẹt thẻ** trong 1 phút đó, kể cả chính **Người dùng**, là mở **Phiên** mới); quá 5 phút mà cửa chưa đóng thì **Phiên** vẫn tiếp tục nhưng đã NG. Không **Quẹt thiết bị** nào thì coi như **Người dùng** không mượn, không trả gì. Cửa đang mở thì không ai **Quẹt thẻ** được, kể cả chính **Người dùng**; đóng cửa rồi **Quẹt thẻ** là mở **Phiên** mới.
_Avoid_: Session, lượt

**Mượn**:
**Quẹt thiết bị** đang sẵn sàng trong một **Phiên**.

**Trả**:
**Quẹt thiết bị** đang được mượn trong một **Phiên**, rồi đặt nó vào **Ô** của nó.

## Kết quả

**OK / NG**:
Kết quả cuối của một **Phiên** hoặc một thao tác: OK là đúng quy trình, NG là có sai lệch.

**Sự cố**:
Bản ghi một NG cụ thể (ai, **Tủ** nào, **Thiết bị**/**Ô** nào, loại sai lệch, lúc nào), lưu lại để thông báo và xử lý sau.

**Kiểu lỗi**:
Loại của một **Sự cố**, lấy từ một danh sách cố định (chỉ còn: không đóng cửa, trả thay người khác).
_Avoid_: Mã lỗi, loại cảnh báo
_Avoid_: Lỗi, cảnh báo, incident
