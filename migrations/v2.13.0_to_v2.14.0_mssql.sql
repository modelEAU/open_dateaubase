-- Migration: v2.13.0 -> v2.14.0
-- Platform: mssql
-- Rollback: v2.13.0_to_v2.14.0_mssql_rollback.sql
--
-- Observation_ID and every column that references it become 64-bit.
--
-- Observation, Value, ValueMatrix and ValueVector are copied and their indexes
-- rebuilt in one transaction. Stop the API and the importers first, and allow
-- free space of twice the size of those tables in both the data and the log
-- files (measured under full recovery: 1.2 and 1.3 times). Permissions granted on
-- one of the four tables, rather than on the schema, must be granted again.

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.14.0')
BEGIN
    PRINT 'Already at v2.14.0; nothing to do.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

-- An error rolls everything back, but some clients go on to the next batch: the
-- check after each one stops the rest from running outside the transaction.

-- With the policy off, every organization's rows are copied.
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- EXEC: NOEXEC still compiles a predicate change, which fails once it has been made.
EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    DROP FILTER PREDICATE ON dbo.[Observation],
    DROP BLOCK PREDICATE ON dbo.[Observation] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[Observation] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Observation] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Observation] BEFORE DELETE,
    DROP FILTER PREDICATE ON dbo.[Value],
    DROP BLOCK PREDICATE ON dbo.[Value] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[Value] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Value] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Value] BEFORE DELETE,
    DROP FILTER PREDICATE ON dbo.[ValueImage],
    DROP BLOCK PREDICATE ON dbo.[ValueImage] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[ValueImage] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ValueImage] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ValueImage] BEFORE DELETE,
    DROP FILTER PREDICATE ON dbo.[ValueMatrix],
    DROP BLOCK PREDICATE ON dbo.[ValueMatrix] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[ValueMatrix] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ValueMatrix] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ValueMatrix] BEFORE DELETE,
    DROP FILTER PREDICATE ON dbo.[ValueVector],
    DROP BLOCK PREDICATE ON dbo.[ValueVector] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[ValueVector] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ValueVector] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ValueVector] BEFORE DELETE');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DROP FUNCTION IF EXISTS rls.fn_Observation;
DROP FUNCTION IF EXISTS rls.fn_Observation_write;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [FK_Annotation_Observation_ID];
ALTER TABLE [dbo].[CalibrationReading] DROP CONSTRAINT [FK_CalibrationReading_ReferenceObservation_ID];
ALTER TABLE [dbo].[Value] DROP CONSTRAINT [FK_Value_Observation_ID];
ALTER TABLE [dbo].[Value] DROP CONSTRAINT [FK_Value_ObservationKind];
ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_Observation_ID];
ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_ObservationKind];
ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_ObservationSource];
ALTER TABLE [dbo].[ValueMatrix] DROP CONSTRAINT [FK_ValueMatrix_Observation_ID];
ALTER TABLE [dbo].[ValueMatrix] DROP CONSTRAINT [FK_ValueMatrix_ObservationKind];
ALTER TABLE [dbo].[ValueVector] DROP CONSTRAINT [FK_ValueVector_Observation_ID];
ALTER TABLE [dbo].[ValueVector] DROP CONSTRAINT [FK_ValueVector_ObservationKind];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- The large tables are copied: changing the column in place needs ten times the log.

EXEC sp_rename N'dbo.PK_Observation', N'PK_Observation_replaced', N'OBJECT';
EXEC sp_rename N'dbo.Observation', N'Observation_replaced', N'OBJECT';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
CREATE TABLE [dbo].[Observation] (
    [Observation_ID] BIGINT IDENTITY(1,1) NOT NULL,
    [Channel_ID] INT,
    [LabAnalysis_ID] INT,
    [Timestamp] DATETIME2(7) NOT NULL,
    [ValueKind_ID] INT NOT NULL,
    [LabAnalysisKey] AS (CAST(ISNULL([LabAnalysis_ID], 0) AS INT)) PERSISTED NOT NULL,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_Observation] PRIMARY KEY ([Observation_ID])
);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
SET IDENTITY_INSERT [dbo].[Observation] ON;
INSERT INTO [dbo].[Observation] WITH (TABLOCK) ([Observation_ID], [Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID], [OrgId])
SELECT [Observation_ID], [Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID], [OrgId] FROM [dbo].[Observation_replaced] ORDER BY [Observation_ID];
SET IDENTITY_INSERT [dbo].[Observation] OFF;
-- On a table with no rows, RESEED sets the next id itself, not the one before it.
DECLARE @last BIGINT = IDENT_CURRENT(N'dbo.Observation_replaced')
    + IIF(EXISTS (SELECT 1 FROM [dbo].[Observation]), 0, (SELECT COUNT([last_value]) FROM sys.identity_columns WHERE [object_id] = OBJECT_ID(N'dbo.Observation_replaced')));
DBCC CHECKIDENT (N'dbo.Observation', RESEED, @last) WITH NO_INFOMSGS;
DROP TABLE [dbo].[Observation_replaced];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

EXEC sp_rename N'dbo.PK_Value', N'PK_Value_replaced', N'OBJECT';
EXEC sp_rename N'dbo.Value', N'Value_replaced', N'OBJECT';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
CREATE TABLE [dbo].[Value] (
    [Observation_ID] BIGINT NOT NULL,
    [Value] FLOAT,
    [QualityCode] INT,
    [ValueKind_ID] AS (CAST(1 AS INT)) PERSISTED NOT NULL,
    CONSTRAINT [PK_Value] PRIMARY KEY ([Observation_ID])
);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
INSERT INTO [dbo].[Value] WITH (TABLOCK) ([Observation_ID], [Value], [QualityCode])
SELECT [Observation_ID], [Value], [QualityCode] FROM [dbo].[Value_replaced] ORDER BY [Observation_ID];
DROP TABLE [dbo].[Value_replaced];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

EXEC sp_rename N'dbo.PK_ValueMatrix', N'PK_ValueMatrix_replaced', N'OBJECT';
EXEC sp_rename N'dbo.ValueMatrix', N'ValueMatrix_replaced', N'OBJECT';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
CREATE TABLE [dbo].[ValueMatrix] (
    [Observation_ID] BIGINT NOT NULL,
    [RowValueBin_ID] INT NOT NULL,
    [ColValueBin_ID] INT NOT NULL,
    [Value] FLOAT,
    [QualityCode] INT,
    [ValueKind_ID] AS (CAST(3 AS INT)) PERSISTED NOT NULL,
    CONSTRAINT [PK_ValueMatrix] PRIMARY KEY ([Observation_ID], [RowValueBin_ID], [ColValueBin_ID])
);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
INSERT INTO [dbo].[ValueMatrix] WITH (TABLOCK) ([Observation_ID], [RowValueBin_ID], [ColValueBin_ID], [Value], [QualityCode])
SELECT [Observation_ID], [RowValueBin_ID], [ColValueBin_ID], [Value], [QualityCode] FROM [dbo].[ValueMatrix_replaced] ORDER BY [Observation_ID], [RowValueBin_ID], [ColValueBin_ID];
DROP TABLE [dbo].[ValueMatrix_replaced];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

EXEC sp_rename N'dbo.PK_ValueVector', N'PK_ValueVector_replaced', N'OBJECT';
EXEC sp_rename N'dbo.ValueVector', N'ValueVector_replaced', N'OBJECT';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
CREATE TABLE [dbo].[ValueVector] (
    [Observation_ID] BIGINT NOT NULL,
    [ValueBin_ID] INT NOT NULL,
    [Value] FLOAT,
    [QualityCode] INT,
    [ValueKind_ID] AS (CAST(2 AS INT)) PERSISTED NOT NULL,
    CONSTRAINT [PK_ValueVector] PRIMARY KEY ([Observation_ID], [ValueBin_ID])
);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
INSERT INTO [dbo].[ValueVector] WITH (TABLOCK) ([Observation_ID], [ValueBin_ID], [Value], [QualityCode])
SELECT [Observation_ID], [ValueBin_ID], [Value], [QualityCode] FROM [dbo].[ValueVector_replaced] ORDER BY [Observation_ID], [ValueBin_ID];
DROP TABLE [dbo].[ValueVector_replaced];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [PK_ValueImage];
ALTER TABLE [dbo].[CalibrationReading] DROP CONSTRAINT [UQ_CalibrationReading_Reference];
ALTER TABLE [dbo].[ValueImage] ALTER COLUMN [Observation_ID] BIGINT NOT NULL;
ALTER TABLE [dbo].[Annotation] ALTER COLUMN [Observation_ID] BIGINT NULL;
ALTER TABLE [dbo].[CalibrationReading] ALTER COLUMN [ReferenceObservation_ID] BIGINT NULL;
ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [PK_ValueImage] PRIMARY KEY ([Observation_ID]);
ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [UQ_CalibrationReading_Reference] UNIQUE ([Event_ID], [Channel_ID], [ReferenceObservation_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [UQ_Observation_Obs_Kind] UNIQUE ([Observation_ID], [ValueKind_ID]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [UQ_Observation_LabAnalysisKey] UNIQUE ([Observation_ID], [LabAnalysisKey]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [UQ_Observation_Org] UNIQUE ([OrgId], [Observation_ID]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [CK_Observation_Source] CHECK ((Channel_ID IS NOT NULL AND LabAnalysis_ID IS NULL) OR (Channel_ID IS NULL AND LabAnalysis_ID IS NOT NULL));
CREATE UNIQUE INDEX [UQ_Obs_Channel] ON [dbo].[Observation] ([Channel_ID], [Timestamp], [ValueKind_ID]) WHERE Channel_ID IS NOT NULL;
CREATE UNIQUE INDEX [UQ_Obs_Lab] ON [dbo].[Observation] ([LabAnalysis_ID]) WHERE LabAnalysis_ID IS NOT NULL;
CREATE INDEX [IX_Observation_OrgId] ON [dbo].[Observation] ([OrgId]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [FK_Observation_ValueKind_ID] FOREIGN KEY ([ValueKind_ID]) REFERENCES [dbo].[ValueKind] ([ValueKind_ID]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [FK_Observation_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [FK_Observation_Channel_ID] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [FK_Observation_LabAnalysis_ID] FOREIGN KEY ([OrgId], [LabAnalysis_ID]) REFERENCES [dbo].[LabAnalysis] ([OrgId], [LabAnalysis_ID]);
ALTER TABLE [dbo].[Value] ADD CONSTRAINT [FK_Value_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);
ALTER TABLE [dbo].[ValueMatrix] ADD CONSTRAINT [FK_ValueMatrix_RowValueBin] FOREIGN KEY ([RowValueBin_ID]) REFERENCES [dbo].[ValueBin] ([ValueBin_ID]);
ALTER TABLE [dbo].[ValueMatrix] ADD CONSTRAINT [FK_ValueMatrix_ColValueBin] FOREIGN KEY ([ColValueBin_ID]) REFERENCES [dbo].[ValueBin] ([ValueBin_ID]);
ALTER TABLE [dbo].[ValueMatrix] ADD CONSTRAINT [FK_ValueMatrix_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);
ALTER TABLE [dbo].[ValueVector] ADD CONSTRAINT [FK_ValueVector_ValueBin_ID] FOREIGN KEY ([ValueBin_ID]) REFERENCES [dbo].[ValueBin] ([ValueBin_ID]);
ALTER TABLE [dbo].[ValueVector] ADD CONSTRAINT [FK_ValueVector_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_Observation_ID] FOREIGN KEY ([OrgId], [Observation_ID]) REFERENCES [dbo].[Observation] ([OrgId], [Observation_ID]);
ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_ReferenceObservation_ID] FOREIGN KEY ([OrgId], [ReferenceObservation_ID]) REFERENCES [dbo].[Observation] ([OrgId], [Observation_ID]);
ALTER TABLE [dbo].[Value] ADD CONSTRAINT [FK_Value_Observation_ID] FOREIGN KEY ([Observation_ID]) REFERENCES [dbo].[Observation] ([Observation_ID]);
ALTER TABLE [dbo].[Value] ADD CONSTRAINT [FK_Value_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);
ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_Observation_ID] FOREIGN KEY ([Observation_ID]) REFERENCES [dbo].[Observation] ([Observation_ID]);
ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);
ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_ObservationSource] FOREIGN KEY ([Observation_ID], [LabAnalysisKey]) REFERENCES [dbo].[Observation] ([Observation_ID], [LabAnalysisKey]);
ALTER TABLE [dbo].[ValueMatrix] ADD CONSTRAINT [FK_ValueMatrix_Observation_ID] FOREIGN KEY ([Observation_ID]) REFERENCES [dbo].[Observation] ([Observation_ID]);
ALTER TABLE [dbo].[ValueMatrix] ADD CONSTRAINT [FK_ValueMatrix_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);
ALTER TABLE [dbo].[ValueVector] ADD CONSTRAINT [FK_ValueVector_Observation_ID] FOREIGN KEY ([Observation_ID]) REFERENCES [dbo].[Observation] ([Observation_ID]);
ALTER TABLE [dbo].[ValueVector] ADD CONSTRAINT [FK_ValueVector_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER TRIGGER [dbo].[TR_ValueVector_BinnedValuesOffAxis] ON [dbo].[ValueVector]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[Observation_ID] = v.[Observation_ID]))
        OR EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[Observation_ID] = v.[Observation_ID]))
        THROW 51001, N'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER TRIGGER [dbo].[TR_ValueMatrix_BinnedValuesOffAxis] ON [dbo].[ValueMatrix]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[Observation_ID] = v.[Observation_ID]))
        OR EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[Observation_ID] = v.[Observation_ID]))
        THROW 51001, N'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER TRIGGER [dbo].[TR_Observation_BinnedValuesOffAxis] ON [dbo].[Observation]
AFTER UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[Observation_ID] = v.[Observation_ID]))
        OR EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[Observation_ID] = v.[Observation_ID]))
        THROW 51001, N'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- Views keep the column types they were created with; the last one reads the second.
EXEC sp_refreshview N'[dbo].[vw_BinnedValuesOffAxis]';
EXEC sp_refreshview N'[dbo].[vw_ChannelEquipmentAtTime]';
EXEC sp_refreshview N'[dbo].[vw_ChannelLocationAtTime]';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_Observation(@Observation_ID BIGINT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    FROM dbo.[Observation] AS p
    CROSS APPLY rls.fn_read_Observation(p.[OrgId], p.[Channel_ID], p.[Timestamp])
    WHERE p.[Observation_ID] = @Observation_ID;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_Observation_write(@Observation_ID BIGINT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    FROM dbo.[Observation] AS p
    CROSS APPLY rls.fn_org(p.[OrgId])
    WHERE p.[Observation_ID] = @Observation_ID;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    ADD FILTER PREDICATE rls.fn_read_Observation([OrgId], [Channel_ID], [Timestamp]) ON dbo.[Observation],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[Value],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[ValueImage],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[ValueMatrix],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[ValueVector],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] BEFORE DELETE');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description])
VALUES (N'2.14.0', N'Observation_ID and every column that references it are 64-bit, so the number of stored observations is no longer limited to 2,147,483,647.');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
