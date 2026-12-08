"""
Server giả lập API Smart Cabinet, theo hợp đồng API mới (docs/api-contract.md, ADR 0001).

Chỉ dùng thư viện chuẩn (http.server + sqlite3). Hai bảng cùng cột với DB thật:
    LendingHistory : bảng lịch sử, mỗi lần Mượn / Trả / mở tủ là một dòng riêng
    Equipment      : bảng current, trạng thái hiện tại của từng thiết bị
Thêm bảng Employee (giả lập) để tra nhân viên theo mã thẻ.

Chạy:
    python3 -m mock_server.server                 # cổng 8099, DB mock_server/mock.db
    python3 -m mock_server.server --reset         # xóa DB và nạp lại dữ liệu mẫu
    python3 -m mock_server.server --port 9000 --db :memory:

Trỏ app sang server giả lập:
    SMARTCABINET_API_BASE=http://127.0.0.1:8099/api.smartcabinet python3 main.py
"""
import argparse
import json
import os
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from mock_server import seed

BASE_PATH = "/api.smartcabinet"
DEFAULT_PORT = 8099
DEFAULT_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mock.db")

HISTORY_COLUMNS = (
    "ID", "historyNo", "controlNo", "Category", "Cabinet", "equipmentName", "borrower", "Borrow_Name",
    "Code_Solenoid", "borrowDate", "Dept", "Location", "LENDING_SPECIAL_dueDate", "LENDING_SPECIAL_Detail",
    "LENDING_SPECIAL_Location", "LENDING_SPECIAL_Approver1", "LENDING_SPECIAL_approve1Date",
    "LENDING_SPECIAL_Approver2", "LENDING_SPECIAL_approve2Date", "returnStatus", "returnNGReason", "returnDate",
    "returnVerifier", "verifyReturnDate", "Flag", "MasterKey_Time", "NGName",
)
EQUIPMENT_COLUMNS = (
    "ID", "controlNo", "NameOf_Equipment", "VietNamese_Name", "Using_Status", "Borrow", "Picture",
    "ENG_ControlNo", "Category1", "Factory", "Location", "Cabinet", "LENDING_Requester", "LENDING_requestDept",
    "LENDING_requestDate", "LENDING_verifyDate", "RETURN_Requester", "RETURN_requestDept", "RETURN_requestDate",
    "RETURN_verifyDate", "RFID_codes", "Layer", "Cabinet_Slot", "Sensor", "Status_RFID",
)
EMPLOYEE_COLUMNS = ("Code", "FullName", "Dept", "Code_Solenoid")

STATUS_LENDING = "Lending"
STATUS_IN_CABINET = "In Use"
RETURN_STATUS = "Returned"


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# =================================================================== kho dữ liệu
class Store:
    """Toàn bộ logic dữ liệu của server giả lập. Không biết gì về HTTP."""

    def __init__(self, db_path=":memory:"):
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._create_tables()
        if self._count("Equipment") == 0:
            self.load_seed()

    # ---------------------------------------------------------------- khởi tạo
    def _create_tables(self):
        hist = ", ".join(f"{c} {'INTEGER PRIMARY KEY AUTOINCREMENT' if c == 'ID' else 'TEXT'}"
                         for c in HISTORY_COLUMNS)
        equip = ", ".join(f"{c} {'INTEGER PRIMARY KEY AUTOINCREMENT' if c == 'ID' else 'TEXT'}"
                          for c in EQUIPMENT_COLUMNS)
        emp = ", ".join(f"{c} TEXT" for c in EMPLOYEE_COLUMNS)
        with self.conn:
            self.conn.execute(f"CREATE TABLE IF NOT EXISTS LendingHistory ({hist})")
            self.conn.execute(f"CREATE TABLE IF NOT EXISTS Equipment ({equip})")
            self.conn.execute(f"CREATE TABLE IF NOT EXISTS Employee ({emp})")

    def _count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def load_seed(self):
        with self._lock, self.conn:
            for row in seed.equipment_rows():
                cols = [c for c in EQUIPMENT_COLUMNS if c != "ID"]
                self.conn.execute(
                    f"INSERT INTO Equipment ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    [row.get(c) for c in cols])
            for row in seed.employee_rows():
                self.conn.execute("INSERT INTO Employee VALUES (?, ?, ?, ?)",
                                  [row.get(c) for c in EMPLOYEE_COLUMNS])

    # ---------------------------------------------------------------- đọc
    def _rows(self, sql, params=()):
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def cabinets(self):
        return self._rows("SELECT Cabinet, COUNT(*) AS TotalEquipment FROM Equipment "
                          "WHERE Cabinet IS NOT NULL GROUP BY Cabinet ORDER BY Cabinet")

    def equipment(self, cabinet):
        return self._rows("SELECT * FROM Equipment WHERE Cabinet = ? ORDER BY ID", (cabinet,))

    def lending(self, cabinet):
        """Thiết bị đang mượn trong tủ, kèm tên người mượn (Borrow_Name) để app hiển thị."""
        rows = self._rows("SELECT * FROM Equipment WHERE Cabinet = ? AND Using_Status = ? ORDER BY ID",
                          (cabinet, STATUS_LENDING))
        for r in rows:
            emp = self._employee_by_code(r.get("LENDING_Requester"))
            r["Borrow_Name"] = emp["FullName"] if emp else None
        return rows

    def employee_by_card(self, card_code):
        rows = self._rows("SELECT * FROM Employee WHERE Code_Solenoid = ?", (str(card_code).strip(),))
        return rows[0] if rows else None

    def _employee_by_code(self, code):
        if not code:
            return None
        rows = self._rows("SELECT * FROM Employee WHERE Code = ?", (str(code).strip(),))
        return rows[0] if rows else None

    def history(self, cabinet=None):
        if cabinet:
            return self._rows("SELECT * FROM LendingHistory WHERE Location = ? ORDER BY ID", (cabinet,))
        return self._rows("SELECT * FROM LendingHistory ORDER BY ID")

    # ---------------------------------------------------------------- ghi
    def _equipment_by_rfid(self, rfid):
        rows = self._rows("SELECT * FROM Equipment WHERE UPPER(RFID_codes) = UPPER(?)", (str(rfid or "").strip(),))
        if not rows:
            raise ApiError(404, f"Không tìm thấy thiết bị có RFID {rfid}")
        return rows[0]

    @staticmethod
    def _require(payload, *fields):
        missing = [f for f in fields if not str(payload.get(f) or "").strip()]
        if missing:
            raise ApiError(400, f"Thiếu trường: {', '.join(missing)}")

    @staticmethod
    def _ng(payload):
        value = str(payload.get("NGName") or "").strip()
        return value or None

    def _insert_history(self, row):
        cols = [c for c in HISTORY_COLUMNS if c != "ID" and c in row]
        cur = self.conn.execute(
            f"INSERT INTO LendingHistory ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [row[c] for c in cols])
        return cur.lastrowid

    def borrow(self, payload):
        """Mượn: thêm 1 dòng mượn + bảng current chuyển sang Lending."""
        self._require(payload, "RFID_codes", "Code", "time")
        with self._lock, self.conn:
            eq = self._equipment_by_rfid(payload["RFID_codes"])
            if eq["Using_Status"] == STATUS_LENDING:
                raise ApiError(409, f"Thiết bị {eq['controlNo']} đang được mượn")
            history_id = self._insert_history({
                "controlNo": eq["controlNo"],
                "Category": eq["Category1"],
                "equipmentName": eq["NameOf_Equipment"],
                "borrower": payload["Code"],
                "Borrow_Name": payload.get("Borrow_Name"),
                "Code_Solenoid": payload.get("Code_Solenoid"),
                "borrowDate": payload["time"],
                "Dept": payload.get("Dept"),
                "Location": payload.get("Location") or eq["Cabinet"],
                "NGName": self._ng(payload),
            })
            self.conn.execute(
                "UPDATE Equipment SET Using_Status = ?, LENDING_Requester = ?, LENDING_requestDept = ?, "
                "LENDING_requestDate = ?, LENDING_verifyDate = ? WHERE ID = ?",
                (STATUS_LENDING, payload["Code"], payload.get("Dept"), payload["time"], payload["time"], eq["ID"]))
        return {"result": "OK", "historyId": history_id}

    def return_(self, payload):
        """
        Trả: thêm 1 dòng trả (KHÔNG điền vào dòng mượn cũ) + bảng current về In Use.
        Xóa LENDING_* của bảng current: chương trình khác đọc LENDING_Requester có giá trị là "đang mượn".
        """
        self._require(payload, "RFID_codes", "Code", "time")
        with self._lock, self.conn:
            eq = self._equipment_by_rfid(payload["RFID_codes"])
            if eq["Using_Status"] != STATUS_LENDING:
                raise ApiError(409, f"Thiết bị {eq['controlNo']} chưa được mượn")
            history_id = self._insert_history({
                "controlNo": eq["controlNo"],
                "Category": eq["Category1"],
                "equipmentName": eq["NameOf_Equipment"],
                "borrower": payload["Code"],
                "Borrow_Name": payload.get("Borrow_Name"),
                "Code_Solenoid": payload.get("Code_Solenoid"),
                "Dept": payload.get("Dept"),
                "Location": payload.get("Location") or eq["Cabinet"],
                "returnStatus": RETURN_STATUS,
                "returnDate": payload["time"],
                "returnVerifier": payload.get("returnVerifier"),
                "verifyReturnDate": payload["time"],
                "NGName": self._ng(payload),
            })
            self.conn.execute(
                "UPDATE Equipment SET Using_Status = ?, RETURN_Requester = ?, RETURN_requestDept = ?, "
                "RETURN_requestDate = ?, RETURN_verifyDate = ?, LENDING_Requester = NULL, "
                "LENDING_requestDept = NULL, LENDING_requestDate = NULL, LENDING_verifyDate = NULL WHERE ID = ?",
                (STATUS_IN_CABINET, payload["Code"], payload.get("Dept"), payload["time"], payload["time"], eq["ID"]))
        return {"result": "OK", "historyId": history_id}

    def open_cabinet(self, payload):
        """Phiên mở tủ không lấy/trả thiết bị nào: 1 dòng không có thiết bị."""
        self._require(payload, "Code", "time", "Location")
        with self._lock, self.conn:
            history_id = self._insert_history({
                "borrower": payload["Code"],
                "Borrow_Name": payload.get("Borrow_Name"),
                "Code_Solenoid": payload.get("Code_Solenoid"),
                "borrowDate": payload["time"],
                "Dept": payload.get("Dept"),
                "Location": payload["Location"],
                "NGName": self._ng(payload),
            })
        return {"result": "OK", "historyId": history_id}


# =================================================================== HTTP
def _ok(data):
    return 200, {"result": "OK", "data": data}


class Handler(BaseHTTPRequestHandler):
    store = None   # gán khi tạo server

    def log_message(self, fmt, *args):
        if os.environ.get("MOCK_SERVER_QUIET") != "1":
            super().log_message(fmt, *args)

    def _send(self, status, body):
        raw = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _payload(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            raise ApiError(400, "Body không phải JSON")
        if not isinstance(body, dict):
            raise ApiError(400, "Body phải là object JSON")
        return body

    def _route(self, method):
        url = urlparse(self.path)
        if not url.path.startswith(BASE_PATH + "/"):
            return 404, {"message": "Not found"}
        route = url.path[len(BASE_PATH):]
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        s = self.store

        if method == "GET":
            if route == "/apiGet/CabinetCount":
                return _ok(s.cabinets())
            if route == "/apiGet/getEquipment_table":
                rows = s.equipment(q.get("Cabinet", ""))
                return _ok(rows) if rows else (404, {"message": "Tủ không có thiết bị"})
            if route == "/apiGet/getEquipment_lending":
                rows = s.lending(q.get("Cabinet", ""))
                return _ok(rows) if rows else (404, {"message": "Không có thiết bị đang mượn"})
            if route == "/apiGet/getUser":
                emp = s.employee_by_card(q.get("Code_Solenoid", ""))
                return _ok([emp]) if emp else (404, {"message": "Không tìm thấy nhân viên"})
            if route == "/apiGet/getHistory":       # chỉ có ở server giả lập, để xem dữ liệu
                return _ok(s.history(q.get("Location")))
        elif method == "POST":
            if route == "/apiPost/borrowEquipment":
                return 200, s.borrow(self._payload())
            if route == "/apiPost/openCabinet":
                return 200, s.open_cabinet(self._payload())
        elif method == "PUT":
            if route == "/apiPut/updateStatusReturned":
                return 200, s.return_(self._payload())
        return 404, {"message": f"Cannot {method} {url.path}"}

    def _handle(self, method):
        try:
            status, body = self._route(method)
        except ApiError as e:
            status, body = e.status, {"message": e.message}
        except Exception as e:  # lỗi ngoài dự kiến -> 500 như server thật
            status, body = 500, {"message": f"Lỗi server giả lập: {e}"}
        self._send(status, body)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")


def make_server(store, host="127.0.0.1", port=DEFAULT_PORT):
    handler = type("BoundHandler", (Handler,), {"store": store})
    return ThreadingHTTPServer((host, port), handler)


def main():
    ap = argparse.ArgumentParser(description="Server giả lập API Smart Cabinet")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--db", default=DEFAULT_DB, help="file SQLite, hoặc :memory:")
    ap.add_argument("--reset", action="store_true", help="xóa DB và nạp lại dữ liệu mẫu")
    args = ap.parse_args()

    if args.reset and args.db != ":memory:" and os.path.exists(args.db):
        os.remove(args.db)
    store = Store(args.db)
    server = make_server(store, args.host, args.port)
    print(f"Server giả lập: http://{args.host}:{args.port}{BASE_PATH}  (DB: {args.db})")
    print(f"Trỏ app sang: SMARTCABINET_API_BASE=http://{args.host}:{args.port}{BASE_PATH}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
