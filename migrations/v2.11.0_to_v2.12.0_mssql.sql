-- Migration: v2.11.0 -> v2.12.0
-- Platform: mssql
-- Rollback: v2.11.0_to_v2.12.0_mssql_rollback.sql
--
-- A sampling point's process unit, and a process unit's parent, are at the same
-- site as the row that names them:
--   - UQ_ProcessUnit_Site, the key both references point at;
--   - FK_SamplingPoint_ProcessUnitSite;
--   - FK_ProcessUnit_ParentSite.
-- A row naming a unit of another site stops the migration, which lists the rows
-- to correct: which of the two sites is right is not recorded.

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.12.0')
BEGIN
    PRINT 'Already at v2.12.0; nothing to do.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

-- An error rolls everything back, but some clients go on to the next batch: the
-- check after each one stops the rest from running outside the transaction.

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @rows NVARCHAR(MAX);
SELECT @rows = STRING_AGG(CAST([row] AS NVARCHAR(MAX)), N', ') FROM (
    SELECT CONCAT(N'SamplingPoint ', t.[SamplingPoint_ID]) AS [row]
    FROM [dbo].[SamplingPoint] AS t
    JOIN [dbo].[ProcessUnit] AS u ON u.[ProcessUnit_ID] = t.[ProcessUnit_ID]
    WHERE u.[Site_ID] <> t.[Site_ID]
    UNION ALL
    SELECT CONCAT(N'ProcessUnit ', t.[ProcessUnit_ID])
    FROM [dbo].[ProcessUnit] AS t
    JOIN [dbo].[ProcessUnit] AS u ON u.[ProcessUnit_ID] = t.[Parent_ID]
    WHERE u.[Site_ID] <> t.[Site_ID]
) AS wrong;
IF @rows IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'These rows name a process unit of another site; correct them, then run the migration again: ' + @rows, 2048);
    THROW 51000, @message, 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ProcessUnit] ADD CONSTRAINT [UQ_ProcessUnit_Site] UNIQUE ([ProcessUnit_ID], [Site_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
ALTER TABLE [dbo].[ProcessUnit] ADD CONSTRAINT [FK_ProcessUnit_ParentSite] FOREIGN KEY ([Parent_ID], [Site_ID]) REFERENCES [dbo].[ProcessUnit] ([ProcessUnit_ID], [Site_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [FK_SamplingPoint_ProcessUnitSite] FOREIGN KEY ([ProcessUnit_ID], [Site_ID]) REFERENCES [dbo].[ProcessUnit] ([ProcessUnit_ID], [Site_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description])
VALUES (N'2.12.0', N'A sampling point''s process unit, and a process unit''s parent, are at the same site as the row that names them.');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
