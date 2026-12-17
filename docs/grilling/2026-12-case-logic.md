# Grilling: logic cho các trường hợp trong sheet `cases`

- Ngày: 2026-12-07 → 2026-12-08
- Nguồn: `Smart_cabinet_flow__interface.xlsx` (sheet `flow` và `cases`)
- Thuật ngữ: xem [`GLOSSARY.md`](../../GLOSSARY.md)
- Quyết định kiến trúc: [`docs/adr/0001-history-borrow-and-return-as-separate-rows.md`](../adr/0001-history-borrow-and-return-as-separate-rows.md)

Mỗi mục ghi: câu hỏi → đề xuất ban đầu → câu trả lời của người dùng → **chốt**.

---

## Ghi chú mở đầu

> "Bước quẹt thiết bị chính là dùng thiết bị để quẹt."

**Chốt:** **Quẹt thiết bị** = đưa chính thiết bị (có tem UHF) qua đầu đọc UHF.

---

## Vòng 1

### Q1 — "Tủ tự đóng sau 5'" nghĩa là gì?
- Đề xuất: sau 5' kết thúc phiên, giữ cảnh báo cửa mở trên màn hình.
- Trả lời: không đóng tủ thì cảnh báo; khóa sẽ tự nhả ra để bảo vệ khóa (đã có trong code).
- **Chốt:** firmware cắt relay sau 2 phút (`RELAY_MAX_ON_MS`) để bảo vệ solenoid; mốc 5 phút chỉ để **cảnh báo**. Xem thêm Q10, Q22.

### Q2 — Ai gửi mail?
- Đề xuất: server API gửi mail.
- Trả lời: thiết kế chỗ lưu thông tin vào database; người dùng sẽ tự làm **bot** đọc dữ liệu mới và gửi thông báo.
- **Chốt:** app chỉ ghi vào database; bot của người dùng đọc và gửi thông báo (kể cả mốc 15 phút). Không thiết kế database mới (xem Q14).

### Q3 — PIC và G6 up là ai?
- Đề xuất: PIC = người phụ trách tủ (theo tủ); G6 up = quản lý cấp G6 trở lên thuộc bộ phận người mượn.
- Trả lời: đúng.
- **Chốt:** như đề xuất.

### Q4 — Khi trả, thứ tự quẹt/đặt?
- Đề xuất: chấp nhận cả hai thứ tự.
- Trả lời: phải **quẹt rồi đặt**, vì mã được gắn trên thiết bị.
- **Chốt:** Trả = quẹt thiết bị rồi đặt vào Ô. (Code hiện đang bắt đặt trước khi `SENSOR_ENFORCE` bật → phải đổi.)

### Q5 — Khi nào chốt OK/NG, mail 15' tính từ đâu?
- Đề xuất: chốt khi phiên kết thúc; sự cố tự đóng nếu được sửa trong 15'.
- Trả lời: người khác mở phiên mới thì ghi nhận ngay phiên cũ không đóng; nếu cùng một người thì gia hạn thêm 5' và nối vào phiên cũ.
- **Chốt:** xem Q11, Q19, Q21, Q25.

### Q6 — Có thêm các trường hợp chỉ có trong sheet `flow`?
- Đề xuất: "trả mà không quẹt" xử lý như Mượn – TH3; "quẹt mượn mà không lấy" thì từ chối.
- Trả lời: trả mà không quẹt thì lưu lỗi tương tự vào database; quẹt mượn mà không lấy thì kệ, coi như người mượn quẹt lỗi.
- **Chốt:** "Returned without scan" là một lỗi; quẹt mượn khi chưa lấy → từ chối lượt quẹt, không ghi lỗi (Q18).

### Q7 — Thiết bị không có cảm biến?
- Đề xuất: bỏ qua kiểm tra cảm biến.
- Trả lời: hiện tại để thế vì là demo; sau này tất cả đều có cảm biến.
- **Chốt:** xem Q18, Q23.

### Q8 — Trả hộ / trả nhầm (Trả TH5–8) có ghi nhận trả không?
- Đề xuất: có, đóng mượn của người gốc, mail ngay.
- Trả lời: các lỗi được lưu vào database và xử lý định kỳ.
- **Chốt:** xem Q15.

### Q9 — Cảnh báo trên màn hình hiện đến khi nào?
- Đề xuất: hiện liên tục ở ô NOTICE cho tới khi xử lý; chưa làm đèn/chuông.
- Trả lời: đúng.
- **Chốt:** như đề xuất.

---

## Vòng 2

### Q10 — Mốc 5 phút tính từ đâu?
- Đề xuất: từ lúc cửa mở trong phiên; hết 5' mà cửa còn mở → lỗi + cảnh báo đỏ, phiên vẫn tiếp tục.
- Trả lời: đúng.
- **Chốt:** như đề xuất.

### Q11 — Quẹt thẻ khi phiên trước còn mở?
- Đề xuất: người khác quẹt → đóng phiên cũ, ghi lỗi không đóng cửa; cùng người → gia hạn 5'.
- Trả lời: sửa lại — người đầu tiên mở mà không đóng **quá 5'** thì lưu lỗi; người khác quẹt khi **chưa đến 5'** thì "cứu" luôn người đầu tiên.
- **Chốt:** xem Q19.

### Q12 — Sự cố ghi khi nào?
- Đề xuất: ghi ngay khi phát hiện.
- Trả lời: ghi khi phiên kết thúc; (lúc đó) hết 5' cũng tính là phiên kết thúc.
- **Chốt:** ghi khi phiên kết thúc. Định nghĩa "kết thúc" được sửa ở Q22.

### Q13 — App ghi sự cố bằng cách nào (endpoint mới, hàng đợi offline)?
- Trả lời: không cần, kệ đi.
- **Chốt:** không thiết kế endpoint/hàng đợi riêng cho sự cố.

### Q14 — Database là loại gì?
- Trả lời: SQL Server; sẽ gửi bảng lịch sử và bảng current; **không thiết kế database mới**.
- **Chốt:** dùng bảng có sẵn (xem Q34–Q40).

### Q15 — Trả hộ/trả nhầm có ghi giao dịch trả không?
- Đề xuất: có, kèm sự cố "Trả sai người".
- Trả lời: đúng, ghi vào ô sự cố trả sai người.
- **Chốt:** vẫn ghi giao dịch trả + lỗi `Returned by another person`.

### Q16 — Giao dịch trả ghi lúc nào?
- Đề xuất: ghi ngay khi quẹt; kiểm tra cảm biến lúc phiên kết thúc.
- Trả lời: khi phiên kết thúc, tức là đóng cửa hoặc hết 5'.
- **Chốt:** kiểm tra vị trí lúc phiên kết thúc (định nghĩa "kết thúc" theo Q22).

### Q17 — "Đặt nhầm Ô" và "trả không quẹt" có phân biệt được không?
- Đề xuất: không đoán, ghi theo sự thật đo được.
- Trả lời: sao hệ thống lại không phân biệt được?
- Giải thích: cảm biến ô chỉ biết "có vật hay không", không biết là thiết bị nào; nhưng trong cùng một phiên có thể suy ra.
- **Chốt:** xem Q20.

### Q18 — Quẹt mượn mà không lấy?
- Đề xuất: từ chối, không ghi lỗi; thiết bị chưa có cảm biến vẫn cho mượn theo DB.
- Trả lời: thiết bị chưa có cảm biến là **thiết bị ảo**, không thao tác gì trên đó cả.
- **Chốt:** từ chối lượt quẹt, không ghi lỗi.

---

## Vòng 3

### Q19 — "Cứu người đầu tiên"
- Đề xuất: B quẹt trước 5' → phiên A kết thúc không có lỗi cửa; các lỗi khác của A vẫn ghi cho A. Không ai quẹt và hết 5' → A bị lỗi cửa.
- Trả lời: đúng.
- **Chốt:** như đề xuất.

### Q20 — Suy ra "đặt nhầm Ô"
- Đề xuất: nếu đúng một thiết bị đã quẹt trả mà Ô trống và đúng một Ô có vật lạ → ghi "đặt sai vị trí" kèm Ô; còn lại ghi theo sự thật.
- Trả lời: đúng.
- **Chốt:** như đề xuất; cả hai đều ghi là `Wrong return position` (Q27).

### Q21 — Cùng người quẹt thẻ lại
- Đề xuất: trước 5' → gia hạn 5', vẫn phiên cũ.
- Trả lời: đúng.
- **Chốt:** như đề xuất (sau 5' xem Q25).

### Q22 — Khoảng sau 5' đến khi cửa đóng
- Đề xuất: coi như không có phiên, ô lệch tô vàng.
- Trả lời: đổi đi — hết 5' **chưa** hết phiên; phiên chỉ kết thúc khi có **người mới quẹt sau 5'** hoặc **cửa đóng**.
- **Chốt:** Phiên kết thúc khi cửa đóng hoặc người khác quẹt thẻ; quá 5' thì phiên vẫn tiếp tục nhưng đã NG.

### Q23 — Quẹt thiết bị ảo
- Trả lời: chưa có; sẽ không có trường hợp quẹt thiết bị không có cảm biến.
- **Chốt:** không xử lý.

### Q24 — Quá 5' rồi chính A đóng cửa
- Đề xuất: vẫn ghi lỗi không đóng cửa cho A.
- Trả lời: đúng.
- **Chốt:** như đề xuất.

### Q25 — Quá 5' rồi chính A quẹt lại
- Đề xuất: nối phiên cũ, gia hạn 5', lỗi cửa vẫn giữ.
- Trả lời: đúng.
- ~~**Chốt:** như đề xuất.~~
- **Đổi lại (2026-12-08, khi làm #5):** quá 5' mà chính A quẹt lại thì coi như **Phiên mới**: Phiên cũ kết thúc, mọi dòng của nó mang `Door not closed`; Phiên mới của A tính mốc 5' lại từ đầu (gửi lại lệnh mở khóa nếu khóa đã nhả). Trước 5' vẫn gia hạn như Q21.

---

## Vòng 4

### Q26 — Phiên mở tủ mà không lấy thiết bị
- Câu hỏi của người dùng: phiên mở tủ mà không lấy thiết bị nào thì vẫn lưu lịch sử được không?
- Đề xuất: một dòng lịch sử không có thiết bị.
- **Chốt:** có, xem Q36.

### Q27 — Danh sách kiểu lỗi
- Đề xuất: 5 kiểu lỗi + trống = OK.
- Trả lời: đúng.
- **Chốt:** như đề xuất (tên chuyển sang tiếng Anh ở Q30).

| Trường hợp (sheet `cases`) | Lỗi |
|---|---|
| Mượn 0, Trả 0 (tủ không mở) | Không ghi; người dùng liên hệ TIM |
| Mượn 1, 5 · Trả 1 | OK |
| Mượn 2, 6 · Trả 2 | Door not closed |
| Mượn 3 | Taken without scan |
| Mượn 4 | Taken without scan, Door not closed |
| Trả 3 | Wrong return position |
| Trả 4 | Wrong return position, Door not closed |
| Trả 5 | Returned by another person |
| Trả 6 | Returned by another person, Door not closed |
| Trả 7 | Returned by another person, Wrong return position |
| Trả 8 | Returned by another person, Wrong return position, Door not closed |
| sheet `flow` – trả không quẹt | Returned without scan |

### Q28 — Một dòng có nhiều lỗi
- Trả lời: ghi lỗi không đóng cửa và các lỗi còn lại cho **tất cả các thiết bị**.
- **Chốt:** `Door not closed` ghi vào mọi dòng thiết bị của phiên, cùng với lỗi riêng của từng thiết bị.

### Q29 — Lỗi nằm ở đâu
- Trả lời: có cột **`NGName`** lưu tất cả lỗi; nhiều lỗi cách nhau bằng dấu `,`. Tên lỗi chuyển sang **tiếng Anh** (màn hình dùng tiếng Anh), lưu dạng chuỗi tự nhiên.
- **Chốt:** `NGName` = các lỗi tiếng Anh nối bằng `, `; trống = OK.

---

## Vòng 5

### Q30 — Tên lỗi tiếng Anh
- Trả lời: có.
- **Chốt:**

| Lỗi | `NGName` |
|---|---|
| Cửa mở quá 5 phút | `Door not closed` |
| Lấy thiết bị mà không quẹt | `Taken without scan` |
| Đã quẹt trả nhưng Ô trống / đặt nhầm Ô | `Wrong return position` |
| Ô có vật mà không có lượt quẹt | `Returned without scan` |
| Người trả khác người mượn | `Returned by another person` |

Thứ tự trong chuỗi: lỗi của thiết bị trước, `Door not closed` sau cùng.

### Q31 — "Taken without scan" ghi vào đâu?
- Đề xuất: thêm dòng lịch sử, không đổi trạng thái thiết bị.
- Trả lời: vẫn đổi.
- **Chốt:** ghi như một lần mượn bình thường đứng tên người của phiên (bảng current chuyển sang đang mượn) + `Taken without scan`.

### Q32 — "Returned without scan" ghi vào đâu?
- Câu hỏi của người dùng: "khoản mượn đang mở" là gì?
- **Chốt:** theo Q33 — một dòng trả mới + `Returned without scan`; bảng current về sẵn sàng.

### Q33 — Mô hình bảng lịch sử
- Người dùng: lịch sử chỉ ghi ai lấy gì, trả gì và lỗi của nó; không cần cột "khoản mượn đang mở"; thông tin thiết bị đang do ai mượn nằm ở một bảng khác. Lấy và trả nên được lưu thành **2 dòng riêng**.
- Ghi chú: server hiện tại khi trả thì điền vào dòng mượn cũ (`updateStatusReturned`, `historyClosed`) → phải đổi phía server.
- **Chốt:** mượn và trả là 2 dòng riêng (ADR 0001).

---

## Vòng 6 — bảng có sẵn

Bảng lịch sử (cột): `ID, historyNo, controlNo, Category, Cabinet, equipmentName, borrower, Borrow_Name, Code_Solenoid, borrowDate, Dept, Location, LENDING_SPECIAL_*, returnStatus, returnNGReason, returnDate, returnVerifier, verifyReturnDate, Flag, MasterKey_Time, NGName`

Bảng current (cột): `ID, controlNo, NameOf_Equipment, VietNamese_Name, Using_Status, Borrow, Picture, ENG_ControlNo, Category1, Factory, Location, Cabinet, LENDING_Requester, LENDING_requestDept, LENDING_requestDate, LENDING_verifyDate, RETURN_Requester, RETURN_requestDept, RETURN_requestDate, RETURN_verifyDate, RFID_codes, Layer, Cabinet_Slot, Sensor, Status_RFID`

### Q34 — Phân biệt dòng mượn và dòng trả
- Đề xuất: dòng mượn có `borrowDate`, các cột `return*` NULL; dòng trả có `returnStatus='Returned'`, `returnDate`, `returnVerifier`, `borrowDate` NULL.
- Trả lời: đúng.
- **Chốt:** như đề xuất.

### Q35 — Ai là "người" trên dòng trả
- Đề xuất: `borrower` = người mượn gốc, `returnVerifier` = người thực sự quẹt trả.
- Trả lời: `borrower` là mã nhân viên, `Borrow_Name` là tên.
- Trả lời bổ sung: `returnVerifier` hiện tại cứ để là `175885` — đây là **người kiểm tra thiết bị**, không phải người trả.
- **Chốt:** `returnVerifier` = mã người kiểm tra thiết bị, cố định `175885` (đặt trong cấu hình). Ai là người trên dòng trả: xem Q41.

### Q36 — Dòng cho phiên không lấy gì
- Đề xuất: `controlNo`/`equipmentName`/`Category` NULL; `borrower` = người mở; `borrowDate` = giờ mở; `NGName` trống hoặc `Door not closed`.
- Trả lời: đúng.
- **Chốt:** như đề xuất.

### Q37 — Các cột chưa rõ (`historyNo`, `Cabinet`, `returnNGReason`, `Flag`, `MasterKey_Time`)
- Trả lời: tạm thời không cần.
- **Chốt:** app không ghi các cột này.

### Q38 — Dữ liệu cũ
- Đề xuất: giữ nguyên, quy ước mới áp dụng từ nay.
- Trả lời: đúng.
- **Chốt:** như đề xuất.

### Q39 — Cập nhật bảng current
- Đề xuất: mượn (kể cả Taken without scan) → `Using_Status='Lending'` + `LENDING_*` theo người của phiên; trả (kể cả Returned without scan / by another person) → `Using_Status='In Use'` + `RETURN_*` theo người thực sự trả.
- Trả lời: đúng.
- Bổ sung (2026-12-08): khi trả, server **xóa** `LENDING_*` (đặt NULL), vì có chương trình khác đọc `LENDING_Requester` có giá trị là thiết bị đang được mượn.
- **Chốt:** như đề xuất.

### Q40 — Cột `Status_RFID`
- Trả lời: hiện tại không dùng.
- **Chốt:** app không ghi cột này.

### Q41 — Ai là người trên dòng trả (`borrower`, `Borrow_Name`, `Code_Solenoid`, `Dept`)?
- Đề xuất: (a) người thực sự trả (người của phiên); người mượn gốc tra từ dòng mượn trước đó.
- Trả lời: a.
- **Chốt:** mọi dòng lịch sử ghi người **thực sự thao tác**. Với "Returned by another person", dòng trả đứng tên người trả; người mượn gốc xem ở dòng mượn trước đó của thiết bị.

### Q42 — Không biết Người mượn (`LENDING_Requester` trống) khi trả (thêm khi làm #7, 2026-12-08)
- Đề xuất: vẫn nhận trả, **không** gắn `Returned by another person` (không có gì để so; tránh ghi lỗi oan).
- Trả lời: giữ như đề xuất.
- **Chốt:** như đề xuất.

### Q43 — Quẹt bù sau khi đóng cửa (2026-12-09)
- Bối cảnh: bản app gốc giữ phiên khi cửa đóng mà còn ô đỏ, cho quẹt bù; bản theo Q-case kết thúc phiên ngay khi cửa đóng.
- Trả lời: cho quẹt bù, nhưng:
  - chỉ ô **"Đã lấy"** (thiết bị đã lấy ra mà chưa quẹt) được quẹt bù, trong **3 phút** sau khi cửa đóng; ô "Đã đặt" (đặt vào mà chưa quẹt) vẫn chốt lỗi khi cửa đóng, vì tem nằm trong tủ đã khóa (Q4);
  - **người khác quẹt thẻ** thì chốt lỗi ngay;
  - **chỉ ghi lỗi cho thiết bị mà người đó lấy** (ô đã trống từ trước khi mở phiên không tính cho người của phiên).
- **Chốt:**
  - Cửa đóng mà còn ô "Đã lấy" do người của phiên lấy → phiên **chưa kết thúc**, chờ quẹt bù tối đa 3 phút (`LATE_SCAN_S`). Trong lúc chờ chỉ quẹt được thiết bị của các ô đó.
  - Quẹt hết → phiên kết thúc, dòng mượn không lỗi. Hết 3 phút → phiên kết thúc, ô còn lại ghi `Taken without scan` cho người đã lấy.
  - Người khác quẹt thẻ trong lúc chờ → phiên cũ kết thúc ngay, lỗi ghi cho người đã lấy; người mới mở phiên của mình.
  - Mốc 5 phút (`Door not closed`) xét tại lúc cửa đóng, không tính thời gian chờ quẹt bù. Mở cửa lại trong lúc chờ → phiên tiếp tục bình thường, thời gian cửa đóng không tính vào mốc 5 phút.

### Q44 — Người khác quẹt thẻ khi cửa đang mở (2026-12-09)
- Bối cảnh: trước đây người khác quẹt thẻ lúc cửa đang mở thì nhận tủ ngay — phiên cũ kết thúc (quẹt trước mốc 5' thì phiên cũ không bị lỗi cửa), phiên mới bắt đầu khi cửa vẫn mở (Q11, Q19).
- Trả lời: thẻ nhân viên chỉ quẹt được khi tủ đang đóng; người khác đến quẹt lúc tủ đang mở thì không nhận, phải đóng tủ rồi quẹt lại.
- **Chốt:**
  - Cửa đang mở mà **người khác** quẹt thẻ → không nhận, không xác thực, phiên đang mở vẫn tiếp tục; màn hình báo "Tủ đang MỞ - chưa nhận thẻ. Vui lòng ĐÓNG CỬA TỦ rồi quẹt thẻ lại." và ghi audit `CARD_REJECTED_DOOR_OPEN`. Cửa mở khi không có phiên cũng vậy.
  - Vẫn dùng được khi cửa mở: **chính người của phiên** quẹt lại (gia hạn / phiên mới khi quá 5', Q21, Q25) và **thẻ admin** giải phóng ô đỏ.
  - Người khác vẫn nhận tủ được khi phiên còn mở mà cửa **đã đóng**: đang chờ quẹt bù (Q43), hoặc đã mở khóa mà cửa chưa mở.
  - Hệ quả: người khác không còn "cứu" được phiên trước khỏi `Door not closed`; cửa mở quá 5' thì người của phiên bị lỗi cửa.
- **Bản chỉ RFID (nhánh `rfid-only`, #16):** cửa mở thì không ai quẹt thẻ được, kể cả chính người của phiên; không còn gia hạn (Q21, Q25) và thẻ admin. Cửa đóng thì quẹt thẻ (của ai cũng được) mở Phiên mới.

### Q45 — Ghi lịch sử theo trước / sau Phiên; trả có hướng dẫn ô cam (2026-12-09)
- Bối cảnh: lịch sử ghi theo từng lượt quẹt + từng lần Ô đổi. Tủ là thiết bị IoT: cảm biến nhiễu, người dùng lấy ra đặt vào nhiều lần, nên cách "bấm nút" ghi sai (VD quẹt mượn rồi đặt lại vẫn ghi Mượn; trả, đặt vào rồi lấy ra lại ghi Wrong return position).
- Trả lời:
  - Ghi theo **trước / sau** của Phiên: khi Phiên kết thúc mới tính.
  - Trả: **quẹt RFID trước**, ô của thiết bị sáng **màu cam** để hướng dẫn; đặt xong mới quẹt thiết bị tiếp theo. Chỉ áp dụng cho Trả; Mượn vẫn lấy ra rồi quẹt (tem gắn trên thiết bị).
  - Ô không khớp dữ liệu → **màu tím**.
  - Quẹt trả mà Ô của thiết bị trống lúc kết thúc: số thiết bị đặt vào **≥** số quẹt → sai vị trí; **<** → chưa trả.
- **Chốt:**
  - Lượt quẹt chỉ ghi nhận thiết bị có được quẹt hay không. Khi Phiên kết thúc, với mỗi thiết bị có Cảm biến ô, so trạng thái DB lúc mở Phiên với Ô lúc kết thúc:
    - sẵn sàng, Ô kết thúc trống: có quẹt → Mượn; không quẹt mà Ô lúc mở có vật → Mượn + `Taken without scan`;
    - đang mượn, Ô kết thúc có vật: có quẹt → Trả; không quẹt mà Ô lúc mở trống → Trả + `Returned without scan`;
    - Ô như lúc mở → **không ghi gì** (lấy ra đặt lại, quẹt mượn rồi đặt lại, trả rồi mượn lại trong cùng Phiên, nhiễu);
    - đang mượn, có quẹt trả mà Ô của nó kết thúc trống: n thiết bị như vậy, m Ô của thiết bị đang mượn bị lấp mà không quẹt. m ≥ n → Trả + `Wrong return position`; m < n → **chưa trả** (không ghi dòng Trả, thiết bị vẫn đứng tên người mượn). Khi n > 0, các Ô bị lấp không ghi `Returned without scan` (không biết ô nào chứa thiết bị nào) mà để tím cho PIC kiểm tra.
  - Ô lúc mở đã lệch DB thì không quy lỗi cho người của Phiên. Dòng có quẹt giữ giờ / người / `Returned by another person` của lượt quẹt.
  - Hệ quả với sheet: Trả 3, 4, 7, 8 (quẹt trả mà không đặt vào) thành **chưa trả** — chỉ còn dòng mở tủ (kèm `Door not closed` nếu có), không còn dòng Trả + `Wrong return position`.
  - Màu ô: xanh lá = sẵn sàng, xám = đang mượn, **cam** = vừa quẹt trả, đặt vào ô này, **tím** = không khớp dữ liệu (trong Phiên nhấp nháy). Màn hình chỉ hướng dẫn đặt vào ô cam; **không báo "đặt nhầm"**: ô tím chỉ nghĩa là dữ liệu không khớp, cần PIC kiểm tra (chưa chắc do đặt nhầm). Chưa đặt vào ô cam thì không quẹt được thiết bị khác.
  - Giới hạn cảm biến (chỉ biết có vật hay không): đặt thiết bị khác vào ô của thiết bị vừa trả, hoặc tráo ô hai thiết bị, không phát hiện được; mượn X rồi đặt thiết bị khác vào ô X thì X được coi như vẫn trong tủ.
