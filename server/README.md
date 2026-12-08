# API server Smart Cabinet

Node.js/Express chạy sau IIS (iisnode), nối SQL Server. App trên tủ gọi server này qua HTTP. Hợp đồng API: [`docs/api-contract.md`](../docs/api-contract.md).

## Triển khai

1. Chạy `migration_add_NGName.sql` trên SQL Server (một lần, chạy lại cũng không sao).
2. Chép thư mục này lên máy chủ IIS, chép `.env.example` thành `.env` và điền thông tin database.
3. `npm ci`, rồi IIS tự khởi động lại khi file thay đổi (`web.config`).
4. Kiểm tra: `GET /api.smartcabinet/health`, rồi mượn / trả thử trên tủ và xem `GET /api.smartcabinet/apiGet/getLendingHistory`.
