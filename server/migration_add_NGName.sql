-- Chạy 1 lần trên SQL Server TRƯỚC khi chạy server.js mới.
-- Thêm cột NGName (chuỗi lỗi của dòng lịch sử, NULL = OK) vào bảng lịch sử.
IF COL_LENGTH('[MasterKey].[dbo].[Equipment_Tool_PC_LendingHistory]', 'NGName') IS NULL
    ALTER TABLE [MasterKey].[dbo].[Equipment_Tool_PC_LendingHistory] ADD NGName NVARCHAR(255) NULL;
