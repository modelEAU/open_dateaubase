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
-- creation order. Annotations are unique by stream, kind and start; duplicates
-- stop the migration on the index that refuses them. History rows are unique by
-- subject and start, and the periods of one subject never overlap: a row
-- recorded twice, identical in every column, is kept once; any other overlap,
-- two rows sharing a start included, stops the migration. Triggers keep the
-- periods apart from then on.
--
-- An equipment needs an identifier, unique within its organization; a site
-- needs a name, unique within its organization; an equipment model needs a
-- manufacturer and a model name, unique as a pair in the shared catalog. A row
-- without one of them, two equipment with one identifier, or two models of one
-- manufacturer with one name stop the migration. A site name used more than
-- once is numbered like the names above.
--
-- Laboratories, binning axes (with their bins) and watersheds (with their land
-- use and hydrological characteristics) belong to an organization, and are
-- unique by name within it. Each organization whose rows use one gets its own:
-- the row itself goes to the lowest-numbered of them (a laboratory at a site:
-- the site's organization), each other organization gets a copy, and its rows
-- (analysis series and lab analyses; axis assignments, vectors and matrices;
-- sites, also those of sub-watersheds) are repointed to it. A copied
-- laboratory has no site; a copied watershed hangs under its organization's
-- copy of the parent. A row no one uses goes to the founding organization. A
-- watershed now needs a name; one without stops the migration.
--
-- Procedures belong to an organization or, with no OrgId, are shared by every
-- organization and changed by none; existing procedures stay shared. A
-- procedure needs a name and is unique by name among the shared ones and within
-- each organization; one without a name stops the migration. Links between
-- equipment models and procedures get an identifier and an OrgId: existing
-- links are shared, and each organization adds and removes its own.
--
-- A row and the rows it references belong to one organization: each reference
-- to an organization-owned row becomes a foreign key over (OrgId, reference),
-- backed by a UQ_<Table>_Org key on the referenced table. A reference that
-- crosses organizations stops the migration and names its key.
--
-- An equipment's manual location moves from its model to the equipment: each
-- equipment gets its model's value.
--
-- A row read through a share (a shared dataset's rows, a shared procedure) can
-- no longer be updated into the session's organization.
--
-- A binned value lies on a bin of the axis its stream or analysis series
-- declares for its role, and an organization's model-procedure link never
-- repeats a shared one. Views list the rows breaking each rule and triggers
-- refuse writes that would add one. A value off its declared axis stops the
-- migration.
--
-- A channel measuring a parameter (a non-image Value channel) records its unit.
-- A channel without one stops the migration.
--
-- Acquisition systems, signal interfaces, events, annotations and lab panels
-- get an owner, who may edit them besides the organization's admins. An event,
-- annotation or lab panel goes to the login of the person who recorded, wrote
-- or created it; a row without one is left unowned, for admins only.
--
-- LandUse and HydrologicalCharacteristics rows take the number of the watershed
-- they describe: databases created at v2.0.0 number them automatically, which
-- stops here.
--
-- Creates the dateaubase_app role the application's login belongs to.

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

-- An error rolls everything back, but some clients go on to the next batch: the
-- check after each one stops the rest from running outside the transaction.

-- Watershed_ID names the watershed a row describes. Where the column is an
-- identity, the table is rebuilt with a plain column, keeping its rows.
IF COLUMNPROPERTY(OBJECT_ID(N'dbo.LandUse'), N'Watershed_ID', 'IsIdentity') = 1
BEGIN
    CREATE TABLE [dbo].[LandUse_plain] (
        [Watershed_ID] INT NOT NULL,
        [Commercial] REAL,
        [GreenSpaces] REAL,
        [Industrial] REAL,
        [Institutional] REAL,
        [Residential] REAL,
        [Agricultural] REAL,
        [Recreational] REAL
    );
    INSERT INTO [dbo].[LandUse_plain] ([Watershed_ID], [Commercial], [GreenSpaces], [Industrial], [Institutional], [Residential], [Agricultural], [Recreational])
    SELECT [Watershed_ID], [Commercial], [GreenSpaces], [Industrial], [Institutional], [Residential], [Agricultural], [Recreational]
    FROM [dbo].[LandUse];
    DROP TABLE [dbo].[LandUse];
    EXEC sp_rename N'dbo.LandUse_plain', N'LandUse';
    ALTER TABLE [dbo].[LandUse] ADD
        CONSTRAINT [PK_LandUse] PRIMARY KEY ([Watershed_ID]),
        CONSTRAINT [FK_LandUse_Watershed_ID] FOREIGN KEY ([Watershed_ID]) REFERENCES [dbo].[Watershed] ([Watershed_ID]);
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COLUMNPROPERTY(OBJECT_ID(N'dbo.HydrologicalCharacteristics'), N'Watershed_ID', 'IsIdentity') = 1
BEGIN
    CREATE TABLE [dbo].[HydrologicalCharacteristics_plain] (
        [Watershed_ID] INT NOT NULL,
        [UrbanArea] REAL,
        [Forest] REAL,
        [Wetlands] REAL,
        [Cropland] REAL,
        [Meadow] REAL,
        [Grassland] REAL
    );
    INSERT INTO [dbo].[HydrologicalCharacteristics_plain] ([Watershed_ID], [UrbanArea], [Forest], [Wetlands], [Cropland], [Meadow], [Grassland])
    SELECT [Watershed_ID], [UrbanArea], [Forest], [Wetlands], [Cropland], [Meadow], [Grassland]
    FROM [dbo].[HydrologicalCharacteristics];
    DROP TABLE [dbo].[HydrologicalCharacteristics];
    EXEC sp_rename N'dbo.HydrologicalCharacteristics_plain', N'HydrologicalCharacteristics';
    ALTER TABLE [dbo].[HydrologicalCharacteristics] ADD
        CONSTRAINT [PK_HydrologicalCharacteristics] PRIMARY KEY ([Watershed_ID]),
        CONSTRAINT [FK_HydrologicalCharacteristics_Watershed_ID] FOREIGN KEY ([Watershed_ID]) REFERENCES [dbo].[Watershed] ([Watershed_ID]);
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodAuthor') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodAuthor] NVARCHAR(200) NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodReference') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodReference] NVARCHAR(500) NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'RequiresCalibration') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [RequiresCalibration] BIT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'OutputSuffix') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [OutputSuffix] NVARCHAR(50) NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.UserAccount', N'TokenVersion') IS NULL
    ALTER TABLE [dbo].[UserAccount] ADD [TokenVersion] INT NOT NULL DEFAULT 0
        CONSTRAINT [CK_UserAccount_TokenVersion] CHECK ([TokenVersion] >= 0);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Observation', N'LabAnalysisKey') IS NULL
    ALTER TABLE [dbo].[Observation]
        ADD [LabAnalysisKey] AS (CAST(ISNULL([LabAnalysis_ID], 0) AS INT)) PERSISTED NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.UQ_Observation_LabAnalysisKey', N'UQ') IS NULL
    ALTER TABLE [dbo].[Observation]
        ADD CONSTRAINT [UQ_Observation_LabAnalysisKey] UNIQUE ([Observation_ID], [LabAnalysisKey]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.UQ_LabAnalysis_SeriesSample', N'UQ') IS NULL
    ALTER TABLE [dbo].[LabAnalysis]
        ADD CONSTRAINT [UQ_LabAnalysis_SeriesSample] UNIQUE ([LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ValueImage', N'ImageSha256') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD
        [ImageSha256] VARBINARY(32) NULL,
        [LabAnalysis_ID] INT NULL,
        [AnalysisSeries_ID] INT NULL,
        [Sample_ID] INT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- Row-level security filters every session, sysadmin included: switch the
-- policy off while copying the lab identity across organizations.
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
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
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ValueImage', N'LabAnalysisKey') IS NULL
    ALTER TABLE [dbo].[ValueImage]
        ADD [LabAnalysisKey] AS (CAST(ISNULL([LabAnalysis_ID], 0) AS INT)) PERSISTED NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.CK_ValueImage_LabIdentity', N'C') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [CK_ValueImage_LabIdentity] CHECK (
        ([LabAnalysis_ID] IS NULL AND [AnalysisSeries_ID] IS NULL AND [Sample_ID] IS NULL)
        OR ([LabAnalysis_ID] IS NOT NULL AND [AnalysisSeries_ID] IS NOT NULL AND [Sample_ID] IS NOT NULL));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.CK_ValueImage_Sha256Length', N'C') IS NULL
    ALTER TABLE [dbo].[ValueImage]
        ADD CONSTRAINT [CK_ValueImage_Sha256Length] CHECK (DATALENGTH([ImageSha256]) = 32);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.FK_ValueImage_ObservationSource', N'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_ObservationSource]
        FOREIGN KEY ([Observation_ID], [LabAnalysisKey])
        REFERENCES [dbo].[Observation] ([Observation_ID], [LabAnalysisKey]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.FK_ValueImage_LabAnalysis', N'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_LabAnalysis]
        FOREIGN KEY ([LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID])
        REFERENCES [dbo].[LabAnalysis] ([LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UQ_ValueImage_LabImage' AND object_id = OBJECT_ID(N'dbo.ValueImage'))
    CREATE UNIQUE INDEX [UQ_ValueImage_LabImage] ON [dbo].[ValueImage] ([AnalysisSeries_ID], [Sample_ID], [ImageSha256])
        WHERE [LabAnalysis_ID] IS NOT NULL AND [ImageSha256] IS NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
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
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodParametersHash') IS NULL
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodParametersHash] AS (CAST(HASHBYTES('SHA2_256', CAST([MethodParameters] COLLATE Latin1_General_100_BIN2_UTF8 AS VARCHAR(MAX))) AS VARBINARY(32))) PERSISTED;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    CREATE UNIQUE INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep] ([OrgId], [MethodName], [MethodParametersHash]) WHERE [OperationKind_ID] = 8;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- Natural keys. Row-level security filters every session, sysadmin included:
-- switch the policy off to check and number the rows of every organization.
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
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
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ProcessingStep] ALTER COLUMN [ExecutedDateTime] DATETIME2(7) NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @incomplete NVARCHAR(MAX) = (
    SELECT STRING_AGG(CONCAT([what], N' ', [id]), N', ') WITHIN GROUP (ORDER BY [what], [id])
    FROM (
        SELECT N'Equipment without an Identifier' AS [what], [Equipment_ID] AS [id] FROM [dbo].[Equipment] WHERE [Identifier] IS NULL
        UNION ALL SELECT N'Site without a Name', [Site_ID] FROM [dbo].[Site] WHERE [Name] IS NULL
        UNION ALL SELECT N'EquipmentModel without a Manufacturer', [EquipmentModel_ID] FROM [dbo].[EquipmentModel] WHERE [Manufacturer] IS NULL
        UNION ALL SELECT N'EquipmentModel without an EquipmentModel name', [EquipmentModel_ID] FROM [dbo].[EquipmentModel] WHERE [EquipmentModel] IS NULL
    ) AS missing
);
IF @incomplete IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'Rows missing a required value: ' + @incomplete + N'. Fill each one in, then migrate again.', 2048);
    THROW 51000, @message, 1;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @unitless NVARCHAR(MAX) = (
    SELECT STRING_AGG(CAST([Stream_ID] AS NVARCHAR(MAX)), N', ') WITHIN GROUP (ORDER BY [Stream_ID])
    FROM [dbo].[Channel] WHERE [UnitParameter_ID] IS NOT NULL AND [Unit_ID] IS NULL
);
IF @unitless IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'Channels measuring a parameter without a unit: ' + @unitless
        + N'. Record the unit of each one (scripts/maintenance/audit_channel_units.py --apply), then migrate again.', 2048);
    THROW 51000, @message, 1;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE [name] = N'CK_Channel_MeasurementHasUnit')
    ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [CK_Channel_MeasurementHasUnit] CHECK ([UnitParameter_ID] IS NULL OR [Unit_ID] IS NOT NULL);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @duplicated NVARCHAR(MAX) = (
    SELECT STRING_AGG([ids], N'; ') WITHIN GROUP (ORDER BY [ids])
    FROM (
        SELECT N'Equipment ' + STRING_AGG(CAST([Equipment_ID] AS NVARCHAR(MAX)), N', ') WITHIN GROUP (ORDER BY [Equipment_ID]) AS [ids]
        FROM [dbo].[Equipment] GROUP BY [OrgId], [Identifier] HAVING COUNT(*) > 1
        UNION ALL
        SELECT N'EquipmentModel ' + STRING_AGG(CAST([EquipmentModel_ID] AS NVARCHAR(MAX)), N', ') WITHIN GROUP (ORDER BY [EquipmentModel_ID])
        FROM [dbo].[EquipmentModel] GROUP BY [Manufacturer], [EquipmentModel] HAVING COUNT(*) > 1
    ) AS dups
);
IF @duplicated IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'Rows recorded more than once: ' + @duplicated
        + N'. Each group shares one identifier (equipment, per organization) or one manufacturer and model name;'
        + N' merge or rename them, then migrate again.', 2048);
    THROW 51000, @message, 1;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- A history row recorded twice, identical in every column, is one period: keep the first.
DELETE d FROM [dbo].[ChannelPortHistory] AS d WHERE EXISTS (
    SELECT 1 FROM [dbo].[ChannelPortHistory] AS k WHERE k.[ChannelPortHistory_ID] < d.[ChannelPortHistory_ID]
    AND EXISTS (SELECT k.[Channel_ID], k.[SignalInterfacePort_ID], k.[ValidFrom], k.[ValidTo], k.[GatingNote], k.[OrgId] INTERSECT SELECT d.[Channel_ID], d.[SignalInterfacePort_ID], d.[ValidFrom], d.[ValidTo], d.[GatingNote], d.[OrgId]));
DELETE d FROM [dbo].[DASLocationHistory] AS d WHERE EXISTS (
    SELECT 1 FROM [dbo].[DASLocationHistory] AS k WHERE k.[DASLocationHistory_ID] < d.[DASLocationHistory_ID]
    AND EXISTS (SELECT k.[DataAcquisitionSystem_ID], k.[Site_ID], k.[Campaign_ID], k.[ValidFrom], k.[ValidTo], k.[Notes], k.[OrgId] INTERSECT SELECT d.[DataAcquisitionSystem_ID], d.[Site_ID], d.[Campaign_ID], d.[ValidFrom], d.[ValidTo], d.[Notes], d.[OrgId]));
DELETE d FROM [dbo].[EquipmentLocationHistory] AS d WHERE EXISTS (
    SELECT 1 FROM [dbo].[EquipmentLocationHistory] AS k WHERE k.[EquipmentLocationHistory_ID] < d.[EquipmentLocationHistory_ID]
    AND EXISTS (SELECT k.[Equipment_ID], k.[SamplingPoint_ID], k.[ValidFrom], k.[ValidTo], k.[Campaign_ID], k.[Notes], k.[OrgId] INTERSECT SELECT d.[Equipment_ID], d.[SamplingPoint_ID], d.[ValidFrom], d.[ValidTo], d.[Campaign_ID], d.[Notes], d.[OrgId]));
DELETE d FROM [dbo].[EquipmentWiringHistory] AS d WHERE EXISTS (
    SELECT 1 FROM [dbo].[EquipmentWiringHistory] AS k WHERE k.[EquipmentWiringHistory_ID] < d.[EquipmentWiringHistory_ID]
    AND EXISTS (SELECT k.[Equipment_ID], k.[SignalInterface_ID], k.[SignalInterfacePort_ID], k.[ValidFrom], k.[ValidTo], k.[Note], k.[OrgId] INTERSECT SELECT d.[Equipment_ID], d.[SignalInterface_ID], d.[SignalInterfacePort_ID], d.[ValidFrom], d.[ValidTo], d.[Note], d.[OrgId]));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @overlapping NVARCHAR(MAX) = (
    SELECT STRING_AGG(CONCAT([tbl], N' ', [first], N' and ', [second]), N', ') WITHIN GROUP (ORDER BY [tbl], [first], [second])
    FROM (
        SELECT N'ChannelPortHistory' AS [tbl], a.[ChannelPortHistory_ID] AS [first], b.[ChannelPortHistory_ID] AS [second]
        FROM [dbo].[ChannelPortHistory] AS a JOIN [dbo].[ChannelPortHistory] AS b ON b.[Channel_ID] = a.[Channel_ID] AND b.[ChannelPortHistory_ID] > a.[ChannelPortHistory_ID]
        WHERE (a.[ValidTo] IS NULL OR b.[ValidFrom] < a.[ValidTo]) AND (b.[ValidTo] IS NULL OR a.[ValidFrom] < b.[ValidTo])
        UNION ALL SELECT N'DASLocationHistory', a.[DASLocationHistory_ID], b.[DASLocationHistory_ID]
        FROM [dbo].[DASLocationHistory] AS a JOIN [dbo].[DASLocationHistory] AS b ON b.[DataAcquisitionSystem_ID] = a.[DataAcquisitionSystem_ID] AND b.[DASLocationHistory_ID] > a.[DASLocationHistory_ID]
        WHERE (a.[ValidTo] IS NULL OR b.[ValidFrom] < a.[ValidTo]) AND (b.[ValidTo] IS NULL OR a.[ValidFrom] < b.[ValidTo])
        UNION ALL SELECT N'EquipmentLocationHistory', a.[EquipmentLocationHistory_ID], b.[EquipmentLocationHistory_ID]
        FROM [dbo].[EquipmentLocationHistory] AS a JOIN [dbo].[EquipmentLocationHistory] AS b ON b.[Equipment_ID] = a.[Equipment_ID] AND b.[EquipmentLocationHistory_ID] > a.[EquipmentLocationHistory_ID]
        WHERE (a.[ValidTo] IS NULL OR b.[ValidFrom] < a.[ValidTo]) AND (b.[ValidTo] IS NULL OR a.[ValidFrom] < b.[ValidTo])
        UNION ALL SELECT N'EquipmentWiringHistory', a.[EquipmentWiringHistory_ID], b.[EquipmentWiringHistory_ID]
        FROM [dbo].[EquipmentWiringHistory] AS a JOIN [dbo].[EquipmentWiringHistory] AS b ON b.[Equipment_ID] = a.[Equipment_ID] AND b.[EquipmentWiringHistory_ID] > a.[EquipmentWiringHistory_ID]
        WHERE (a.[ValidTo] IS NULL OR b.[ValidFrom] < a.[ValidTo]) AND (b.[ValidTo] IS NULL OR a.[ValidFrom] < b.[ValidTo])
    ) AS pairs
);
IF @overlapping IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'History rows whose periods overlap: ' + @overlapping
        + N'. A subject has one record at a time; close or correct the overlapping periods, then migrate again.', 2048);
    THROW 51000, @message, 1;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Equipment] ALTER COLUMN [Identifier] NVARCHAR(100) NOT NULL;
ALTER TABLE [dbo].[Site] ALTER COLUMN [Name] NVARCHAR(100) NOT NULL;
ALTER TABLE [dbo].[EquipmentModel] ALTER COLUMN [Manufacturer] NVARCHAR(100) NOT NULL;
ALTER TABLE [dbo].[EquipmentModel] ALTER COLUMN [EquipmentModel] NVARCHAR(100) NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

EXEC sp_refreshview N'dbo.vw_DeploymentCoherence';
EXEC sp_refreshview N'dbo.vw_DeviceStatus';
EXEC sp_refreshview N'dbo.vw_UnclassifiedEquipment';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Laboratory', N'OrgId') IS NULL
    ALTER TABLE [dbo].[Laboratory] ADD [OrgId] INT NULL, [OwnerAccount_ID] INT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ValueBinningAxis', N'OrgId') IS NULL
    ALTER TABLE [dbo].[ValueBinningAxis] ADD [OrgId] INT NULL, [OwnerAccount_ID] INT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Watershed', N'OrgId') IS NULL
    ALTER TABLE [dbo].[Watershed] ADD [OrgId] INT NULL, [OwnerAccount_ID] INT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Procedures', N'OrgId') IS NULL
    ALTER TABLE [dbo].[Procedures] ADD
        [OrgId] INT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
        [OwnerAccount_ID] INT NULL DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.DataAcquisitionSystem', N'OwnerAccount_ID') IS NULL
    ALTER TABLE [dbo].[DataAcquisitionSystem] ADD [OwnerAccount_ID] INT NULL
        CONSTRAINT [FK_DataAcquisitionSystem_OwnerAccount_ID] REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
IF COL_LENGTH(N'dbo.SignalInterface', N'OwnerAccount_ID') IS NULL
    ALTER TABLE [dbo].[SignalInterface] ADD [OwnerAccount_ID] INT NULL
        CONSTRAINT [FK_SignalInterface_OwnerAccount_ID] REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
IF COL_LENGTH(N'dbo.Event', N'OwnerAccount_ID') IS NULL
    ALTER TABLE [dbo].[Event] ADD [OwnerAccount_ID] INT NULL
        CONSTRAINT [FK_Event_OwnerAccount_ID] REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
IF COL_LENGTH(N'dbo.Annotation', N'OwnerAccount_ID') IS NULL
    ALTER TABLE [dbo].[Annotation] ADD [OwnerAccount_ID] INT NULL
        CONSTRAINT [FK_Annotation_OwnerAccount_ID] REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
IF COL_LENGTH(N'dbo.LabPanel', N'OwnerAccount_ID') IS NULL
    ALTER TABLE [dbo].[LabPanel] ADD [OwnerAccount_ID] INT NULL
        CONSTRAINT [FK_LabPanel_OwnerAccount_ID] REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- An event, annotation or lab panel is owned by the login of the person who
-- recorded, wrote or created it; the other rows stay unowned, for admins.
UPDATE r SET r.[OwnerAccount_ID] = m.[UserAccount_ID]
FROM [dbo].[Event] r
JOIN [dbo].[Membership] m ON m.[Person_ID] = r.[RecordedByPerson_ID] AND m.[Organization_ID] = r.[OrgId]
WHERE r.[OwnerAccount_ID] IS NULL;
UPDATE r SET r.[OwnerAccount_ID] = m.[UserAccount_ID]
FROM [dbo].[Annotation] r
JOIN [dbo].[Membership] m ON m.[Person_ID] = r.[AuthorPerson_ID] AND m.[Organization_ID] = r.[OrgId]
WHERE r.[OwnerAccount_ID] IS NULL;
UPDATE r SET r.[OwnerAccount_ID] = m.[UserAccount_ID]
FROM [dbo].[LabPanel] r
JOIN [dbo].[Membership] m ON m.[Person_ID] = r.[CreatedByPerson_ID] AND m.[Organization_ID] = r.[OrgId]
WHERE r.[OwnerAccount_ID] IS NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[DataAcquisitionSystem] ADD DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
ALTER TABLE [dbo].[SignalInterface] ADD DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
ALTER TABLE [dbo].[Event] ADD DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
ALTER TABLE [dbo].[Annotation] ADD DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
ALTER TABLE [dbo].[LabPanel] ADD DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- The organizations whose rows use each laboratory, axis and watershed. A
-- watershed is used by the sites of its whole subtree; an axis also by the
-- vectors and matrices recorded on its bins.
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
    UNION ALL SELECT N'ValueBinningAxis', b.[ValueBinningAxis_ID], o.[OrgId] FROM [dbo].[ValueVector] v
        JOIN [dbo].[ValueBin] b ON b.[ValueBin_ID] = v.[ValueBin_ID] JOIN [dbo].[Observation] o ON o.[Observation_ID] = v.[Observation_ID]
    UNION ALL SELECT N'ValueBinningAxis', b.[ValueBinningAxis_ID], o.[OrgId] FROM [dbo].[ValueMatrix] v
        JOIN [dbo].[ValueBin] b ON b.[ValueBin_ID] IN (v.[RowValueBin_ID], v.[ColValueBin_ID]) JOIN [dbo].[Observation] o ON o.[Observation_ID] = v.[Observation_ID]
    UNION ALL SELECT N'Watershed', t.[root], s.[OrgId] FROM tree t JOIN [dbo].[Site] s ON s.[Watershed_ID] = t.[node]
) AS used
OPTION (MAXRECURSION 0);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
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
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- Each organization that uses a row gets one: the original goes to the
-- lowest-numbered of them (a laboratory at a site: the site's organization; a
-- row no one uses: the founding organization), every other one gets a copy,
-- and its rows are repointed to its copy.
DECLARE @founder INT = (SELECT MIN([Organization_ID]) FROM [dbo].[Organization]);

UPDATE l SET l.[OrgId] = COALESCE(s.[OrgId], u.[OrgId], @founder)
FROM [dbo].[Laboratory] l
LEFT JOIN [dbo].[Site] s ON s.[Site_ID] = l.[Site_ID]
OUTER APPLY (SELECT MIN([OrgId]) AS [OrgId] FROM #users WHERE [tbl] = N'Laboratory' AND [id] = l.[Laboratory_ID]) u;

CREATE TABLE #lab_map ([old_id] INT, [OrgId] INT, [new_id] INT);
MERGE [dbo].[Laboratory] AS l
USING (
    SELECT x.[Laboratory_ID], x.[Name], x.[Description], u.[OrgId]
    FROM #users u JOIN [dbo].[Laboratory] x ON x.[Laboratory_ID] = u.[id]
    WHERE u.[tbl] = N'Laboratory' AND u.[OrgId] <> x.[OrgId]
) AS src ON 1 = 0
WHEN NOT MATCHED THEN INSERT ([Name], [Description], [OrgId]) VALUES (src.[Name], src.[Description], src.[OrgId])
OUTPUT src.[Laboratory_ID], src.[OrgId], inserted.[Laboratory_ID] INTO #lab_map;

UPDATE t SET t.[Laboratory_ID] = m.[new_id]
FROM [dbo].[AnalysisSeries] t JOIN #lab_map m ON m.[old_id] = t.[Laboratory_ID] AND m.[OrgId] = t.[OrgId];
UPDATE t SET t.[Laboratory_ID] = m.[new_id]
FROM [dbo].[LabAnalysis] t JOIN #lab_map m ON m.[old_id] = t.[Laboratory_ID] AND m.[OrgId] = t.[OrgId];

UPDATE a SET a.[OrgId] = COALESCE(u.[OrgId], @founder)
FROM [dbo].[ValueBinningAxis] a
OUTER APPLY (SELECT MIN([OrgId]) AS [OrgId] FROM #users WHERE [tbl] = N'ValueBinningAxis' AND [id] = a.[ValueBinningAxis_ID]) u;

CREATE TABLE #axis_map ([old_id] INT, [OrgId] INT, [new_id] INT);
MERGE [dbo].[ValueBinningAxis] AS a
USING (
    SELECT x.[ValueBinningAxis_ID], x.[Name], x.[Description], x.[NumberOfBins], x.[Unit_ID], x.[BinKind_ID], u.[OrgId]
    FROM #users u JOIN [dbo].[ValueBinningAxis] x ON x.[ValueBinningAxis_ID] = u.[id]
    WHERE u.[tbl] = N'ValueBinningAxis' AND u.[OrgId] <> x.[OrgId]
) AS src ON 1 = 0
WHEN NOT MATCHED THEN
    INSERT ([Name], [Description], [NumberOfBins], [Unit_ID], [BinKind_ID], [OrgId])
    VALUES (src.[Name], src.[Description], src.[NumberOfBins], src.[Unit_ID], src.[BinKind_ID], src.[OrgId])
OUTPUT src.[ValueBinningAxis_ID], src.[OrgId], inserted.[ValueBinningAxis_ID] INTO #axis_map;

CREATE TABLE #bin_map ([old_id] INT, [OrgId] INT, [new_id] INT);
MERGE [dbo].[ValueBin] AS b
USING (
    SELECT x.[ValueBin_ID], m.[new_id] AS [axis], m.[OrgId], x.[BinIndex], x.[LowerBound], x.[UpperBound], x.[NominalValue]
    FROM [dbo].[ValueBin] x JOIN #axis_map m ON m.[old_id] = x.[ValueBinningAxis_ID]
) AS src ON 1 = 0
WHEN NOT MATCHED THEN
    INSERT ([ValueBinningAxis_ID], [BinIndex], [LowerBound], [UpperBound], [NominalValue])
    VALUES (src.[axis], src.[BinIndex], src.[LowerBound], src.[UpperBound], src.[NominalValue])
OUTPUT src.[ValueBin_ID], src.[OrgId], inserted.[ValueBin_ID] INTO #bin_map;

UPDATE t SET t.[ValueBinningAxis_ID] = m.[new_id]
FROM [dbo].[AnalysisSeriesAxis] t JOIN #axis_map m ON m.[old_id] = t.[ValueBinningAxis_ID] AND m.[OrgId] = t.[OrgId];
UPDATE t SET t.[ValueBinningAxis_ID] = m.[new_id]
FROM [dbo].[ChannelAxis] t JOIN #axis_map m ON m.[old_id] = t.[ValueBinningAxis_ID] AND m.[OrgId] = t.[OrgId];
UPDATE v SET v.[ValueBin_ID] = m.[new_id]
FROM [dbo].[ValueVector] v JOIN [dbo].[Observation] o ON o.[Observation_ID] = v.[Observation_ID]
JOIN #bin_map m ON m.[old_id] = v.[ValueBin_ID] AND m.[OrgId] = o.[OrgId];
UPDATE v SET v.[RowValueBin_ID] = m.[new_id]
FROM [dbo].[ValueMatrix] v JOIN [dbo].[Observation] o ON o.[Observation_ID] = v.[Observation_ID]
JOIN #bin_map m ON m.[old_id] = v.[RowValueBin_ID] AND m.[OrgId] = o.[OrgId];
UPDATE v SET v.[ColValueBin_ID] = m.[new_id]
FROM [dbo].[ValueMatrix] v JOIN [dbo].[Observation] o ON o.[Observation_ID] = v.[Observation_ID]
JOIN #bin_map m ON m.[old_id] = v.[ColValueBin_ID] AND m.[OrgId] = o.[OrgId];

-- A watershed no site uses follows its parent's organization.
SELECT [id], [OrgId] INTO #sheds FROM #users WHERE [tbl] = N'Watershed';
WHILE 1 = 1
BEGIN
    INSERT INTO #sheds ([id], [OrgId])
    SELECT w.[Watershed_ID], COALESCE(p.[OrgId], @founder)
    FROM [dbo].[Watershed] w
    OUTER APPLY (SELECT MIN([OrgId]) AS [OrgId] FROM #sheds WHERE [id] = w.[ParentWatershed_ID]) p
    WHERE NOT EXISTS (SELECT 1 FROM #sheds s WHERE s.[id] = w.[Watershed_ID])
      AND (w.[ParentWatershed_ID] IS NULL OR p.[OrgId] IS NOT NULL);
    IF @@ROWCOUNT = 0 BREAK;
END;

UPDATE w SET w.[OrgId] = o.[OrgId]
FROM [dbo].[Watershed] w JOIN (SELECT [id], MIN([OrgId]) AS [OrgId] FROM #sheds GROUP BY [id]) o ON o.[id] = w.[Watershed_ID];

CREATE TABLE #shed_map ([old_id] INT, [OrgId] INT, [new_id] INT);
INSERT INTO #shed_map SELECT [Watershed_ID], [OrgId], [Watershed_ID] FROM [dbo].[Watershed];
MERGE [dbo].[Watershed] AS w
USING (
    SELECT x.[Watershed_ID], x.[Name], x.[Description], x.[SurfaceArea], x.[ConcentrationTime], x.[ImperviousSurface],
           x.[GeometryGeoJSON], s.[OrgId]
    FROM #sheds s JOIN [dbo].[Watershed] x ON x.[Watershed_ID] = s.[id]
    WHERE s.[OrgId] <> x.[OrgId]
) AS src ON 1 = 0
WHEN NOT MATCHED THEN
    INSERT ([Name], [Description], [SurfaceArea], [ConcentrationTime], [ImperviousSurface], [GeometryGeoJSON], [OrgId])
    VALUES (src.[Name], src.[Description], src.[SurfaceArea], src.[ConcentrationTime], src.[ImperviousSurface],
            src.[GeometryGeoJSON], src.[OrgId])
OUTPUT src.[Watershed_ID], src.[OrgId], inserted.[Watershed_ID] INTO #shed_map;

UPDATE w SET w.[ParentWatershed_ID] = parent.[new_id]
FROM [dbo].[Watershed] w
JOIN #shed_map m ON m.[new_id] = w.[Watershed_ID]
JOIN [dbo].[Watershed] original ON original.[Watershed_ID] = m.[old_id]
JOIN #shed_map parent ON parent.[old_id] = original.[ParentWatershed_ID] AND parent.[OrgId] = m.[OrgId];

UPDATE s SET s.[Watershed_ID] = m.[new_id]
FROM [dbo].[Site] s JOIN #shed_map m ON m.[old_id] = s.[Watershed_ID] AND m.[OrgId] = s.[OrgId];

INSERT INTO [dbo].[LandUse] ([Watershed_ID], [Commercial], [GreenSpaces], [Industrial], [Institutional], [Residential], [Agricultural], [Recreational])
SELECT m.[new_id], x.[Commercial], x.[GreenSpaces], x.[Industrial], x.[Institutional], x.[Residential], x.[Agricultural], x.[Recreational]
FROM [dbo].[LandUse] x JOIN #shed_map m ON m.[old_id] = x.[Watershed_ID] AND m.[new_id] <> m.[old_id];

INSERT INTO [dbo].[HydrologicalCharacteristics] ([Watershed_ID], [UrbanArea], [Forest], [Wetlands], [Cropland], [Meadow], [Grassland])
SELECT m.[new_id], x.[UrbanArea], x.[Forest], x.[Wetlands], x.[Cropland], x.[Meadow], x.[Grassland]
FROM [dbo].[HydrologicalCharacteristics] x JOIN #shed_map m ON m.[old_id] = x.[Watershed_ID] AND m.[new_id] <> m.[old_id];

DROP TABLE #users, #lab_map, #axis_map, #bin_map, #sheds, #shed_map;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Laboratory] ALTER COLUMN [OrgId] INT NOT NULL;
ALTER TABLE [dbo].[ValueBinningAxis] ALTER COLUMN [OrgId] INT NOT NULL;
ALTER TABLE [dbo].[Watershed] ALTER COLUMN [OrgId] INT NOT NULL;
ALTER TABLE [dbo].[Watershed] ALTER COLUMN [Name] NVARCHAR(100) NOT NULL;
ALTER TABLE [dbo].[Procedures] ALTER COLUMN [ProcedureName] NVARCHAR(100) NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Laboratory] ADD DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int) FOR [OrgId],
    DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
ALTER TABLE [dbo].[ValueBinningAxis] ADD DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int) FOR [OrgId],
    DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
ALTER TABLE [dbo].[Watershed] ADD DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int) FOR [OrgId],
    DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int) FOR [OwnerAccount_ID];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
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
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- A model's procedures are linked per organization; the links that exist
-- are shared by every organization, like the procedures they name.
ALTER TABLE [dbo].[EquipmentModelHasProcedures] DROP CONSTRAINT [PK_EquipmentModelHasProcedures];
ALTER TABLE [dbo].[EquipmentModelHasProcedures] ADD
    [EquipmentModelHasProcedures_ID] INT IDENTITY(1,1) NOT NULL,
    [OrgId] INT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[EquipmentModelHasProcedures] ADD
    DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int) FOR [OrgId],
    CONSTRAINT [PK_EquipmentModelHasProcedures] PRIMARY KEY ([EquipmentModelHasProcedures_ID]),
    CONSTRAINT [UQ_EquipmentModelHasProcedures_Link] UNIQUE ([OrgId], [EquipmentModel_ID], [Procedure_ID]),
    CONSTRAINT [FK_EquipmentModelHasProcedures_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Equipment', N'ManualLocation') IS NULL
    ALTER TABLE [dbo].[Equipment] ADD [ManualLocation] NVARCHAR(1000) NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.EquipmentModel', N'ManualLocation') IS NOT NULL
BEGIN
    EXEC(N'UPDATE e SET e.[ManualLocation] = m.[ManualLocation]
        FROM [dbo].[Equipment] e JOIN [dbo].[EquipmentModel] m ON m.[EquipmentModel_ID] = e.[EquipmentModel_ID]
        WHERE m.[ManualLocation] IS NOT NULL');
    ALTER TABLE [dbo].[EquipmentModel] DROP COLUMN [ManualLocation];
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- A name repeated within its scope gets " (n)" appended until no two rows
-- share it; a row this migration renamed yields to a name someone wrote.
IF OBJECT_ID(N'tempdb..#NumberRepeatedNames') IS NOT NULL DROP PROCEDURE #NumberRepeatedNames;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE PROCEDURE #NumberRepeatedNames
    @table SYSNAME, @name SYSNAME, @scope NVARCHAR(200), @id SYSNAME, @length INT
AS
BEGIN
    CREATE TABLE #renamed ([Id] INT NOT NULL);
    DECLARE @sql NVARCHAR(MAX) = N'
WITH numbered AS (
    SELECT t.' + QUOTENAME(@name) + N' AS [Name], t.' + QUOTENAME(@id) + N' AS [Id],
        ROW_NUMBER() OVER (PARTITION BY ' + @scope + N', t.' + QUOTENAME(@name) + N'
                           ORDER BY CASE WHEN r.[Id] IS NULL THEN 0 ELSE 1 END, t.' + QUOTENAME(@id) + N') AS n
    FROM [dbo].' + QUOTENAME(@table) + N' AS t
    LEFT JOIN (SELECT DISTINCT [Id] FROM #renamed) AS r ON r.[Id] = t.' + QUOTENAME(@id) + N'
)
UPDATE numbered SET [Name] = LEFT([Name], @length - LEN(CONCAT(N'' ('', n, N'')''))) + CONCAT(N'' ('', n, N'')'')
OUTPUT inserted.[Id] INTO #renamed ([Id])
WHERE n > 1;
SET @renamed = @@ROWCOUNT;';
    DECLARE @renamed INT = 1, @pass INT = 0;
    WHILE @renamed > 0
    BEGIN
        IF @pass = 10
        BEGIN
            DECLARE @message NVARCHAR(2048) = CONCAT(
                N'Names in dbo.', @table, N' still repeat after numbering them; shorten them, then migrate again.');
            THROW 51000, @message, 1;
        END
        EXEC sp_executesql @sql, N'@length INT, @renamed INT OUTPUT', @length, @renamed OUTPUT;
        SET @pass += 1;
    END
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

EXEC #NumberRepeatedNames N'Watershed', N'Name', N'[OrgId]', N'Watershed_ID', 100;
EXEC #NumberRepeatedNames N'Procedures', N'ProcedureName', N'[OrgId]', N'Procedure_ID', 100;
EXEC #NumberRepeatedNames N'Site', N'Name', N'[OrgId]', N'Site_ID', 100;
EXEC #NumberRepeatedNames N'Laboratory', N'Name', N'[OrgId]', N'Laboratory_ID', 200;
EXEC #NumberRepeatedNames N'ValueBinningAxis', N'Name', N'[OrgId]', N'ValueBinningAxis_ID', 200;
EXEC #NumberRepeatedNames N'Campaign', N'Name', N'[OrgId]', N'Campaign_ID', 200;
EXEC #NumberRepeatedNames N'LabPanel', N'Name', N'[OrgId]', N'LabPanel_ID', 200;
EXEC #NumberRepeatedNames N'DataAcquisitionSystem', N'Name', N'[OrgId]', N'DataAcquisitionSystem_ID', 200;
EXEC #NumberRepeatedNames N'SamplingPoint', N'SamplingPoint', N'[Site_ID]', N'SamplingPoint_ID', 100;
EXEC #NumberRepeatedNames N'LabExperiment', N'Name', N'[OrgId], [ExperimentDateTime]', N'LabExperiment_ID', 200;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DROP PROCEDURE #NumberRepeatedNames;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- A row and the rows it references belong to one organization. Each
-- reference to an organization-owned row becomes a key over (OrgId, reference).
DECLARE @crossing NVARCHAR(MAX) = (
    SELECT STRING_AGG(CONCAT([key], N' (', n, N')'), N', ') WITHIN GROUP (ORDER BY [key])
    FROM (
        SELECT N'FK_AnalysisSeries_Stream_ID' AS [key], COUNT(*) AS n FROM [dbo].[AnalysisSeries] AS t JOIN [dbo].[Stream] AS p ON p.[Stream_ID] = t.[Stream_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_AnalysisSeries_SamplingPoint_ID' AS [key], COUNT(*) AS n FROM [dbo].[AnalysisSeries] AS t JOIN [dbo].[SamplingPoint] AS p ON p.[SamplingPoint_ID] = t.[SamplingPoint_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_AnalysisSeries_Laboratory_ID' AS [key], COUNT(*) AS n FROM [dbo].[AnalysisSeries] AS t JOIN [dbo].[Laboratory] AS p ON p.[Laboratory_ID] = t.[Laboratory_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_AnalysisSeries_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[AnalysisSeries] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_AnalysisSeriesAxis_AnalysisSeries_ID' AS [key], COUNT(*) AS n FROM [dbo].[AnalysisSeriesAxis] AS t JOIN [dbo].[AnalysisSeries] AS p ON p.[Stream_ID] = t.[AnalysisSeries_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_AnalysisSeriesAxis_ValueBinningAxis_ID' AS [key], COUNT(*) AS n FROM [dbo].[AnalysisSeriesAxis] AS t JOIN [dbo].[ValueBinningAxis] AS p ON p.[ValueBinningAxis_ID] = t.[ValueBinningAxis_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Annotation_Stream_ID' AS [key], COUNT(*) AS n FROM [dbo].[Annotation] AS t JOIN [dbo].[Stream] AS p ON p.[Stream_ID] = t.[Stream_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Annotation_AuthorPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[Annotation] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[AuthorPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Annotation_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[Annotation] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Annotation_Event_ID' AS [key], COUNT(*) AS n FROM [dbo].[Annotation] AS t JOIN [dbo].[Event] AS p ON p.[Event_ID] = t.[Event_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Annotation_Observation_ID' AS [key], COUNT(*) AS n FROM [dbo].[Annotation] AS t JOIN [dbo].[Observation] AS p ON p.[Observation_ID] = t.[Observation_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CalibrationCurve_Event_ID' AS [key], COUNT(*) AS n FROM [dbo].[CalibrationCurve] AS t JOIN [dbo].[Event] AS p ON p.[Event_ID] = t.[Event_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CalibrationCurve_Channel_ID' AS [key], COUNT(*) AS n FROM [dbo].[CalibrationCurve] AS t JOIN [dbo].[Channel] AS p ON p.[Stream_ID] = t.[Channel_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CalibrationCurveCoefficient_CalibrationCurve_ID' AS [key], COUNT(*) AS n FROM [dbo].[CalibrationCurveCoefficient] AS t JOIN [dbo].[CalibrationCurve] AS p ON p.[CalibrationCurve_ID] = t.[CalibrationCurve_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CalibrationReading_Event_ID' AS [key], COUNT(*) AS n FROM [dbo].[CalibrationReading] AS t JOIN [dbo].[Event] AS p ON p.[Event_ID] = t.[Event_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CalibrationReading_Channel_ID' AS [key], COUNT(*) AS n FROM [dbo].[CalibrationReading] AS t JOIN [dbo].[Channel] AS p ON p.[Stream_ID] = t.[Channel_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CalibrationReading_ReferenceObservation_ID' AS [key], COUNT(*) AS n FROM [dbo].[CalibrationReading] AS t JOIN [dbo].[Observation] AS p ON p.[Observation_ID] = t.[ReferenceObservation_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Campaign_ResponsiblePerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[Campaign] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[ResponsiblePerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CampaignChannel_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[CampaignChannel] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CampaignChannel_Channel_ID' AS [key], COUNT(*) AS n FROM [dbo].[CampaignChannel] AS t JOIN [dbo].[Channel] AS p ON p.[Stream_ID] = t.[Channel_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CampaignEquipment_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[CampaignEquipment] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CampaignEquipment_Equipment_ID' AS [key], COUNT(*) AS n FROM [dbo].[CampaignEquipment] AS t JOIN [dbo].[Equipment] AS p ON p.[Equipment_ID] = t.[Equipment_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CampaignMembership_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[CampaignMembership] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CampaignSamplingLocation_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[CampaignSamplingLocation] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_CampaignSamplingLocation_SamplingPoint_ID' AS [key], COUNT(*) AS n FROM [dbo].[CampaignSamplingLocation] AS t JOIN [dbo].[SamplingPoint] AS p ON p.[SamplingPoint_ID] = t.[SamplingPoint_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Channel_Stream_ID' AS [key], COUNT(*) AS n FROM [dbo].[Channel] AS t JOIN [dbo].[Stream] AS p ON p.[Stream_ID] = t.[Stream_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Channel_SignalInterface_ID' AS [key], COUNT(*) AS n FROM [dbo].[Channel] AS t JOIN [dbo].[SignalInterface] AS p ON p.[SignalInterface_ID] = t.[SignalInterface_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Channel_ProducedByStep_ID' AS [key], COUNT(*) AS n FROM [dbo].[Channel] AS t JOIN [dbo].[ProcessingStep] AS p ON p.[ProcessingStep_ID] = t.[ProducedByStep_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ChannelAxis_Channel_ID' AS [key], COUNT(*) AS n FROM [dbo].[ChannelAxis] AS t JOIN [dbo].[Channel] AS p ON p.[Stream_ID] = t.[Channel_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ChannelAxis_ValueBinningAxis_ID' AS [key], COUNT(*) AS n FROM [dbo].[ChannelAxis] AS t JOIN [dbo].[ValueBinningAxis] AS p ON p.[ValueBinningAxis_ID] = t.[ValueBinningAxis_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ChannelPortHistory_Channel_ID' AS [key], COUNT(*) AS n FROM [dbo].[ChannelPortHistory] AS t JOIN [dbo].[Channel] AS p ON p.[Stream_ID] = t.[Channel_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ChannelPortHistory_SignalInterfacePort_ID' AS [key], COUNT(*) AS n FROM [dbo].[ChannelPortHistory] AS t JOIN [dbo].[SignalInterfacePort] AS p ON p.[SignalInterfacePort_ID] = t.[SignalInterfacePort_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ChannelTrait_Stream_ID' AS [key], COUNT(*) AS n FROM [dbo].[ChannelTrait] AS t JOIN [dbo].[Stream] AS p ON p.[Stream_ID] = t.[Stream_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ControlLoop_FallbackControlLoop_ID' AS [key], COUNT(*) AS n FROM [dbo].[ControlLoop] AS t JOIN [dbo].[ControlLoop] AS p ON p.[ControlLoop_ID] = t.[FallbackControlLoop_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ControlLoopApplication_ControlLoop_ID' AS [key], COUNT(*) AS n FROM [dbo].[ControlLoopApplication] AS t JOIN [dbo].[ControlLoop] AS p ON p.[ControlLoop_ID] = t.[ControlLoop_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ControlLoopApplication_AppliedByPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[ControlLoopApplication] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[AppliedByPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ControlLoopPort_ControlLoop_ID' AS [key], COUNT(*) AS n FROM [dbo].[ControlLoopPort] AS t JOIN [dbo].[ControlLoop] AS p ON p.[ControlLoop_ID] = t.[ControlLoop_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ControlLoopPort_Stream_ID' AS [key], COUNT(*) AS n FROM [dbo].[ControlLoopPort] AS t JOIN [dbo].[Stream] AS p ON p.[Stream_ID] = t.[Stream_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_DASLocationHistory_DataAcquisitionSystem_ID' AS [key], COUNT(*) AS n FROM [dbo].[DASLocationHistory] AS t JOIN [dbo].[DataAcquisitionSystem] AS p ON p.[DataAcquisitionSystem_ID] = t.[DataAcquisitionSystem_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_DASLocationHistory_Site_ID' AS [key], COUNT(*) AS n FROM [dbo].[DASLocationHistory] AS t JOIN [dbo].[Site] AS p ON p.[Site_ID] = t.[Site_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_DASLocationHistory_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[DASLocationHistory] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_DataAcquisitionSystem_ParentSystem_ID' AS [key], COUNT(*) AS n FROM [dbo].[DataAcquisitionSystem] AS t JOIN [dbo].[DataAcquisitionSystem] AS p ON p.[DataAcquisitionSystem_ID] = t.[ParentSystem_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Dataset_CreatedByPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[Dataset] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[CreatedByPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_DatasetChannel_Dataset_ID' AS [key], COUNT(*) AS n FROM [dbo].[DatasetChannel] AS t JOIN [dbo].[Dataset] AS p ON p.[Dataset_ID] = t.[Dataset_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_DatasetChannel_Channel_ID' AS [key], COUNT(*) AS n FROM [dbo].[DatasetChannel] AS t JOIN [dbo].[Channel] AS p ON p.[Stream_ID] = t.[Channel_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_DatasetShare_Dataset_ID' AS [key], COUNT(*) AS n FROM [dbo].[DatasetShare] AS t JOIN [dbo].[Dataset] AS p ON p.[Dataset_ID] = t.[Dataset_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_EquipmentLocationHistory_Equipment_ID' AS [key], COUNT(*) AS n FROM [dbo].[EquipmentLocationHistory] AS t JOIN [dbo].[Equipment] AS p ON p.[Equipment_ID] = t.[Equipment_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_EquipmentLocationHistory_SamplingPoint_ID' AS [key], COUNT(*) AS n FROM [dbo].[EquipmentLocationHistory] AS t JOIN [dbo].[SamplingPoint] AS p ON p.[SamplingPoint_ID] = t.[SamplingPoint_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_EquipmentLocationHistory_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[EquipmentLocationHistory] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_EquipmentWiringHistory_Equipment_ID' AS [key], COUNT(*) AS n FROM [dbo].[EquipmentWiringHistory] AS t JOIN [dbo].[Equipment] AS p ON p.[Equipment_ID] = t.[Equipment_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_EquipmentWiringHistory_SignalInterface_ID' AS [key], COUNT(*) AS n FROM [dbo].[EquipmentWiringHistory] AS t JOIN [dbo].[SignalInterface] AS p ON p.[SignalInterface_ID] = t.[SignalInterface_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_EquipmentWiringHistory_SignalInterfacePort_ID' AS [key], COUNT(*) AS n FROM [dbo].[EquipmentWiringHistory] AS t JOIN [dbo].[SignalInterfacePort] AS p ON p.[SignalInterfacePort_ID] = t.[SignalInterfacePort_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Event_Channel_ID' AS [key], COUNT(*) AS n FROM [dbo].[Event] AS t JOIN [dbo].[Channel] AS p ON p.[Stream_ID] = t.[Channel_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Event_Equipment_ID' AS [key], COUNT(*) AS n FROM [dbo].[Event] AS t JOIN [dbo].[Equipment] AS p ON p.[Equipment_ID] = t.[Equipment_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Event_SignalInterface_ID' AS [key], COUNT(*) AS n FROM [dbo].[Event] AS t JOIN [dbo].[SignalInterface] AS p ON p.[SignalInterface_ID] = t.[SignalInterface_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Event_DataAcquisitionSystem_ID' AS [key], COUNT(*) AS n FROM [dbo].[Event] AS t JOIN [dbo].[DataAcquisitionSystem] AS p ON p.[DataAcquisitionSystem_ID] = t.[DataAcquisitionSystem_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Event_SamplingPoint_ID' AS [key], COUNT(*) AS n FROM [dbo].[Event] AS t JOIN [dbo].[SamplingPoint] AS p ON p.[SamplingPoint_ID] = t.[SamplingPoint_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Event_ProcessUnit_ID' AS [key], COUNT(*) AS n FROM [dbo].[Event] AS t JOIN [dbo].[ProcessUnit] AS p ON p.[ProcessUnit_ID] = t.[ProcessUnit_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Event_Site_ID' AS [key], COUNT(*) AS n FROM [dbo].[Event] AS t JOIN [dbo].[Site] AS p ON p.[Site_ID] = t.[Site_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Event_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[Event] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Event_PerformedByPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[Event] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[PerformedByPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Event_RecordedByPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[Event] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[RecordedByPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabAnalysis_LabExperiment_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabAnalysis] AS t JOIN [dbo].[LabExperiment] AS p ON p.[LabExperiment_ID] = t.[LabExperiment_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabAnalysis_AnalysisSeries_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabAnalysis] AS t JOIN [dbo].[AnalysisSeries] AS p ON p.[Stream_ID] = t.[AnalysisSeries_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabAnalysis_Sample_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabAnalysis] AS t JOIN [dbo].[Sample] AS p ON p.[Sample_ID] = t.[Sample_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabAnalysis_ReviewedByPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabAnalysis] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[ReviewedByPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabAnalysis_Laboratory_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabAnalysis] AS t JOIN [dbo].[Laboratory] AS p ON p.[Laboratory_ID] = t.[Laboratory_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabAnalysis_Equipment_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabAnalysis] AS t JOIN [dbo].[Equipment] AS p ON p.[Equipment_ID] = t.[Equipment_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabAnalysis_AnalystPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabAnalysis] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[AnalystPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabExperiment_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabExperiment] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabExperiment_CreatedByPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabExperiment] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[CreatedByPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabExperiment_LabPanel_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabExperiment] AS t JOIN [dbo].[LabPanel] AS p ON p.[LabPanel_ID] = t.[LabPanel_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabExperiment_Event_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabExperiment] AS t JOIN [dbo].[Event] AS p ON p.[Event_ID] = t.[Event_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabPanel_CreatedByPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabPanel] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[CreatedByPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabPanel_DefaultSampleEquipment_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabPanel] AS t JOIN [dbo].[Equipment] AS p ON p.[Equipment_ID] = t.[DefaultSampleEquipment_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabPanelSeries_LabPanel_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabPanelSeries] AS t JOIN [dbo].[LabPanel] AS p ON p.[LabPanel_ID] = t.[LabPanel_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_LabPanelSeries_AnalysisSeries_ID' AS [key], COUNT(*) AS n FROM [dbo].[LabPanelSeries] AS t JOIN [dbo].[AnalysisSeries] AS p ON p.[Stream_ID] = t.[AnalysisSeries_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Laboratory_Site_ID' AS [key], COUNT(*) AS n FROM [dbo].[Laboratory] AS t JOIN [dbo].[Site] AS p ON p.[Site_ID] = t.[Site_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Observation_Channel_ID' AS [key], COUNT(*) AS n FROM [dbo].[Observation] AS t JOIN [dbo].[Channel] AS p ON p.[Stream_ID] = t.[Channel_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Observation_LabAnalysis_ID' AS [key], COUNT(*) AS n FROM [dbo].[Observation] AS t JOIN [dbo].[LabAnalysis] AS p ON p.[LabAnalysis_ID] = t.[LabAnalysis_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ProcessUnit_Site_ID' AS [key], COUNT(*) AS n FROM [dbo].[ProcessUnit] AS t JOIN [dbo].[Site] AS p ON p.[Site_ID] = t.[Site_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ProcessUnit_Parent_ID' AS [key], COUNT(*) AS n FROM [dbo].[ProcessUnit] AS t JOIN [dbo].[ProcessUnit] AS p ON p.[ProcessUnit_ID] = t.[Parent_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ProcessingLineage_ProcessingStep_ID' AS [key], COUNT(*) AS n FROM [dbo].[ProcessingLineage] AS t JOIN [dbo].[ProcessingStep] AS p ON p.[ProcessingStep_ID] = t.[ProcessingStep_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ProcessingLineage_Stream_ID' AS [key], COUNT(*) AS n FROM [dbo].[ProcessingLineage] AS t JOIN [dbo].[Stream] AS p ON p.[Stream_ID] = t.[Stream_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ProcessingStep_ExecutedByPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[ProcessingStep] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[ExecutedByPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_ProcessingStep_Dataset_ID' AS [key], COUNT(*) AS n FROM [dbo].[ProcessingStep] AS t JOIN [dbo].[Dataset] AS p ON p.[Dataset_ID] = t.[Dataset_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Sample_ParentSample_ID' AS [key], COUNT(*) AS n FROM [dbo].[Sample] AS t JOIN [dbo].[Sample] AS p ON p.[Sample_ID] = t.[ParentSample_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Sample_SamplingPoint_ID' AS [key], COUNT(*) AS n FROM [dbo].[Sample] AS t JOIN [dbo].[SamplingPoint] AS p ON p.[SamplingPoint_ID] = t.[SamplingPoint_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Sample_SampledByPerson_ID' AS [key], COUNT(*) AS n FROM [dbo].[Sample] AS t JOIN [dbo].[Person] AS p ON p.[Person_ID] = t.[SampledByPerson_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Sample_Campaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[Sample] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[Campaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Sample_SampleEquipment_ID' AS [key], COUNT(*) AS n FROM [dbo].[Sample] AS t JOIN [dbo].[Equipment] AS p ON p.[Equipment_ID] = t.[SampleEquipment_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_SamplingPoint_Site_ID' AS [key], COUNT(*) AS n FROM [dbo].[SamplingPoint] AS t JOIN [dbo].[Site] AS p ON p.[Site_ID] = t.[Site_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_SamplingPoint_ProcessUnit_ID' AS [key], COUNT(*) AS n FROM [dbo].[SamplingPoint] AS t JOIN [dbo].[ProcessUnit] AS p ON p.[ProcessUnit_ID] = t.[ProcessUnit_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_SamplingPoint_CreatedByCampaign_ID' AS [key], COUNT(*) AS n FROM [dbo].[SamplingPoint] AS t JOIN [dbo].[Campaign] AS p ON p.[Campaign_ID] = t.[CreatedByCampaign_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_SignalInterface_DataAcquisitionSystem_ID' AS [key], COUNT(*) AS n FROM [dbo].[SignalInterface] AS t JOIN [dbo].[DataAcquisitionSystem] AS p ON p.[DataAcquisitionSystem_ID] = t.[DataAcquisitionSystem_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_SignalInterfacePort_SignalInterface_ID' AS [key], COUNT(*) AS n FROM [dbo].[SignalInterfacePort] AS t JOIN [dbo].[SignalInterface] AS p ON p.[SignalInterface_ID] = t.[SignalInterface_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Site_Watershed_ID' AS [key], COUNT(*) AS n FROM [dbo].[Site] AS t JOIN [dbo].[Watershed] AS p ON p.[Watershed_ID] = t.[Watershed_ID] WHERE p.[OrgId] <> t.[OrgId]
        UNION ALL SELECT N'FK_Watershed_ParentWatershed_ID' AS [key], COUNT(*) AS n FROM [dbo].[Watershed] AS t JOIN [dbo].[Watershed] AS p ON p.[Watershed_ID] = t.[ParentWatershed_ID] WHERE p.[OrgId] <> t.[OrgId]
    ) AS c WHERE n > 0
);
IF @crossing IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'References to another organization''s rows: ' + @crossing
        + N'. Point each row at its own organization''s rows, then migrate again.', 2048);
    THROW 51000, @message, 1;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [FK_AnalysisSeries_Stream_ID];
ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [FK_AnalysisSeries_SamplingPoint_ID];
ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [FK_AnalysisSeries_Laboratory_ID];
ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [FK_AnalysisSeries_Campaign_ID];
ALTER TABLE [dbo].[AnalysisSeriesAxis] DROP CONSTRAINT [FK_AnalysisSeriesAxis_AnalysisSeries_ID];
ALTER TABLE [dbo].[AnalysisSeriesAxis] DROP CONSTRAINT [FK_AnalysisSeriesAxis_ValueBinningAxis_ID];
ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [FK_Annotation_Stream_ID];
ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [FK_Annotation_AuthorPerson_ID];
ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [FK_Annotation_Campaign_ID];
ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [FK_Annotation_Event_ID];
ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [FK_Annotation_Observation_ID];
ALTER TABLE [dbo].[CalibrationCurve] DROP CONSTRAINT [FK_CalibrationCurve_Event_ID];
ALTER TABLE [dbo].[CalibrationCurve] DROP CONSTRAINT [FK_CalibrationCurve_Channel_ID];
ALTER TABLE [dbo].[CalibrationCurveCoefficient] DROP CONSTRAINT [FK_CalibrationCurveCoefficient_CalibrationCurve_ID];
ALTER TABLE [dbo].[CalibrationReading] DROP CONSTRAINT [FK_CalibrationReading_Event_ID];
ALTER TABLE [dbo].[CalibrationReading] DROP CONSTRAINT [FK_CalibrationReading_Channel_ID];
ALTER TABLE [dbo].[CalibrationReading] DROP CONSTRAINT [FK_CalibrationReading_ReferenceObservation_ID];
ALTER TABLE [dbo].[Campaign] DROP CONSTRAINT [FK_Campaign_ResponsiblePerson_ID];
ALTER TABLE [dbo].[CampaignChannel] DROP CONSTRAINT [FK_CampaignChannel_Campaign_ID];
ALTER TABLE [dbo].[CampaignChannel] DROP CONSTRAINT [FK_CampaignChannel_Channel_ID];
ALTER TABLE [dbo].[CampaignEquipment] DROP CONSTRAINT [FK_CampaignEquipment_Campaign_ID];
ALTER TABLE [dbo].[CampaignEquipment] DROP CONSTRAINT [FK_CampaignEquipment_Equipment_ID];
ALTER TABLE [dbo].[CampaignMembership] DROP CONSTRAINT [FK_CampaignMembership_Campaign_ID];
ALTER TABLE [dbo].[CampaignSamplingLocation] DROP CONSTRAINT [FK_CampaignSamplingLocation_Campaign_ID];
ALTER TABLE [dbo].[CampaignSamplingLocation] DROP CONSTRAINT [FK_CampaignSamplingLocation_SamplingPoint_ID];
ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [FK_Channel_Stream_ID];
ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [FK_Channel_SignalInterface_ID];
ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [FK_Channel_ProducedByStep_ID];
ALTER TABLE [dbo].[ChannelAxis] DROP CONSTRAINT [FK_ChannelAxis_Channel_ID];
ALTER TABLE [dbo].[ChannelAxis] DROP CONSTRAINT [FK_ChannelAxis_ValueBinningAxis_ID];
ALTER TABLE [dbo].[ChannelPortHistory] DROP CONSTRAINT [FK_ChannelPortHistory_Channel_ID];
ALTER TABLE [dbo].[ChannelPortHistory] DROP CONSTRAINT [FK_ChannelPortHistory_SignalInterfacePort_ID];
ALTER TABLE [dbo].[ChannelTrait] DROP CONSTRAINT [FK_ChannelTrait_Stream_ID];
ALTER TABLE [dbo].[ControlLoop] DROP CONSTRAINT [FK_ControlLoop_FallbackControlLoop_ID];
ALTER TABLE [dbo].[ControlLoopApplication] DROP CONSTRAINT [FK_ControlLoopApplication_ControlLoop_ID];
ALTER TABLE [dbo].[ControlLoopApplication] DROP CONSTRAINT [FK_ControlLoopApplication_AppliedByPerson_ID];
ALTER TABLE [dbo].[ControlLoopPort] DROP CONSTRAINT [FK_ControlLoopPort_ControlLoop_ID];
ALTER TABLE [dbo].[ControlLoopPort] DROP CONSTRAINT [FK_ControlLoopPort_Stream_ID];
ALTER TABLE [dbo].[DASLocationHistory] DROP CONSTRAINT [FK_DASLocationHistory_DataAcquisitionSystem_ID];
ALTER TABLE [dbo].[DASLocationHistory] DROP CONSTRAINT [FK_DASLocationHistory_Site_ID];
ALTER TABLE [dbo].[DASLocationHistory] DROP CONSTRAINT [FK_DASLocationHistory_Campaign_ID];
ALTER TABLE [dbo].[DataAcquisitionSystem] DROP CONSTRAINT [FK_DataAcquisitionSystem_ParentSystem_ID];
ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [FK_Dataset_CreatedByPerson_ID];
ALTER TABLE [dbo].[DatasetChannel] DROP CONSTRAINT [FK_DatasetChannel_Dataset_ID];
ALTER TABLE [dbo].[DatasetChannel] DROP CONSTRAINT [FK_DatasetChannel_Channel_ID];
ALTER TABLE [dbo].[DatasetShare] DROP CONSTRAINT [FK_DatasetShare_Dataset_ID];
ALTER TABLE [dbo].[EquipmentLocationHistory] DROP CONSTRAINT [FK_EquipmentLocationHistory_Equipment_ID];
ALTER TABLE [dbo].[EquipmentLocationHistory] DROP CONSTRAINT [FK_EquipmentLocationHistory_SamplingPoint_ID];
ALTER TABLE [dbo].[EquipmentLocationHistory] DROP CONSTRAINT [FK_EquipmentLocationHistory_Campaign_ID];
ALTER TABLE [dbo].[EquipmentWiringHistory] DROP CONSTRAINT [FK_EquipmentWiringHistory_Equipment_ID];
ALTER TABLE [dbo].[EquipmentWiringHistory] DROP CONSTRAINT [FK_EquipmentWiringHistory_SignalInterface_ID];
ALTER TABLE [dbo].[EquipmentWiringHistory] DROP CONSTRAINT [FK_EquipmentWiringHistory_SignalInterfacePort_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_Channel_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_Equipment_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_SignalInterface_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_DataAcquisitionSystem_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_SamplingPoint_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_ProcessUnit_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_Site_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_Campaign_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_PerformedByPerson_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_RecordedByPerson_ID];
ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [FK_LabAnalysis_LabExperiment_ID];
ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [FK_LabAnalysis_AnalysisSeries_ID];
ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [FK_LabAnalysis_Sample_ID];
ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [FK_LabAnalysis_ReviewedByPerson_ID];
ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [FK_LabAnalysis_Laboratory_ID];
ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [FK_LabAnalysis_Equipment_ID];
ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [FK_LabAnalysis_AnalystPerson_ID];
ALTER TABLE [dbo].[LabExperiment] DROP CONSTRAINT [FK_LabExperiment_Campaign_ID];
ALTER TABLE [dbo].[LabExperiment] DROP CONSTRAINT [FK_LabExperiment_CreatedByPerson_ID];
ALTER TABLE [dbo].[LabExperiment] DROP CONSTRAINT [FK_LabExperiment_LabPanel_ID];
ALTER TABLE [dbo].[LabExperiment] DROP CONSTRAINT [FK_LabExperiment_Event_ID];
ALTER TABLE [dbo].[LabPanel] DROP CONSTRAINT [FK_LabPanel_CreatedByPerson_ID];
ALTER TABLE [dbo].[LabPanel] DROP CONSTRAINT [FK_LabPanel_DefaultSampleEquipment_ID];
ALTER TABLE [dbo].[LabPanelSeries] DROP CONSTRAINT [FK_LabPanelSeries_LabPanel_ID];
ALTER TABLE [dbo].[LabPanelSeries] DROP CONSTRAINT [FK_LabPanelSeries_AnalysisSeries_ID];
ALTER TABLE [dbo].[Laboratory] DROP CONSTRAINT [FK_Laboratory_Site_ID];
ALTER TABLE [dbo].[Observation] DROP CONSTRAINT [FK_Observation_Channel_ID];
ALTER TABLE [dbo].[Observation] DROP CONSTRAINT [FK_Observation_LabAnalysis_ID];
ALTER TABLE [dbo].[ProcessUnit] DROP CONSTRAINT [FK_ProcessUnit_Site_ID];
ALTER TABLE [dbo].[ProcessUnit] DROP CONSTRAINT [FK_ProcessUnit_Parent_ID];
ALTER TABLE [dbo].[ProcessingLineage] DROP CONSTRAINT [FK_ProcessingLineage_ProcessingStep_ID];
ALTER TABLE [dbo].[ProcessingLineage] DROP CONSTRAINT [FK_ProcessingLineage_Stream_ID];
ALTER TABLE [dbo].[ProcessingStep] DROP CONSTRAINT [FK_ProcessingStep_ExecutedByPerson_ID];
ALTER TABLE [dbo].[ProcessingStep] DROP CONSTRAINT [FK_ProcessingStep_Dataset_ID];
ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [FK_Sample_ParentSample_ID];
ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [FK_Sample_SamplingPoint_ID];
ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [FK_Sample_SampledByPerson_ID];
ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [FK_Sample_Campaign_ID];
ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [FK_Sample_SampleEquipment_ID];
ALTER TABLE [dbo].[SamplingPoint] DROP CONSTRAINT [FK_SamplingPoint_Site_ID];
ALTER TABLE [dbo].[SamplingPoint] DROP CONSTRAINT [FK_SamplingPoint_ProcessUnit_ID];
ALTER TABLE [dbo].[SamplingPoint] DROP CONSTRAINT [FK_SamplingPoint_CreatedByCampaign_ID];
ALTER TABLE [dbo].[SignalInterface] DROP CONSTRAINT [FK_SignalInterface_DataAcquisitionSystem_ID];
ALTER TABLE [dbo].[SignalInterfacePort] DROP CONSTRAINT [FK_SignalInterfacePort_SignalInterface_ID];
ALTER TABLE [dbo].[Site] DROP CONSTRAINT [FK_Site_Watershed_ID];
ALTER TABLE [dbo].[Watershed] DROP CONSTRAINT [FK_Watershed_ParentWatershed_ID];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [UQ_AnalysisSeries_Org] UNIQUE ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [UQ_CalibrationCurve_Org] UNIQUE ([OrgId], [CalibrationCurve_ID]);
ALTER TABLE [dbo].[Campaign] ADD CONSTRAINT [UQ_Campaign_Org] UNIQUE ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [UQ_Channel_Org] UNIQUE ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[ControlLoop] ADD CONSTRAINT [UQ_ControlLoop_Org] UNIQUE ([OrgId], [ControlLoop_ID]);
ALTER TABLE [dbo].[DataAcquisitionSystem] ADD CONSTRAINT [UQ_DataAcquisitionSystem_Org] UNIQUE ([OrgId], [DataAcquisitionSystem_ID]);
ALTER TABLE [dbo].[Dataset] ADD CONSTRAINT [UQ_Dataset_Org] UNIQUE ([OrgId], [Dataset_ID]);
ALTER TABLE [dbo].[Equipment] ADD CONSTRAINT [UQ_Equipment_Org] UNIQUE ([OrgId], [Equipment_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [UQ_Event_Org] UNIQUE ([OrgId], [Event_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [UQ_LabAnalysis_Org] UNIQUE ([OrgId], [LabAnalysis_ID]);
ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [UQ_LabExperiment_Org] UNIQUE ([OrgId], [LabExperiment_ID]);
ALTER TABLE [dbo].[LabPanel] ADD CONSTRAINT [UQ_LabPanel_Org] UNIQUE ([OrgId], [LabPanel_ID]);
ALTER TABLE [dbo].[Laboratory] ADD CONSTRAINT [UQ_Laboratory_Org] UNIQUE ([OrgId], [Laboratory_ID]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [UQ_Observation_Org] UNIQUE ([OrgId], [Observation_ID]);
ALTER TABLE [dbo].[ProcessUnit] ADD CONSTRAINT [UQ_ProcessUnit_Org] UNIQUE ([OrgId], [ProcessUnit_ID]);
ALTER TABLE [dbo].[ProcessingStep] ADD CONSTRAINT [UQ_ProcessingStep_Org] UNIQUE ([OrgId], [ProcessingStep_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [UQ_Sample_Org] UNIQUE ([OrgId], [Sample_ID]);
ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [UQ_SamplingPoint_Org] UNIQUE ([OrgId], [SamplingPoint_ID]);
ALTER TABLE [dbo].[SignalInterface] ADD CONSTRAINT [UQ_SignalInterface_Org] UNIQUE ([OrgId], [SignalInterface_ID]);
ALTER TABLE [dbo].[SignalInterfacePort] ADD CONSTRAINT [UQ_SignalInterfacePort_Org] UNIQUE ([OrgId], [SignalInterfacePort_ID]);
ALTER TABLE [dbo].[Site] ADD CONSTRAINT [UQ_Site_Org] UNIQUE ([OrgId], [Site_ID]);
ALTER TABLE [dbo].[Stream] ADD CONSTRAINT [UQ_Stream_Org] UNIQUE ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[ValueBinningAxis] ADD CONSTRAINT [UQ_ValueBinningAxis_Org] UNIQUE ([OrgId], [ValueBinningAxis_ID]);
ALTER TABLE [dbo].[Watershed] ADD CONSTRAINT [UQ_Watershed_Org] UNIQUE ([OrgId], [Watershed_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_Stream_ID] FOREIGN KEY ([OrgId], [Stream_ID]) REFERENCES [dbo].[Stream] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_SamplingPoint_ID] FOREIGN KEY ([OrgId], [SamplingPoint_ID]) REFERENCES [dbo].[SamplingPoint] ([OrgId], [SamplingPoint_ID]);
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_Laboratory_ID] FOREIGN KEY ([OrgId], [Laboratory_ID]) REFERENCES [dbo].[Laboratory] ([OrgId], [Laboratory_ID]);
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[AnalysisSeriesAxis] ADD CONSTRAINT [FK_AnalysisSeriesAxis_AnalysisSeries_ID] FOREIGN KEY ([OrgId], [AnalysisSeries_ID]) REFERENCES [dbo].[AnalysisSeries] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[AnalysisSeriesAxis] ADD CONSTRAINT [FK_AnalysisSeriesAxis_ValueBinningAxis_ID] FOREIGN KEY ([OrgId], [ValueBinningAxis_ID]) REFERENCES [dbo].[ValueBinningAxis] ([OrgId], [ValueBinningAxis_ID]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_Stream_ID] FOREIGN KEY ([OrgId], [Stream_ID]) REFERENCES [dbo].[Stream] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_AuthorPerson_ID] FOREIGN KEY ([AuthorPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_Event_ID] FOREIGN KEY ([OrgId], [Event_ID]) REFERENCES [dbo].[Event] ([OrgId], [Event_ID]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_Observation_ID] FOREIGN KEY ([OrgId], [Observation_ID]) REFERENCES [dbo].[Observation] ([OrgId], [Observation_ID]);
ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_Event_ID] FOREIGN KEY ([OrgId], [Event_ID]) REFERENCES [dbo].[Event] ([OrgId], [Event_ID]);
ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_Channel_ID] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[CalibrationCurveCoefficient] ADD CONSTRAINT [FK_CalibrationCurveCoefficient_CalibrationCurve_ID] FOREIGN KEY ([OrgId], [CalibrationCurve_ID]) REFERENCES [dbo].[CalibrationCurve] ([OrgId], [CalibrationCurve_ID]);
ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_Event_ID] FOREIGN KEY ([OrgId], [Event_ID]) REFERENCES [dbo].[Event] ([OrgId], [Event_ID]);
ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_Channel_ID] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_ReferenceObservation_ID] FOREIGN KEY ([OrgId], [ReferenceObservation_ID]) REFERENCES [dbo].[Observation] ([OrgId], [Observation_ID]);
ALTER TABLE [dbo].[Campaign] ADD CONSTRAINT [FK_Campaign_ResponsiblePerson_ID] FOREIGN KEY ([ResponsiblePerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[CampaignChannel] ADD CONSTRAINT [FK_CampaignChannel_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[CampaignChannel] ADD CONSTRAINT [FK_CampaignChannel_Channel_ID] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[CampaignEquipment] ADD CONSTRAINT [FK_CampaignEquipment_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[CampaignEquipment] ADD CONSTRAINT [FK_CampaignEquipment_Equipment_ID] FOREIGN KEY ([OrgId], [Equipment_ID]) REFERENCES [dbo].[Equipment] ([OrgId], [Equipment_ID]);
ALTER TABLE [dbo].[CampaignMembership] ADD CONSTRAINT [FK_CampaignMembership_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[CampaignSamplingLocation] ADD CONSTRAINT [FK_CampaignSamplingLocation_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[CampaignSamplingLocation] ADD CONSTRAINT [FK_CampaignSamplingLocation_SamplingPoint_ID] FOREIGN KEY ([OrgId], [SamplingPoint_ID]) REFERENCES [dbo].[SamplingPoint] ([OrgId], [SamplingPoint_ID]);
ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_Stream_ID] FOREIGN KEY ([OrgId], [Stream_ID]) REFERENCES [dbo].[Stream] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_SignalInterface_ID] FOREIGN KEY ([OrgId], [SignalInterface_ID]) REFERENCES [dbo].[SignalInterface] ([OrgId], [SignalInterface_ID]);
ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_ProducedByStep_ID] FOREIGN KEY ([OrgId], [ProducedByStep_ID]) REFERENCES [dbo].[ProcessingStep] ([OrgId], [ProcessingStep_ID]);
ALTER TABLE [dbo].[ChannelAxis] ADD CONSTRAINT [FK_ChannelAxis_Channel_ID] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[ChannelAxis] ADD CONSTRAINT [FK_ChannelAxis_ValueBinningAxis_ID] FOREIGN KEY ([OrgId], [ValueBinningAxis_ID]) REFERENCES [dbo].[ValueBinningAxis] ([OrgId], [ValueBinningAxis_ID]);
ALTER TABLE [dbo].[ChannelPortHistory] ADD CONSTRAINT [FK_ChannelPortHistory_Channel_ID] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[ChannelPortHistory] ADD CONSTRAINT [FK_ChannelPortHistory_SignalInterfacePort_ID] FOREIGN KEY ([OrgId], [SignalInterfacePort_ID]) REFERENCES [dbo].[SignalInterfacePort] ([OrgId], [SignalInterfacePort_ID]);
ALTER TABLE [dbo].[ChannelTrait] ADD CONSTRAINT [FK_ChannelTrait_Stream_ID] FOREIGN KEY ([OrgId], [Stream_ID]) REFERENCES [dbo].[Stream] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[ControlLoop] ADD CONSTRAINT [FK_ControlLoop_FallbackControlLoop_ID] FOREIGN KEY ([OrgId], [FallbackControlLoop_ID]) REFERENCES [dbo].[ControlLoop] ([OrgId], [ControlLoop_ID]);
ALTER TABLE [dbo].[ControlLoopApplication] ADD CONSTRAINT [FK_ControlLoopApplication_ControlLoop_ID] FOREIGN KEY ([OrgId], [ControlLoop_ID]) REFERENCES [dbo].[ControlLoop] ([OrgId], [ControlLoop_ID]);
ALTER TABLE [dbo].[ControlLoopApplication] ADD CONSTRAINT [FK_ControlLoopApplication_AppliedByPerson_ID] FOREIGN KEY ([AppliedByPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[ControlLoopPort] ADD CONSTRAINT [FK_ControlLoopPort_ControlLoop_ID] FOREIGN KEY ([OrgId], [ControlLoop_ID]) REFERENCES [dbo].[ControlLoop] ([OrgId], [ControlLoop_ID]);
ALTER TABLE [dbo].[ControlLoopPort] ADD CONSTRAINT [FK_ControlLoopPort_Stream_ID] FOREIGN KEY ([OrgId], [Stream_ID]) REFERENCES [dbo].[Stream] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[DASLocationHistory] ADD CONSTRAINT [FK_DASLocationHistory_DataAcquisitionSystem_ID] FOREIGN KEY ([OrgId], [DataAcquisitionSystem_ID]) REFERENCES [dbo].[DataAcquisitionSystem] ([OrgId], [DataAcquisitionSystem_ID]);
ALTER TABLE [dbo].[DASLocationHistory] ADD CONSTRAINT [FK_DASLocationHistory_Site_ID] FOREIGN KEY ([OrgId], [Site_ID]) REFERENCES [dbo].[Site] ([OrgId], [Site_ID]);
ALTER TABLE [dbo].[DASLocationHistory] ADD CONSTRAINT [FK_DASLocationHistory_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[DataAcquisitionSystem] ADD CONSTRAINT [FK_DataAcquisitionSystem_ParentSystem_ID] FOREIGN KEY ([OrgId], [ParentSystem_ID]) REFERENCES [dbo].[DataAcquisitionSystem] ([OrgId], [DataAcquisitionSystem_ID]);
ALTER TABLE [dbo].[Dataset] ADD CONSTRAINT [FK_Dataset_CreatedByPerson_ID] FOREIGN KEY ([CreatedByPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[DatasetChannel] ADD CONSTRAINT [FK_DatasetChannel_Dataset_ID] FOREIGN KEY ([OrgId], [Dataset_ID]) REFERENCES [dbo].[Dataset] ([OrgId], [Dataset_ID]);
ALTER TABLE [dbo].[DatasetChannel] ADD CONSTRAINT [FK_DatasetChannel_Channel_ID] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[DatasetShare] ADD CONSTRAINT [FK_DatasetShare_Dataset_ID] FOREIGN KEY ([OrgId], [Dataset_ID]) REFERENCES [dbo].[Dataset] ([OrgId], [Dataset_ID]);
ALTER TABLE [dbo].[EquipmentLocationHistory] ADD CONSTRAINT [FK_EquipmentLocationHistory_Equipment_ID] FOREIGN KEY ([OrgId], [Equipment_ID]) REFERENCES [dbo].[Equipment] ([OrgId], [Equipment_ID]);
ALTER TABLE [dbo].[EquipmentLocationHistory] ADD CONSTRAINT [FK_EquipmentLocationHistory_SamplingPoint_ID] FOREIGN KEY ([OrgId], [SamplingPoint_ID]) REFERENCES [dbo].[SamplingPoint] ([OrgId], [SamplingPoint_ID]);
ALTER TABLE [dbo].[EquipmentLocationHistory] ADD CONSTRAINT [FK_EquipmentLocationHistory_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[EquipmentWiringHistory] ADD CONSTRAINT [FK_EquipmentWiringHistory_Equipment_ID] FOREIGN KEY ([OrgId], [Equipment_ID]) REFERENCES [dbo].[Equipment] ([OrgId], [Equipment_ID]);
ALTER TABLE [dbo].[EquipmentWiringHistory] ADD CONSTRAINT [FK_EquipmentWiringHistory_SignalInterface_ID] FOREIGN KEY ([OrgId], [SignalInterface_ID]) REFERENCES [dbo].[SignalInterface] ([OrgId], [SignalInterface_ID]);
ALTER TABLE [dbo].[EquipmentWiringHistory] ADD CONSTRAINT [FK_EquipmentWiringHistory_SignalInterfacePort_ID] FOREIGN KEY ([OrgId], [SignalInterfacePort_ID]) REFERENCES [dbo].[SignalInterfacePort] ([OrgId], [SignalInterfacePort_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_Channel_ID] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_Equipment_ID] FOREIGN KEY ([OrgId], [Equipment_ID]) REFERENCES [dbo].[Equipment] ([OrgId], [Equipment_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_SignalInterface_ID] FOREIGN KEY ([OrgId], [SignalInterface_ID]) REFERENCES [dbo].[SignalInterface] ([OrgId], [SignalInterface_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_DataAcquisitionSystem_ID] FOREIGN KEY ([OrgId], [DataAcquisitionSystem_ID]) REFERENCES [dbo].[DataAcquisitionSystem] ([OrgId], [DataAcquisitionSystem_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_SamplingPoint_ID] FOREIGN KEY ([OrgId], [SamplingPoint_ID]) REFERENCES [dbo].[SamplingPoint] ([OrgId], [SamplingPoint_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_ProcessUnit_ID] FOREIGN KEY ([OrgId], [ProcessUnit_ID]) REFERENCES [dbo].[ProcessUnit] ([OrgId], [ProcessUnit_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_Site_ID] FOREIGN KEY ([OrgId], [Site_ID]) REFERENCES [dbo].[Site] ([OrgId], [Site_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_PerformedByPerson_ID] FOREIGN KEY ([PerformedByPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_RecordedByPerson_ID] FOREIGN KEY ([RecordedByPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_LabExperiment_ID] FOREIGN KEY ([OrgId], [LabExperiment_ID]) REFERENCES [dbo].[LabExperiment] ([OrgId], [LabExperiment_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_AnalysisSeries_ID] FOREIGN KEY ([OrgId], [AnalysisSeries_ID]) REFERENCES [dbo].[AnalysisSeries] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_Sample_ID] FOREIGN KEY ([OrgId], [Sample_ID]) REFERENCES [dbo].[Sample] ([OrgId], [Sample_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_ReviewedByPerson_ID] FOREIGN KEY ([ReviewedByPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_Laboratory_ID] FOREIGN KEY ([OrgId], [Laboratory_ID]) REFERENCES [dbo].[Laboratory] ([OrgId], [Laboratory_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_Equipment_ID] FOREIGN KEY ([OrgId], [Equipment_ID]) REFERENCES [dbo].[Equipment] ([OrgId], [Equipment_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_AnalystPerson_ID] FOREIGN KEY ([AnalystPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [FK_LabExperiment_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [FK_LabExperiment_CreatedByPerson_ID] FOREIGN KEY ([CreatedByPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [FK_LabExperiment_LabPanel_ID] FOREIGN KEY ([OrgId], [LabPanel_ID]) REFERENCES [dbo].[LabPanel] ([OrgId], [LabPanel_ID]);
ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [FK_LabExperiment_Event_ID] FOREIGN KEY ([OrgId], [Event_ID]) REFERENCES [dbo].[Event] ([OrgId], [Event_ID]);
ALTER TABLE [dbo].[LabPanel] ADD CONSTRAINT [FK_LabPanel_CreatedByPerson_ID] FOREIGN KEY ([CreatedByPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[LabPanel] ADD CONSTRAINT [FK_LabPanel_DefaultSampleEquipment_ID] FOREIGN KEY ([OrgId], [DefaultSampleEquipment_ID]) REFERENCES [dbo].[Equipment] ([OrgId], [Equipment_ID]);
ALTER TABLE [dbo].[LabPanelSeries] ADD CONSTRAINT [FK_LabPanelSeries_LabPanel_ID] FOREIGN KEY ([OrgId], [LabPanel_ID]) REFERENCES [dbo].[LabPanel] ([OrgId], [LabPanel_ID]);
ALTER TABLE [dbo].[LabPanelSeries] ADD CONSTRAINT [FK_LabPanelSeries_AnalysisSeries_ID] FOREIGN KEY ([OrgId], [AnalysisSeries_ID]) REFERENCES [dbo].[AnalysisSeries] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[Laboratory] ADD CONSTRAINT [FK_Laboratory_Site_ID] FOREIGN KEY ([OrgId], [Site_ID]) REFERENCES [dbo].[Site] ([OrgId], [Site_ID]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [FK_Observation_Channel_ID] FOREIGN KEY ([OrgId], [Channel_ID]) REFERENCES [dbo].[Channel] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [FK_Observation_LabAnalysis_ID] FOREIGN KEY ([OrgId], [LabAnalysis_ID]) REFERENCES [dbo].[LabAnalysis] ([OrgId], [LabAnalysis_ID]);
ALTER TABLE [dbo].[ProcessUnit] ADD CONSTRAINT [FK_ProcessUnit_Site_ID] FOREIGN KEY ([OrgId], [Site_ID]) REFERENCES [dbo].[Site] ([OrgId], [Site_ID]);
ALTER TABLE [dbo].[ProcessUnit] ADD CONSTRAINT [FK_ProcessUnit_Parent_ID] FOREIGN KEY ([OrgId], [Parent_ID]) REFERENCES [dbo].[ProcessUnit] ([OrgId], [ProcessUnit_ID]);
ALTER TABLE [dbo].[ProcessingLineage] ADD CONSTRAINT [FK_ProcessingLineage_ProcessingStep_ID] FOREIGN KEY ([OrgId], [ProcessingStep_ID]) REFERENCES [dbo].[ProcessingStep] ([OrgId], [ProcessingStep_ID]);
ALTER TABLE [dbo].[ProcessingLineage] ADD CONSTRAINT [FK_ProcessingLineage_Stream_ID] FOREIGN KEY ([OrgId], [Stream_ID]) REFERENCES [dbo].[Stream] ([OrgId], [Stream_ID]);
ALTER TABLE [dbo].[ProcessingStep] ADD CONSTRAINT [FK_ProcessingStep_ExecutedByPerson_ID] FOREIGN KEY ([ExecutedByPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[ProcessingStep] ADD CONSTRAINT [FK_ProcessingStep_Dataset_ID] FOREIGN KEY ([OrgId], [Dataset_ID]) REFERENCES [dbo].[Dataset] ([OrgId], [Dataset_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_ParentSample_ID] FOREIGN KEY ([OrgId], [ParentSample_ID]) REFERENCES [dbo].[Sample] ([OrgId], [Sample_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_SamplingPoint_ID] FOREIGN KEY ([OrgId], [SamplingPoint_ID]) REFERENCES [dbo].[SamplingPoint] ([OrgId], [SamplingPoint_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_SampledByPerson_ID] FOREIGN KEY ([SampledByPerson_ID], [OrgId]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_Campaign_ID] FOREIGN KEY ([OrgId], [Campaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_SampleEquipment_ID] FOREIGN KEY ([OrgId], [SampleEquipment_ID]) REFERENCES [dbo].[Equipment] ([OrgId], [Equipment_ID]);
ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [FK_SamplingPoint_Site_ID] FOREIGN KEY ([OrgId], [Site_ID]) REFERENCES [dbo].[Site] ([OrgId], [Site_ID]);
ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [FK_SamplingPoint_ProcessUnit_ID] FOREIGN KEY ([OrgId], [ProcessUnit_ID]) REFERENCES [dbo].[ProcessUnit] ([OrgId], [ProcessUnit_ID]);
ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [FK_SamplingPoint_CreatedByCampaign_ID] FOREIGN KEY ([OrgId], [CreatedByCampaign_ID]) REFERENCES [dbo].[Campaign] ([OrgId], [Campaign_ID]);
ALTER TABLE [dbo].[SignalInterface] ADD CONSTRAINT [FK_SignalInterface_DataAcquisitionSystem_ID] FOREIGN KEY ([OrgId], [DataAcquisitionSystem_ID]) REFERENCES [dbo].[DataAcquisitionSystem] ([OrgId], [DataAcquisitionSystem_ID]);
ALTER TABLE [dbo].[SignalInterfacePort] ADD CONSTRAINT [FK_SignalInterfacePort_SignalInterface_ID] FOREIGN KEY ([OrgId], [SignalInterface_ID]) REFERENCES [dbo].[SignalInterface] ([OrgId], [SignalInterface_ID]);
ALTER TABLE [dbo].[Site] ADD CONSTRAINT [FK_Site_Watershed_ID] FOREIGN KEY ([OrgId], [Watershed_ID]) REFERENCES [dbo].[Watershed] ([OrgId], [Watershed_ID]);
ALTER TABLE [dbo].[Watershed] ADD CONSTRAINT [FK_Watershed_ParentWatershed_ID] FOREIGN KEY ([OrgId], [ParentWatershed_ID]) REFERENCES [dbo].[Watershed] ([OrgId], [Watershed_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Run' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    CREATE UNIQUE INDEX [UQ_ProcessingStep_Run] ON [dbo].[ProcessingStep] ([OrgId], [MethodName], [MethodParametersHash], [ExecutedDateTime]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_LabExperiment_Session' AND [object_id] = OBJECT_ID(N'dbo.LabExperiment'))
    CREATE UNIQUE INDEX [UQ_LabExperiment_Session] ON [dbo].[LabExperiment] ([OrgId], [Name], [ExperimentDateTime]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Laboratory_Name' AND [object_id] = OBJECT_ID(N'dbo.Laboratory'))
    CREATE UNIQUE INDEX [UQ_Laboratory_Name] ON [dbo].[Laboratory] ([OrgId], [Name]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Campaign_Name' AND [object_id] = OBJECT_ID(N'dbo.Campaign'))
    CREATE UNIQUE INDEX [UQ_Campaign_Name] ON [dbo].[Campaign] ([OrgId], [Name]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_LabPanel_Name' AND [object_id] = OBJECT_ID(N'dbo.LabPanel'))
    CREATE UNIQUE INDEX [UQ_LabPanel_Name] ON [dbo].[LabPanel] ([OrgId], [Name]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ValueBinningAxis_Name' AND [object_id] = OBJECT_ID(N'dbo.ValueBinningAxis'))
    CREATE UNIQUE INDEX [UQ_ValueBinningAxis_Name] ON [dbo].[ValueBinningAxis] ([OrgId], [Name]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_DataAcquisitionSystem_Name' AND [object_id] = OBJECT_ID(N'dbo.DataAcquisitionSystem'))
    CREATE UNIQUE INDEX [UQ_DataAcquisitionSystem_Name] ON [dbo].[DataAcquisitionSystem] ([OrgId], [Name]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_SamplingPoint_Name' AND [object_id] = OBJECT_ID(N'dbo.SamplingPoint'))
    CREATE UNIQUE INDEX [UQ_SamplingPoint_Name] ON [dbo].[SamplingPoint] ([Site_ID], [SamplingPoint]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Annotation_Identity' AND [object_id] = OBJECT_ID(N'dbo.Annotation'))
    CREATE UNIQUE INDEX [UQ_Annotation_Identity] ON [dbo].[Annotation] ([Stream_ID], [AnnotationKind_ID], [StartTime]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentWiringHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.EquipmentWiringHistory'))
    CREATE UNIQUE INDEX [UQ_EquipmentWiringHistory_Start] ON [dbo].[EquipmentWiringHistory] ([Equipment_ID], [ValidFrom]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentLocationHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.EquipmentLocationHistory'))
    CREATE UNIQUE INDEX [UQ_EquipmentLocationHistory_Start] ON [dbo].[EquipmentLocationHistory] ([Equipment_ID], [ValidFrom]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_DASLocationHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.DASLocationHistory'))
    CREATE UNIQUE INDEX [UQ_DASLocationHistory_Start] ON [dbo].[DASLocationHistory] ([DataAcquisitionSystem_ID], [ValidFrom]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ChannelPortHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.ChannelPortHistory'))
    CREATE UNIQUE INDEX [UQ_ChannelPortHistory_Start] ON [dbo].[ChannelPortHistory] ([Channel_ID], [ValidFrom]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER TRIGGER [dbo].[EX_ChannelPortHistory_NoOverlap] ON [dbo].[ChannelPortHistory]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS i JOIN [dbo].[ChannelPortHistory] AS t WITH (UPDLOCK, HOLDLOCK)
        ON t.[Channel_ID] = i.[Channel_ID] AND NOT (t.[ChannelPortHistory_ID] = i.[ChannelPortHistory_ID])
        WHERE (i.[ValidTo] IS NULL OR t.[ValidFrom] < i.[ValidTo]) AND (t.[ValidTo] IS NULL OR i.[ValidFrom] < t.[ValidTo]))
        THROW 51001, N'The rule "EX_ChannelPortHistory_NoOverlap" was broken: A channel has one port record at a time; its port periods do not overlap.', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER TRIGGER [dbo].[EX_DASLocationHistory_NoOverlap] ON [dbo].[DASLocationHistory]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS i JOIN [dbo].[DASLocationHistory] AS t WITH (UPDLOCK, HOLDLOCK)
        ON t.[DataAcquisitionSystem_ID] = i.[DataAcquisitionSystem_ID] AND NOT (t.[DASLocationHistory_ID] = i.[DASLocationHistory_ID])
        WHERE (i.[ValidTo] IS NULL OR t.[ValidFrom] < i.[ValidTo]) AND (t.[ValidTo] IS NULL OR i.[ValidFrom] < t.[ValidTo]))
        THROW 51001, N'The rule "EX_DASLocationHistory_NoOverlap" was broken: A data acquisition system is at one site at a time; its location periods do not overlap.', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER TRIGGER [dbo].[EX_EquipmentLocationHistory_NoOverlap] ON [dbo].[EquipmentLocationHistory]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS i JOIN [dbo].[EquipmentLocationHistory] AS t WITH (UPDLOCK, HOLDLOCK)
        ON t.[Equipment_ID] = i.[Equipment_ID] AND NOT (t.[EquipmentLocationHistory_ID] = i.[EquipmentLocationHistory_ID])
        WHERE (i.[ValidTo] IS NULL OR t.[ValidFrom] < i.[ValidTo]) AND (t.[ValidTo] IS NULL OR i.[ValidFrom] < t.[ValidTo]))
        THROW 51001, N'The rule "EX_EquipmentLocationHistory_NoOverlap" was broken: A piece of equipment is at one sampling point at a time; its location periods do not overlap.', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER TRIGGER [dbo].[EX_EquipmentWiringHistory_NoOverlap] ON [dbo].[EquipmentWiringHistory]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS i JOIN [dbo].[EquipmentWiringHistory] AS t WITH (UPDLOCK, HOLDLOCK)
        ON t.[Equipment_ID] = i.[Equipment_ID] AND NOT (t.[EquipmentWiringHistory_ID] = i.[EquipmentWiringHistory_ID])
        WHERE (i.[ValidTo] IS NULL OR t.[ValidFrom] < i.[ValidTo]) AND (t.[ValidTo] IS NULL OR i.[ValidFrom] < t.[ValidTo]))
        THROW 51001, N'The rule "EX_EquipmentWiringHistory_NoOverlap" was broken: A piece of equipment is wired to one interface at a time; its wiring periods do not overlap.', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Watershed_Name' AND [object_id] = OBJECT_ID(N'dbo.Watershed'))
    CREATE UNIQUE INDEX [UQ_Watershed_Name] ON [dbo].[Watershed] ([OrgId], [Name]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Procedures_Name' AND [object_id] = OBJECT_ID(N'dbo.Procedures'))
    CREATE UNIQUE INDEX [UQ_Procedures_Name] ON [dbo].[Procedures] ([OrgId], [ProcedureName]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Site_Name' AND [object_id] = OBJECT_ID(N'dbo.Site'))
    CREATE UNIQUE INDEX [UQ_Site_Name] ON [dbo].[Site] ([OrgId], [Name]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Equipment_Identifier' AND [object_id] = OBJECT_ID(N'dbo.Equipment'))
    CREATE UNIQUE INDEX [UQ_Equipment_Identifier] ON [dbo].[Equipment] ([OrgId], [Identifier]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentModel_Name' AND [object_id] = OBJECT_ID(N'dbo.EquipmentModel'))
    CREATE UNIQUE INDEX [UQ_EquipmentModel_Name] ON [dbo].[EquipmentModel] ([Manufacturer], [EquipmentModel]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_Laboratory_OrgId' AND [object_id] = OBJECT_ID(N'dbo.Laboratory'))
    CREATE INDEX [IX_Laboratory_OrgId] ON [dbo].[Laboratory] ([OrgId]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_ValueBinningAxis_OrgId' AND [object_id] = OBJECT_ID(N'dbo.ValueBinningAxis'))
    CREATE INDEX [IX_ValueBinningAxis_OrgId] ON [dbo].[ValueBinningAxis] ([OrgId]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_Watershed_OrgId' AND [object_id] = OBJECT_ID(N'dbo.Watershed'))
    CREATE INDEX [IX_Watershed_OrgId] ON [dbo].[Watershed] ([OrgId]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_Procedures_OrgId' AND [object_id] = OBJECT_ID(N'dbo.Procedures'))
    CREATE INDEX [IX_Procedures_OrgId] ON [dbo].[Procedures] ([OrgId]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_read_Procedures(@OrgId int)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR @OrgId IS NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_read_EquipmentModelHasProcedures(@OrgId int)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR @OrgId IS NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_write_EquipmentModelHasProcedures(@OrgId int, @Procedure_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
      AND (@Procedure_ID IS NULL OR EXISTS (SELECT 1 FROM dbo.[Procedures] AS r WHERE r.[Procedure_ID] = @Procedure_ID AND (r.[OrgId] IS NULL OR r.[OrgId] = @OrgId)));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_write_LabAnalysis(@OrgId int, @Procedure_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
      AND (@Procedure_ID IS NULL OR EXISTS (SELECT 1 FROM dbo.[Procedures] AS r WHERE r.[Procedure_ID] = @Procedure_ID AND (r.[OrgId] IS NULL OR r.[OrgId] = @OrgId)));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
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
IF @@TRANCOUNT = 0 SET NOEXEC ON;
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
IF @@TRANCOUNT = 0 SET NOEXEC ON;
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
    ADD FILTER PREDICATE rls.fn_read_EquipmentModelHasProcedures([OrgId]) ON dbo.[EquipmentModelHasProcedures],
    ADD BLOCK PREDICATE rls.fn_write_EquipmentModelHasProcedures([OrgId], [Procedure_ID]) ON dbo.[EquipmentModelHasProcedures] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_write_EquipmentModelHasProcedures([OrgId], [Procedure_ID]) ON dbo.[EquipmentModelHasProcedures] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentModelHasProcedures] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentModelHasProcedures] BEFORE DELETE,
    ALTER BLOCK PREDICATE rls.fn_write_LabAnalysis([OrgId], [Procedure_ID]) ON dbo.[LabAnalysis] AFTER INSERT,
    ALTER BLOCK PREDICATE rls.fn_write_LabAnalysis([OrgId], [Procedure_ID]) ON dbo.[LabAnalysis] AFTER UPDATE,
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
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- Rules spanning several rows: each view lists the rows that break one, and
-- triggers refuse a write that would put a row in it.
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
CREATE OR ALTER VIEW [dbo].[vw_BinnedValuesOffAxis] AS
SELECT
    b.[Observation_ID],
    b.[AxisRole],
    b.[ValueBin_ID],
    vb.[ValueBinningAxis_ID] AS [BinAxis_ID],
    COALESCE(ca.[ValueBinningAxis_ID], sa.[ValueBinningAxis_ID]) AS [DeclaredAxis_ID],
    o.[Channel_ID],
    o.[LabAnalysis_ID],
    la.[AnalysisSeries_ID]
FROM (
    SELECT [Observation_ID], 0 AS [AxisRole], [ValueBin_ID] FROM [dbo].[ValueVector]
    UNION ALL
    SELECT [Observation_ID], 0, [RowValueBin_ID] FROM [dbo].[ValueMatrix]
    UNION ALL
    SELECT [Observation_ID], 1, [ColValueBin_ID] FROM [dbo].[ValueMatrix]
) AS b
JOIN [dbo].[Observation] o ON o.[Observation_ID] = b.[Observation_ID]
LEFT JOIN [dbo].[ValueBin] vb ON vb.[ValueBin_ID] = b.[ValueBin_ID]
LEFT JOIN [dbo].[ChannelAxis] ca ON ca.[Channel_ID] = o.[Channel_ID] AND ca.[AxisRole] = b.[AxisRole]
LEFT JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = o.[LabAnalysis_ID]
LEFT JOIN [dbo].[AnalysisSeriesAxis] sa ON sa.[AnalysisSeries_ID] = la.[AnalysisSeries_ID] AND sa.[AxisRole] = b.[AxisRole]
WHERE vb.[ValueBinningAxis_ID] IS NULL
   OR COALESCE(ca.[ValueBinningAxis_ID], sa.[ValueBinningAxis_ID]) IS NULL
   OR vb.[ValueBinningAxis_ID] <> COALESCE(ca.[ValueBinningAxis_ID], sa.[ValueBinningAxis_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER VIEW [dbo].[vw_RedundantProcedureLinks] AS
SELECT
    l.[EquipmentModelHasProcedures_ID],
    l.[EquipmentModel_ID],
    l.[Procedure_ID],
    l.[OrgId]
FROM [dbo].[EquipmentModelHasProcedures] l
JOIN [dbo].[EquipmentModelHasProcedures] c
  ON c.[EquipmentModel_ID] = l.[EquipmentModel_ID]
 AND c.[Procedure_ID] = l.[Procedure_ID]
 AND c.[OrgId] IS NULL
WHERE l.[OrgId] IS NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- Row-level security filters every session, sysadmin included: switch the
-- policy off to check the values of every organization.
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @off_axis NVARCHAR(MAX) = (
    SELECT STRING_AGG(CAST([Observation_ID] AS NVARCHAR(MAX)), N', ') WITHIN GROUP (ORDER BY [Observation_ID])
    FROM (SELECT DISTINCT [Observation_ID] FROM [dbo].[vw_BinnedValuesOffAxis]) AS o
);
IF @off_axis IS NOT NULL
BEGIN
    DECLARE @message NVARCHAR(2048) = LEFT(
        N'Observations with binned values off the axis their stream or analysis series declares: ' + @off_axis
        + N'. Put each value on a bin of the declared axis, then migrate again.', 2048);
    THROW 51000, @message, 1;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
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
CREATE OR ALTER TRIGGER [dbo].[TR_ValueBin_BinnedValuesOffAxis] ON [dbo].[ValueBin]
AFTER UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[ValueBin_ID] = v.[ValueBin_ID]))
        OR EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[ValueBin_ID] = v.[ValueBin_ID]))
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
CREATE OR ALTER TRIGGER [dbo].[TR_LabAnalysis_BinnedValuesOffAxis] ON [dbo].[LabAnalysis]
AFTER UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[LabAnalysis_ID] = v.[LabAnalysis_ID]))
        OR EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[LabAnalysis_ID] = v.[LabAnalysis_ID]))
        THROW 51001, N'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
CREATE OR ALTER TRIGGER [dbo].[TR_ChannelAxis_BinnedValuesOffAxis] ON [dbo].[ChannelAxis]
AFTER UPDATE, DELETE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[Channel_ID] = v.[Channel_ID]))
        OR EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[Channel_ID] = v.[Channel_ID]))
        THROW 51001, N'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
CREATE OR ALTER TRIGGER [dbo].[TR_AnalysisSeriesAxis_BinnedValuesOffAxis] ON [dbo].[AnalysisSeriesAxis]
AFTER UPDATE, DELETE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[AnalysisSeries_ID] = v.[AnalysisSeries_ID]))
        OR EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_BinnedValuesOffAxis] AS v WITH (REPEATABLEREAD) WHERE c.[AnalysisSeries_ID] = v.[AnalysisSeries_ID]))
        THROW 51001, N'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
CREATE OR ALTER TRIGGER [dbo].[TR_EquipmentModelHasProcedures_RedundantProcedureLinks] ON [dbo].[EquipmentModelHasProcedures]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_RedundantProcedureLinks] AS v WITH (REPEATABLEREAD) WHERE c.[EquipmentModel_ID] = v.[EquipmentModel_ID] AND c.[Procedure_ID] = v.[Procedure_ID]))
        OR EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM [dbo].[vw_RedundantProcedureLinks] AS v WITH (REPEATABLEREAD) WHERE c.[EquipmentModel_ID] = v.[EquipmentModel_ID] AND c.[Procedure_ID] = v.[Procedure_ID]))
        THROW 51001, N'The rule "vw_RedundantProcedureLinks" was broken: This procedure is already linked to this equipment model for every organization.', 1;
END;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- The application connects as a database user in this role. The role reads
-- and writes rows but owns nothing, so it can neither alter a table nor turn
-- the security policy off.
IF DATABASE_PRINCIPAL_ID(N'dateaubase_app') IS NULL
    CREATE ROLE [dateaubase_app];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO
GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::[dbo] TO [dateaubase_app];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description])
VALUES (
    N'2.11.0',
    N'ProcessingStep FunctionInfo provenance columns and natural keys; UserAccount.TokenVersion; ValueImage digests and lab identity; UTF-8 MethodParametersHash; organization-owned laboratories, binning axes, watersheds, procedures and model-procedure links (procedures and links may be shared); references stay within one organization; the dateaubase_app role; ManualLocation moves to Equipment.'
);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
