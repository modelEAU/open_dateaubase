-- Migration: v2.10.0 -> v2.11.0
-- Platform: mssql
-- Rollback: v2.10.0_to_v2.11.0_mssql_rollback.sql
--
-- Add metEAUdata-aligned FunctionInfo metadata columns to
-- dbo.ProcessingStep:
--   - MethodAuthor (NVARCHAR(200) NULL)
--   - MethodReference (NVARCHAR(500) NULL)
--   - RequiresCalibration (BIT NULL)
--   - OutputSuffix (NVARCHAR(50) NULL)
--
-- Add dbo.UserAccount.TokenVersion (INT NOT NULL DEFAULT 0, >= 0), the
-- counter every bearer token carries; bumping it invalidates older tokens.
--
-- Record image digests and lab image identity on dbo.ValueImage:
--   - ImageSha256 (VARBINARY(32) NULL). Existing rows stay NULL until
--     scripts/maintenance/backfill_image_sha256.py hashes the stored files.
--   - LabAnalysis_ID, AnalysisSeries_ID, Sample_ID, copied from the lab
--     analysis and backfilled here, held consistent by
--     FK_ValueImage_ObservationSource (through the derived
--     Observation.LabAnalysisKey) and FK_ValueImage_LabAnalysis.
--   - UQ_ValueImage_LabImage: one copy of an image per sample and series.
--
-- dbo.ProcessingStep.MethodParametersHash hashes the UTF-8 bytes of
-- MethodParameters, as PostgreSQL does, instead of its UTF-16 bytes. The
-- column is recomputed, so UQ_ProcessingStep_Reconstruction is rebuilt.
--
-- Natural keys: a ProcessingStep is one run, identified by its method,
-- parameters and ExecutedDateTime, which becomes NOT NULL. The migration stops
-- when a step has no ExecutedDateTime. Lab sessions, laboratories, campaigns,
-- lab panels, binning axes, acquisition systems and sampling points are unique
-- by name; a name used more than once is numbered "Name (2)", "Name (3)" in
-- creation order. Annotations and history rows are unique by subject and start;
-- duplicates of those stop the migration on the index that refuses them.
--
-- Laboratories, binning axes (with their bins) and watersheds (with their land
-- use and hydrological characteristics) belong to an organization, and are
-- unique by name within it. Each goes to the one organization whose rows use
-- it (analysis series and lab analyses; axis assignments; sites, also those of
-- sub-watersheds), or to the founding organization when none does. A row used
-- by several organizations stops the migration: giving it to one would hide it
-- from the others. A watershed now needs a name; one without stops the migration.
--
-- Procedures belong to an organization or, with no OrgId, are shared by every
-- organization and changed by none; existing procedures stay shared. A
-- procedure needs a name and is unique by name among the shared ones and within
-- each organization; one without a name stops the migration. Links between
-- equipment models and procedures follow their procedure.
--
-- An equipment's manual location moves from its model to the equipment: each
-- equipment gets its model's value.
--
-- A row read through a share (a shared dataset's rows, a shared procedure) can
-- no longer be updated into the session's organization.

SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.11.0')
BEGIN
    PRINT 'Already at v2.11.0; nothing to do.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodAuthor') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodAuthor] NVARCHAR(200) NULL;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodReference') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodReference] NVARCHAR(500) NULL;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'RequiresCalibration') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [RequiresCalibration] BIT NULL;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'OutputSuffix') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [OutputSuffix] NVARCHAR(50) NULL;
GO

IF COL_LENGTH(N'dbo.UserAccount', N'TokenVersion') IS NULL
    ALTER TABLE [dbo].[UserAccount] ADD [TokenVersion] INT NOT NULL DEFAULT 0
        CONSTRAINT [CK_UserAccount_TokenVersion] CHECK ([TokenVersion] >= 0);
GO

IF COL_LENGTH(N'dbo.Observation', N'LabAnalysisKey') IS NULL
    ALTER TABLE [dbo].[Observation]
        ADD [LabAnalysisKey] AS (CAST(ISNULL([LabAnalysis_ID], 0) AS INT)) PERSISTED NOT NULL;
GO

IF OBJECT_ID(N'dbo.UQ_Observation_LabAnalysisKey', N'UQ') IS NULL
    ALTER TABLE [dbo].[Observation]
        ADD CONSTRAINT [UQ_Observation_LabAnalysisKey] UNIQUE ([Observation_ID], [LabAnalysisKey]);
GO

IF OBJECT_ID(N'dbo.UQ_LabAnalysis_SeriesSample', N'UQ') IS NULL
    ALTER TABLE [dbo].[LabAnalysis]
        ADD CONSTRAINT [UQ_LabAnalysis_SeriesSample] UNIQUE ([LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID]);
GO

IF COL_LENGTH(N'dbo.ValueImage', N'ImageSha256') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD
        [ImageSha256] VARBINARY(32) NULL,
        [LabAnalysis_ID] INT NULL,
        [AnalysisSeries_ID] INT NULL,
        [Sample_ID] INT NULL;
GO

-- Row-level security filters every session, sysadmin included: switch the
-- policy off while copying the lab identity across organizations.
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO

UPDATE vi
SET vi.[LabAnalysis_ID] = la.[LabAnalysis_ID],
    vi.[AnalysisSeries_ID] = la.[AnalysisSeries_ID],
    vi.[Sample_ID] = la.[Sample_ID]
FROM [dbo].[ValueImage] vi
JOIN [dbo].[Observation] o ON o.[Observation_ID] = vi.[Observation_ID]
JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = o.[LabAnalysis_ID]
WHERE vi.[LabAnalysis_ID] IS NULL;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

IF COL_LENGTH(N'dbo.ValueImage', N'LabAnalysisKey') IS NULL
    ALTER TABLE [dbo].[ValueImage]
        ADD [LabAnalysisKey] AS (CAST(ISNULL([LabAnalysis_ID], 0) AS INT)) PERSISTED NOT NULL;
GO

IF OBJECT_ID(N'dbo.CK_ValueImage_LabIdentity', N'C') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [CK_ValueImage_LabIdentity] CHECK (
        ([LabAnalysis_ID] IS NULL AND [AnalysisSeries_ID] IS NULL AND [Sample_ID] IS NULL)
        OR ([LabAnalysis_ID] IS NOT NULL AND [AnalysisSeries_ID] IS NOT NULL AND [Sample_ID] IS NOT NULL));
GO

IF OBJECT_ID(N'dbo.CK_ValueImage_Sha256Length', N'C') IS NULL
    ALTER TABLE [dbo].[ValueImage]
        ADD CONSTRAINT [CK_ValueImage_Sha256Length] CHECK (DATALENGTH([ImageSha256]) = 32);
GO

IF OBJECT_ID(N'dbo.FK_ValueImage_ObservationSource', N'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_ObservationSource]
        FOREIGN KEY ([Observation_ID], [LabAnalysisKey])
        REFERENCES [dbo].[Observation] ([Observation_ID], [LabAnalysisKey]);
GO

IF OBJECT_ID(N'dbo.FK_ValueImage_LabAnalysis', N'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_LabAnalysis]
        FOREIGN KEY ([LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID])
        REFERENCES [dbo].[LabAnalysis] ([LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UQ_ValueImage_LabImage' AND object_id = OBJECT_ID(N'dbo.ValueImage'))
    CREATE UNIQUE INDEX [UQ_ValueImage_LabImage] ON [dbo].[ValueImage] ([AnalysisSeries_ID], [Sample_ID], [ImageSha256])
        WHERE [LabAnalysis_ID] IS NOT NULL AND [ImageSha256] IS NOT NULL;
GO

IF EXISTS (
    SELECT 1 FROM sys.computed_columns
    WHERE [object_id] = OBJECT_ID(N'dbo.ProcessingStep') AND [name] = N'MethodParametersHash'
      AND [definition] NOT LIKE N'%UTF8%'
)
BEGIN
    IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
        DROP INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep];
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [MethodParametersHash];
END
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodParametersHash') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodParametersHash] AS (CAST(HASHBYTES('SHA2_256', CAST([MethodParameters] COLLATE Latin1_General_100_BIN2_UTF8 AS VARCHAR(MAX))) AS VARBINARY(32))) PERSISTED;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    CREATE UNIQUE INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep] ([OrgId], [MethodName], [MethodParametersHash]) WHERE [OperationKind_ID] = 8;
GO

-- Natural keys. Row-level security filters every session, sysadmin included:
-- switch the policy off to check and number the rows of every organization.
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO

DECLARE @untimed NVARCHAR(MAX) = (
    SELECT STRING_AGG(CAST([ProcessingStep_ID] AS NVARCHAR(MAX)), N', ') WITHIN GROUP (ORDER BY [ProcessingStep_ID])
    FROM [dbo].[ProcessingStep] WHERE [ExecutedDateTime] IS NULL
);
IF @untimed IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'ProcessingStep rows without an ExecutedDateTime: ' + @untimed
        + N'. A step is one run: record when each one ran, then migrate again.', 2048);
    THROW 51000, @message, 1;
END
GO

ALTER TABLE [dbo].[ProcessingStep] ALTER COLUMN [ExecutedDateTime] DATETIME2(7) NOT NULL;
GO

IF COL_LENGTH(N'dbo.Laboratory', N'OrgId') IS NULL
    ALTER TABLE [dbo].[Laboratory] ADD [OrgId] INT NULL, [OwnerAccount_ID] INT NULL;
GO

IF COL_LENGTH(N'dbo.ValueBinningAxis', N'OrgId') IS NULL
    ALTER TABLE [dbo].[ValueBinningAxis] ADD [OrgId] INT NULL, [OwnerAccount_ID] INT NULL;
GO

IF COL_LENGTH(N'dbo.Watershed', N'OrgId') IS NULL
    ALTER TABLE [dbo].[Watershed] ADD [OrgId] INT NULL, [OwnerAccount_ID] INT NULL;
GO

IF COL_LENGTH(N'dbo.Procedures', N'OrgId') IS NULL
    ALTER TABLE [dbo].[Procedures] ADD
        [OrgId] INT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
        [OwnerAccount_ID] INT NULL DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int);
GO

-- The organizations whose rows use each laboratory, axis and watershed.
WITH tree AS (
    SELECT [Watershed_ID] AS [root], [Watershed_ID] AS [node] FROM [dbo].[Watershed]
    UNION ALL
    SELECT t.[root], w.[Watershed_ID] FROM tree t JOIN [dbo].[Watershed] w ON w.[ParentWatershed_ID] = t.[node]
)
SELECT DISTINCT [tbl], [id], [OrgId] INTO #users FROM (
    SELECT N'Laboratory' AS [tbl], [Laboratory_ID] AS [id], [OrgId] FROM [dbo].[AnalysisSeries] WHERE [Laboratory_ID] IS NOT NULL
    UNION ALL SELECT N'Laboratory', [Laboratory_ID], [OrgId] FROM [dbo].[LabAnalysis] WHERE [Laboratory_ID] IS NOT NULL
    UNION ALL SELECT N'ValueBinningAxis', [ValueBinningAxis_ID], [OrgId] FROM [dbo].[AnalysisSeriesAxis]
    UNION ALL SELECT N'ValueBinningAxis', [ValueBinningAxis_ID], [OrgId] FROM [dbo].[ChannelAxis]
    UNION ALL SELECT N'Watershed', t.[root], s.[OrgId] FROM tree t JOIN [dbo].[Site] s ON s.[Watershed_ID] = t.[node]
) AS used;
GO

DECLARE @shared NVARCHAR(MAX) = (
    SELECT STRING_AGG(CONCAT([tbl], N' ', [id]), N', ') WITHIN GROUP (ORDER BY [tbl], [id])
    FROM (SELECT [tbl], [id] FROM #users GROUP BY [tbl], [id] HAVING COUNT(*) > 1) AS many
);
IF @shared IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'Rows used by more than one organization: ' + @shared
        + N'. Give each organization its own row, then migrate again.', 2048);
    THROW 51000, @message, 1;
END
GO

DECLARE @unnamed NVARCHAR(MAX) = (
    SELECT STRING_AGG(CONCAT([tbl], N' ', [id]), N', ') WITHIN GROUP (ORDER BY [tbl], [id])
    FROM (
        SELECT N'Watershed' AS [tbl], [Watershed_ID] AS [id] FROM [dbo].[Watershed] WHERE [Name] IS NULL
        UNION ALL SELECT N'Procedures', [Procedure_ID] FROM [dbo].[Procedures] WHERE [ProcedureName] IS NULL
    ) AS nameless
);
IF @unnamed IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'Rows without a name: ' + @unnamed + N'. Name each one, then migrate again.', 2048);
    THROW 51000, @message, 1;
END
GO

DECLARE @founder INT = (SELECT MIN([Organization_ID]) FROM [dbo].[Organization]);

UPDATE l SET l.[OrgId] = COALESCE(u.[OrgId], @founder)
FROM [dbo].[Laboratory] l LEFT JOIN #users u ON u.[tbl] = N'Laboratory' AND u.[id] = l.[Laboratory_ID]
WHERE l.[OrgId] IS NULL;

UPDATE a SET a.[OrgId] = COALESCE(u.[OrgId], @founder)
FROM [dbo].[ValueBinningAxis] a LEFT JOIN #users u ON u.[tbl] = N'ValueBinningAxis' AND u.[id] = a.[ValueBinningAxis_ID]
WHERE a.[OrgId] IS NULL;

UPDATE w SET w.[OrgId] = COALESCE(u.[OrgId], @founder)
FROM [dbo].[Watershed] w LEFT JOIN #users u ON u.[tbl] = N'Watershed' AND u.[id] = w.[Watershed_ID]
WHERE w.[OrgId] IS NULL;

DROP TABLE #users;
GO

ALTER TABLE [dbo].[Laboratory] ALTER COLUMN [OrgId] INT NOT NULL;
ALTER TABLE [dbo].[ValueBinningAxis] ALTER COLUMN [OrgId] INT NOT NULL;
ALTER TABLE [dbo].[Watershed] ALTER COLUMN [OrgId] INT NOT NULL;
ALTER TABLE [dbo].[Watershed] ALTER COLUMN [Name] NVARCHAR(100) NOT NULL;
ALTER TABLE [dbo].[Procedures] ALTER COLUMN [ProcedureName] NVARCHAR(100) NOT NULL;
GO

ALTER TABLE [dbo].[Laboratory] ADD DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int) FOR [OrgId],
    DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
ALTER TABLE [dbo].[ValueBinningAxis] ADD DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int) FOR [OrgId],
    DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
ALTER TABLE [dbo].[Watershed] ADD DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int) FOR [OrgId],
    DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
GO

ALTER TABLE [dbo].[Laboratory] ADD
    CONSTRAINT [FK_Laboratory_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]),
    CONSTRAINT [FK_Laboratory_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
ALTER TABLE [dbo].[ValueBinningAxis] ADD
    CONSTRAINT [FK_ValueBinningAxis_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]),
    CONSTRAINT [FK_ValueBinningAxis_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
ALTER TABLE [dbo].[Watershed] ADD
    CONSTRAINT [FK_Watershed_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]),
    CONSTRAINT [FK_Watershed_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
ALTER TABLE [dbo].[Procedures] ADD
    CONSTRAINT [FK_Procedures_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]),
    CONSTRAINT [FK_Procedures_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
GO

IF COL_LENGTH(N'dbo.Equipment', N'ManualLocation') IS NULL
    ALTER TABLE [dbo].[Equipment] ADD [ManualLocation] NVARCHAR(1000) NULL;
GO

IF COL_LENGTH(N'dbo.EquipmentModel', N'ManualLocation') IS NOT NULL
BEGIN
    EXEC(N'UPDATE e SET e.[ManualLocation] = m.[ManualLocation]
        FROM [dbo].[Equipment] e JOIN [dbo].[EquipmentModel] m ON m.[EquipmentModel_ID] = e.[EquipmentModel_ID]
        WHERE m.[ManualLocation] IS NOT NULL');
    ALTER TABLE [dbo].[EquipmentModel] DROP COLUMN [ManualLocation];
END
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name] ORDER BY [Watershed_ID]) AS n FROM [dbo].[Watershed]
)
UPDATE numbered SET [Name] = LEFT([Name], 100 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [ProcedureName], ROW_NUMBER() OVER (PARTITION BY [OrgId], [ProcedureName] ORDER BY [Procedure_ID]) AS n FROM [dbo].[Procedures]
)
UPDATE numbered SET [ProcedureName] = LEFT([ProcedureName], 100 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name] ORDER BY [Laboratory_ID]) AS n FROM [dbo].[Laboratory]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name] ORDER BY [ValueBinningAxis_ID]) AS n FROM [dbo].[ValueBinningAxis]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name] ORDER BY [Campaign_ID]) AS n FROM [dbo].[Campaign]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name] ORDER BY [LabPanel_ID]) AS n FROM [dbo].[LabPanel]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name] ORDER BY [DataAcquisitionSystem_ID]) AS n FROM [dbo].[DataAcquisitionSystem]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [SamplingPoint], ROW_NUMBER() OVER (PARTITION BY [Site_ID], [SamplingPoint] ORDER BY [SamplingPoint_ID]) AS n FROM [dbo].[SamplingPoint]
)
UPDATE numbered SET [SamplingPoint] = LEFT([SamplingPoint], 100 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

WITH numbered AS (
    SELECT [Name], ROW_NUMBER() OVER (PARTITION BY [OrgId], [Name], [ExperimentDateTime] ORDER BY [LabExperiment_ID]) AS n FROM [dbo].[LabExperiment]
)
UPDATE numbered SET [Name] = LEFT([Name], 200 - LEN(CONCAT(N' (', n, N')'))) + CONCAT(N' (', n, N')') WHERE n > 1;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Run' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    CREATE UNIQUE INDEX [UQ_ProcessingStep_Run] ON [dbo].[ProcessingStep] ([OrgId], [MethodName], [MethodParametersHash], [ExecutedDateTime]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_LabExperiment_Session' AND [object_id] = OBJECT_ID(N'dbo.LabExperiment'))
    CREATE UNIQUE INDEX [UQ_LabExperiment_Session] ON [dbo].[LabExperiment] ([OrgId], [Name], [ExperimentDateTime]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Laboratory_Name' AND [object_id] = OBJECT_ID(N'dbo.Laboratory'))
    CREATE UNIQUE INDEX [UQ_Laboratory_Name] ON [dbo].[Laboratory] ([OrgId], [Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Campaign_Name' AND [object_id] = OBJECT_ID(N'dbo.Campaign'))
    CREATE UNIQUE INDEX [UQ_Campaign_Name] ON [dbo].[Campaign] ([OrgId], [Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_LabPanel_Name' AND [object_id] = OBJECT_ID(N'dbo.LabPanel'))
    CREATE UNIQUE INDEX [UQ_LabPanel_Name] ON [dbo].[LabPanel] ([OrgId], [Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ValueBinningAxis_Name' AND [object_id] = OBJECT_ID(N'dbo.ValueBinningAxis'))
    CREATE UNIQUE INDEX [UQ_ValueBinningAxis_Name] ON [dbo].[ValueBinningAxis] ([OrgId], [Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_DataAcquisitionSystem_Name' AND [object_id] = OBJECT_ID(N'dbo.DataAcquisitionSystem'))
    CREATE UNIQUE INDEX [UQ_DataAcquisitionSystem_Name] ON [dbo].[DataAcquisitionSystem] ([OrgId], [Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_SamplingPoint_Name' AND [object_id] = OBJECT_ID(N'dbo.SamplingPoint'))
    CREATE UNIQUE INDEX [UQ_SamplingPoint_Name] ON [dbo].[SamplingPoint] ([Site_ID], [SamplingPoint]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Annotation_Identity' AND [object_id] = OBJECT_ID(N'dbo.Annotation'))
    CREATE UNIQUE INDEX [UQ_Annotation_Identity] ON [dbo].[Annotation] ([Stream_ID], [AnnotationKind_ID], [StartTime]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentWiringHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.EquipmentWiringHistory'))
    CREATE UNIQUE INDEX [UQ_EquipmentWiringHistory_Start] ON [dbo].[EquipmentWiringHistory] ([Equipment_ID], [ValidFrom]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentLocationHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.EquipmentLocationHistory'))
    CREATE UNIQUE INDEX [UQ_EquipmentLocationHistory_Start] ON [dbo].[EquipmentLocationHistory] ([Equipment_ID], [ValidFrom]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_DASLocationHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.DASLocationHistory'))
    CREATE UNIQUE INDEX [UQ_DASLocationHistory_Start] ON [dbo].[DASLocationHistory] ([DataAcquisitionSystem_ID], [ValidFrom]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ChannelPortHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.ChannelPortHistory'))
    CREATE UNIQUE INDEX [UQ_ChannelPortHistory_Start] ON [dbo].[ChannelPortHistory] ([Channel_ID], [ValidFrom]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Watershed_Name' AND [object_id] = OBJECT_ID(N'dbo.Watershed'))
    CREATE UNIQUE INDEX [UQ_Watershed_Name] ON [dbo].[Watershed] ([OrgId], [Name]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Procedures_Name' AND [object_id] = OBJECT_ID(N'dbo.Procedures'))
    CREATE UNIQUE INDEX [UQ_Procedures_Name] ON [dbo].[Procedures] ([OrgId], [ProcedureName]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_Laboratory_OrgId' AND [object_id] = OBJECT_ID(N'dbo.Laboratory'))
    CREATE INDEX [IX_Laboratory_OrgId] ON [dbo].[Laboratory] ([OrgId]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_ValueBinningAxis_OrgId' AND [object_id] = OBJECT_ID(N'dbo.ValueBinningAxis'))
    CREATE INDEX [IX_ValueBinningAxis_OrgId] ON [dbo].[ValueBinningAxis] ([OrgId]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_Watershed_OrgId' AND [object_id] = OBJECT_ID(N'dbo.Watershed'))
    CREATE INDEX [IX_Watershed_OrgId] ON [dbo].[Watershed] ([OrgId]);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_Procedures_OrgId' AND [object_id] = OBJECT_ID(N'dbo.Procedures'))
    CREATE INDEX [IX_Procedures_OrgId] ON [dbo].[Procedures] ([OrgId]);
GO

CREATE FUNCTION rls.fn_read_Procedures(@OrgId int)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR @OrgId IS NULL;
GO

CREATE FUNCTION rls.fn_Procedures(@Procedure_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    FROM dbo.[Procedures] AS p
    CROSS APPLY rls.fn_read_Procedures(p.[OrgId])
    WHERE p.[Procedure_ID] = @Procedure_ID;
GO

CREATE FUNCTION rls.fn_Procedures_write(@Procedure_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    FROM dbo.[Procedures] AS p
    CROSS APPLY rls.fn_org(p.[OrgId])
    WHERE p.[Procedure_ID] = @Procedure_ID;
GO

CREATE FUNCTION rls.fn_ValueBinningAxis(@ValueBinningAxis_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    FROM dbo.[ValueBinningAxis] AS p
    CROSS APPLY rls.fn_org(p.[OrgId])
    WHERE p.[ValueBinningAxis_ID] = @ValueBinningAxis_ID;
GO

CREATE FUNCTION rls.fn_Watershed(@Watershed_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    FROM dbo.[Watershed] AS p
    CROSS APPLY rls.fn_org(p.[OrgId])
    WHERE p.[Watershed_ID] = @Watershed_ID;
GO

EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Laboratory],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Laboratory] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Laboratory] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_Procedures([OrgId]) ON dbo.[Procedures],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Procedures] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Procedures] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Procedures] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Procedures] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ValueBinningAxis],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ValueBinningAxis] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ValueBinningAxis] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Watershed],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Watershed] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Watershed] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_Procedures([Procedure_ID]) ON dbo.[EquipmentModelHasProcedures],
    ADD BLOCK PREDICATE rls.fn_Procedures_write([Procedure_ID]) ON dbo.[EquipmentModelHasProcedures] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Procedures_write([Procedure_ID]) ON dbo.[EquipmentModelHasProcedures] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Procedures_write([Procedure_ID]) ON dbo.[EquipmentModelHasProcedures] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Procedures_write([Procedure_ID]) ON dbo.[EquipmentModelHasProcedures] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[HydrologicalCharacteristics],
    ADD BLOCK PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[HydrologicalCharacteristics] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[HydrologicalCharacteristics] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[LandUse],
    ADD BLOCK PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[LandUse] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[LandUse] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_ValueBinningAxis([ValueBinningAxis_ID]) ON dbo.[ValueBin],
    ADD BLOCK PREDICATE rls.fn_ValueBinningAxis([ValueBinningAxis_ID]) ON dbo.[ValueBin] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_ValueBinningAxis([ValueBinningAxis_ID]) ON dbo.[ValueBin] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Channel] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Dataset] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetChannel] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetShare] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Stream] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] BEFORE UPDATE');
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description])
VALUES (
    N'2.11.0',
    N'ProcessingStep FunctionInfo provenance columns and natural keys; UserAccount.TokenVersion; ValueImage digests and lab identity; UTF-8 MethodParametersHash; organization-owned laboratories, binning axes, watersheds and procedures (procedures may be shared); ManualLocation moves to Equipment.'
);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
