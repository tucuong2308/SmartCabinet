const sql = require("mssql");
const { getPool } = require("../db");

const Equipment_Tool_PC =
  process.env.Equipment_Tool_PC || "[MasterKey].[dbo].[Equipment_Tool_PC]";

const Equipment_Tool_PC_LendingHistory =
  process.env.Equipment_Tool_PC_LendingHistory ||
  "[MasterKey].[dbo].[Equipment_Tool_PC_LendingHistory]";

// Quy ước Using_Status của bảng thiết bị: 'In Use' = trong tủ (sẵn sàng) | 'Lending' = đang mượn
const STATUS_IN_CABINET = "In Use";
const STATUS_LENDING = "Lending";

const serverError = (res, error) => {
  console.error("LỖI SQL:", error);
  return res.status(500).json({
    code: 500,
    result: "NG",
    message: "Lỗi kết nối cơ sở dữ liệu",
  });
};

const badRequest = (res) =>
  res
    .status(400)
    .json({ code: 400, result: "NG", message: "Thiếu dữ liệu đầu vào" });

/**
 * Đọc thiết bị theo tag và KHÓA dòng đó tới hết transaction
 * (2 người quét cùng lúc không thể cùng mượn / cùng trả 1 thiết bị).
 */
const lockEquipment = async (transaction, rfid) => {
  const result = await new sql.Request(transaction).input(
    "RFID_codes",
    sql.VarChar,
    rfid,
  ).query(`
      SELECT TOP 1 *
      FROM ${Equipment_Tool_PC} WITH (UPDLOCK, HOLDLOCK)
      WHERE LTRIM(RTRIM(RFID_codes)) = @RFID_codes
    `);
  return result.recordset[0];
};

/**
 * Thiết bị không tồn tại -> 404; sai trạng thái -> 409 kèm trạng thái hiện tại.
 */
const rejectEquipment = async (transaction, res, equipment, expected) => {
  await transaction.rollback();
  if (!equipment) {
    return res
      .status(404)
      .json({ code: 404, result: "NG", message: "Không tìm thấy thiết bị" });
  }
  return res.status(409).json({
    code: 409,
    result: "NG",
    message: `Thiết bị ${equipment.controlNo} đang ở trạng thái '${equipment.Using_Status}' (cần '${expected}')`,
    Using_Status: equipment.Using_Status,
  });
};

/**
 * Thêm một dòng LendingHistory. Mượn, trả và mở tủ đều THÊM dòng mới, không sửa dòng cũ.
 * Cột nào không truyền thì để NULL.
 */
const insertHistoryRow = (request, row) =>
  request
    .input("controlNo", sql.VarChar, row.controlNo ?? null)
    .input("Category", sql.VarChar, row.Category ?? null)
    .input("equipmentName", sql.NVarChar, row.equipmentName ?? null)
    .input("borrower", sql.VarChar, row.borrower)
    .input("Borrow_Name", sql.NVarChar, row.Borrow_Name ?? null)
    .input("Code_Solenoid", sql.VarChar, row.Code_Solenoid ?? null)
    .input("Dept", sql.VarChar, row.Dept ?? null)
    .input("Location", sql.VarChar, row.Location ?? null)
    .input("borrowDate", sql.DateTime, row.borrowDate ?? null)
    .input("returnStatus", sql.VarChar, row.returnStatus ?? null)
    .input("returnDate", sql.DateTime, row.returnDate ?? null)
    .input("returnVerifier", sql.VarChar, row.returnVerifier ?? null)
    .input("verifyReturnDate", sql.DateTime, row.verifyReturnDate ?? null)
    .input("NGName", sql.NVarChar, row.NGName || null).query(`
      INSERT INTO ${Equipment_Tool_PC_LendingHistory}
      (controlNo, Category, equipmentName, borrower, Borrow_Name, Code_Solenoid, Dept, Cabinet,
       borrowDate, returnStatus, returnDate, returnVerifier, verifyReturnDate, NGName)
      VALUES
      (@controlNo, @Category, @equipmentName, @borrower, @Borrow_Name, @Code_Solenoid, @Dept, @Location,
       @borrowDate, @returnStatus, @returnDate, @returnVerifier, @verifyReturnDate, @NGName)
    `);

/** Thông tin thiết bị lấy từ chính dòng Equipment, không tin dữ liệu client. */
const equipmentColumns = (equipment) => ({
  controlNo: equipment.controlNo,
  Category: equipment.Category ?? equipment.Category1 ?? null,
  equipmentName: equipment.NameOf_Equipment ?? equipment.controlNo,
});

/**
 * Thêm lịch sử mượn thiết bị (giữ cho tương thích; Pi bản mới dùng borrowEquipment)
 */
const insertLendingHistory = async (req, res) => {
  try {
    const pool = await getPool();

    const {
      controlNo,
      Category,
      equipmentName,
      borrower,
      Borrow_Name,
      Code_Solenoid,
      borrowDate,
      Dept,
      Location,
    } = req.body;

    if (!controlNo || !borrower || !Code_Solenoid || !borrowDate) {
      return res.status(400).json({
        code: 400,
        result: "NG",
        message: "Thiếu thông tin bắt buộc",
      });
    }

    const query = `
      INSERT INTO ${Equipment_Tool_PC_LendingHistory}
      (controlNo, Category, equipmentName, borrower, Borrow_Name, Code_Solenoid, borrowDate, Dept, Cabinet)
      VALUES
      (@controlNo, @Category, @equipmentName, @borrower, @Borrow_Name, @Code_Solenoid, @borrowDate, @Dept, @Location)
    `;

    const result = await pool
      .request()
      .input("controlNo", sql.VarChar, controlNo)
      .input("Category", sql.VarChar, Category)
      .input("equipmentName", sql.VarChar, equipmentName)
      .input("borrower", sql.VarChar, borrower)
      .input("Borrow_Name", sql.NVarChar, Borrow_Name)
      .input("Code_Solenoid", sql.VarChar, Code_Solenoid)
      .input("borrowDate", sql.DateTime, borrowDate)
      .input("Dept", sql.VarChar, Dept)
      .input("Location", sql.VarChar, Location)
      .query(query);

    if (result.rowsAffected[0] === 0) {
      return res.status(500).json({
        code: 500,
        result: "NG",
        message: "Không thể thêm lịch sử mượn thiết bị",
      });
    }

    return res.json({
      code: 200,
      result: "OK",
      message: "Thêm lịch sử mượn thiết bị thành công",
      rowsAffected: result.rowsAffected[0],
    });
  } catch (error) {
    return serverError(res, error);
  }
};

/**
 * MƯỢN thiết bị: In Use -> Lending + thêm 1 dòng lịch sử, trong 1 transaction.
 * Body (Pi gửi): RFID_codes, Code, Borrow_Name, Code_Solenoid, Dept, Location, time, NGName
 */
const borrowEquipment = async (req, res) => {
  const {
    RFID_codes,
    Code,
    Borrow_Name,
    Code_Solenoid,
    Dept,
    Location,
    time,
    NGName,
  } = req.body;
  const rfid = String(RFID_codes || "").trim();

  if (!rfid || !Code || !time) return badRequest(res);

  let transaction;
  try {
    const pool = await getPool();
    transaction = new sql.Transaction(pool);
    await transaction.begin();

    const equipment = await lockEquipment(transaction, rfid);
    if (!equipment || equipment.Using_Status !== STATUS_IN_CABINET) {
      return rejectEquipment(transaction, res, equipment, STATUS_IN_CABINET);
    }

    // 1) Thiết bị: In Use -> Lending
    await new sql.Request(transaction)
      .input("RFID_codes", sql.VarChar, rfid)
      .input("Code", sql.VarChar, Code)
      .input("Dept", sql.VarChar, Dept)
      .input("time", sql.DateTime, time).query(`
        UPDATE ${Equipment_Tool_PC}
        SET
            Using_Status = '${STATUS_LENDING}',
            LENDING_Requester = @Code,
            LENDING_requestDept = @Dept,
            LENDING_requestDate = @time,
            LENDING_verifyDate = @time,
            Status_RFID = 1
        WHERE LTRIM(RTRIM(RFID_codes)) = @RFID_codes
          AND Using_Status = '${STATUS_IN_CABINET}'
      `);

    // 2) Thêm dòng lịch sử mượn
    await insertHistoryRow(new sql.Request(transaction), {
      ...equipmentColumns(equipment),
      borrower: Code,
      Borrow_Name,
      Code_Solenoid,
      Dept,
      Location: Location || equipment.Cabinet,
      borrowDate: time,
      NGName,
    });

    await transaction.commit();

    return res.json({
      code: 200,
      result: "OK",
      message: `Mượn thành công: ${equipment.controlNo}`,
      controlNo: equipment.controlNo,
    });
  } catch (error) {
    if (transaction) await transaction.rollback().catch(() => {});
    return serverError(res, error);
  }
};

/**
 * TRẢ thiết bị: Lending -> In Use + THÊM 1 dòng lịch sử trả (không sửa dòng mượn cũ), trong 1 transaction.
 * Người trên dòng trả (borrower) là người THỰC SỰ trả, có thể khác người mượn.
 * Body (Pi gửi): RFID_codes, Code, Borrow_Name, Code_Solenoid, Dept, Location, time, NGName, returnVerifier
 */
const updateStatusReturned = async (req, res) => {
  const {
    RFID_codes,
    Code,
    Borrow_Name,
    Code_Solenoid,
    Dept,
    Location,
    time,
    NGName,
    returnVerifier,
  } = req.body;
  const rfid = String(RFID_codes || "").trim();

  if (!rfid || !Code || !time) return badRequest(res);

  let transaction;
  try {
    const pool = await getPool();
    transaction = new sql.Transaction(pool);
    await transaction.begin();

    const equipment = await lockEquipment(transaction, rfid);
    if (!equipment || equipment.Using_Status !== STATUS_LENDING) {
      // Pi gửi lại một lần trả đã ghi -> 409 "đang In Use", không ghi trùng
      return rejectEquipment(transaction, res, equipment, STATUS_LENDING);
    }

    // 1) Thiết bị: Lending -> In Use, ghi RETURN_* và XÓA LENDING_* (chương trình khác đọc LENDING_Requester là "đang mượn").
    //    Ai mượn lần cuối vẫn còn ở dòng mượn trong LendingHistory.
    await new sql.Request(transaction)
      .input("RFID_codes", sql.VarChar, rfid)
      .input("Code", sql.VarChar, Code)
      .input("Dept", sql.VarChar, Dept)
      .input("time", sql.DateTime, time).query(`
        UPDATE ${Equipment_Tool_PC}
        SET
            Using_Status = '${STATUS_IN_CABINET}',
            RETURN_Requester = @Code,
            RETURN_requestDept = @Dept,
            RETURN_requestDate = @time,
            RETURN_verifyDate = @time,
            LENDING_Requester = NULL,
            LENDING_requestDept = NULL,
            LENDING_requestDate = NULL,
            LENDING_verifyDate = NULL,
            Status_RFID = 0
        WHERE LTRIM(RTRIM(RFID_codes)) = @RFID_codes
          AND Using_Status = '${STATUS_LENDING}'
      `);

    // 2) Thêm dòng lịch sử trả
    await insertHistoryRow(new sql.Request(transaction), {
      ...equipmentColumns(equipment),
      borrower: Code,
      Borrow_Name,
      Code_Solenoid,
      Dept,
      Location: Location || equipment.Cabinet,
      returnStatus: "Returned",
      returnDate: time,
      returnVerifier,
      verifyReturnDate: time,
      NGName,
    });

    await transaction.commit();

    return res.json({
      code: 200,
      result: "OK",
      message: `Trả thành công: ${equipment.controlNo}`,
      controlNo: equipment.controlNo,
    });
  } catch (error) {
    if (transaction) await transaction.rollback().catch(() => {});
    return serverError(res, error);
  }
};

/**
 * MỞ TỦ mà không mượn / trả thiết bị nào: thêm 1 dòng lịch sử không có thiết bị.
 * Body (Pi gửi): Code, Borrow_Name, Code_Solenoid, Dept, Location, time, NGName
 */
const openCabinet = async (req, res) => {
  const { Code, Borrow_Name, Code_Solenoid, Dept, Location, time, NGName } =
    req.body;

  if (!Code || !Location || !time) return badRequest(res);

  try {
    const pool = await getPool();
    await insertHistoryRow(pool.request(), {
      borrower: Code,
      Borrow_Name,
      Code_Solenoid,
      Dept,
      Location,
      borrowDate: time,
      NGName,
    });
    return res.json({ code: 200, result: "OK", message: "Đã ghi mở tủ" });
  } catch (error) {
    return serverError(res, error);
  }
};

/**
 * Xem lịch sử (mới nhất trước). Query: Cabinet (tùy chọn), limit (mặc định 200, tối đa 1000).
 */
const getLendingHistory = async (req, res) => {
  const Cabinet = String(req.query.Cabinet || "").trim();
  const limit = Math.min(Math.max(parseInt(req.query.limit, 10) || 200, 1), 1000);
  try {
    const pool = await getPool();
    const result = await pool
      .request()
      .input("Cabinet", sql.VarChar, Cabinet)
      .input("limit", sql.Int, limit).query(`
        SELECT TOP (@limit) *
        FROM ${Equipment_Tool_PC_LendingHistory}
        WHERE (@Cabinet = '' OR Cabinet = @Cabinet)
        ORDER BY COALESCE(returnDate, borrowDate) DESC
      `);
    return res.json({ code: 200, result: "OK", data: result.recordset });
  } catch (error) {
    return serverError(res, error);
  }
};

module.exports = {
  insertLendingHistory,
  borrowEquipment,
  updateStatusReturned,
  openCabinet,
  getLendingHistory,
};
