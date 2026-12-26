-- Migration: v2.9.0 -> v2.10.0
-- Platform: mssql
-- Rollback: v2.9.0_to_v2.10.0_mssql_rollback.sql
--
-- Wave 1 consolidated schema migration:
--   1. PersonRole lookup table + Person.PersonRole_ID FK (ARC-05 / #96)
--   2. Parameter.ENVO_IRI -> Ontology_IRI + verified ontology IRIs (SCI-01 / #97)
--   3. Unit.yaml SI dimensions, Nm3/h, 1/3600 precision, AU QUDT_IRI (DAT-05 / #98)
--   4. Tenant-scoped OrgId leading column on 6 unique constraints/indexes (DAT-04 / #99)
--   5. Unify timestamp DEFAULT constraints to SYSUTCDATETIME() (DAT-08 / #100)
--   6. QualityCode FKs, interval/event CHECK constraints, TPT/ValueKind composite FKs (DAT-09 / #101)
--   7. Temporal pedigree and status views (DAT-03 / #102)

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.10.0')
BEGIN
    PRINT 'Already at v2.10.0; nothing to do.';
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

-- =============================================================================
-- 1. PersonRole lookup table and Person.PersonRole_ID FK (ARC-05 / #96)
-- =============================================================================

IF OBJECT_ID(N'dbo.PersonRole', N'U') IS NULL
BEGIN
    CREATE TABLE [dbo].[PersonRole] (
        [PersonRole_ID] INT IDENTITY(1,1) NOT NULL,
        [Name] NVARCHAR(100) NOT NULL,
        [Description] NVARCHAR(300),
        CONSTRAINT [PK_PersonRole] PRIMARY KEY ([PersonRole_ID])
    );
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM [dbo].[PersonRole])
BEGIN
    SET IDENTITY_INSERT [dbo].[PersonRole] ON;
    INSERT INTO [dbo].[PersonRole] ([PersonRole_ID], [Name], [Description]) VALUES (1, N'MSc', N'Master of Science student');
    INSERT INTO [dbo].[PersonRole] ([PersonRole_ID], [Name], [Description]) VALUES (2, N'Postdoc', N'Postdoctoral researcher');
    INSERT INTO [dbo].[PersonRole] ([PersonRole_ID], [Name], [Description]) VALUES (3, N'Intern', N'Student or visiting intern');
    INSERT INTO [dbo].[PersonRole] ([PersonRole_ID], [Name], [Description]) VALUES (4, N'PhD', N'Doctoral student or PhD candidate');
    INSERT INTO [dbo].[PersonRole] ([PersonRole_ID], [Name], [Description]) VALUES (5, N'Professor', N'Faculty professor or principal investigator');
    INSERT INTO [dbo].[PersonRole] ([PersonRole_ID], [Name], [Description]) VALUES (6, N'Research Professional', N'Research associate or research professional');
    INSERT INTO [dbo].[PersonRole] ([PersonRole_ID], [Name], [Description]) VALUES (7, N'Technician', N'Laboratory or field technician');
    INSERT INTO [dbo].[PersonRole] ([PersonRole_ID], [Name], [Description]) VALUES (8, N'Administrator', N'Administrative or facility staff member');
    INSERT INTO [dbo].[PersonRole] ([PersonRole_ID], [Name], [Description]) VALUES (9, N'Guest', N'External guest or visiting collaborator');
    SET IDENTITY_INSERT [dbo].[PersonRole] OFF;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Person', N'PersonRole_ID') IS NULL
    ALTER TABLE [dbo].[Person] ADD [PersonRole_ID] INT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.FK_Person_PersonRole_ID', N'F') IS NULL
    ALTER TABLE [dbo].[Person] ADD CONSTRAINT [FK_Person_PersonRole_ID] FOREIGN KEY ([PersonRole_ID]) REFERENCES [dbo].[PersonRole] ([PersonRole_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Person', N'Role') IS NOT NULL
BEGIN
    EXEC sp_executesql N'
        UPDATE p
        SET p.[PersonRole_ID] = pr.[PersonRole_ID]
        FROM [dbo].[Person] AS p
        JOIN [dbo].[PersonRole] AS pr
          ON LOWER(LTRIM(RTRIM(p.[Role]))) = LOWER(pr.[Name])
        WHERE p.[PersonRole_ID] IS NULL;
    ';
    ALTER TABLE [dbo].[Person] DROP COLUMN [Role];
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 2. Rename Parameter.ENVO_IRI -> Ontology_IRI & fix seeded IRIs (SCI-01 / #97)
-- =============================================================================

IF COL_LENGTH(N'dbo.Parameter', N'ENVO_IRI') IS NOT NULL
   AND COL_LENGTH(N'dbo.Parameter', N'Ontology_IRI') IS NULL
BEGIN
    EXEC sp_rename N'dbo.Parameter.ENVO_IRI', N'Ontology_IRI', N'COLUMN';
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Parameter', N'Ontology_IRI') IS NOT NULL
BEGIN
    EXEC sp_executesql N'
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 1 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001502'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 2 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01000632'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001842''
    WHERE [Parameter_ID] = 3 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_09200019'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_09200014''
    WHERE [Parameter_ID] = 4 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001501'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001757''
    WHERE [Parameter_ID] = 5 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_09200010'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_15379''
    WHERE [Parameter_ID] = 8 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001111'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 9 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001573'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_28938''
    WHERE [Parameter_ID] = 11 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_49786'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001574''
    WHERE [Parameter_ID] = 14 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001020'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001595''
    WHERE [Parameter_ID] = 15 AND [Ontology_IRI] IS NULL;
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_29103''
    WHERE [Parameter_ID] = 17 AND [Ontology_IRI] IS NULL;
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_16301''
    WHERE [Parameter_ID] = 19 AND [Ontology_IRI] IS NULL;
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001574''
    WHERE [Parameter_ID] = 21 AND [Ontology_IRI] IS NULL;
';
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 3. Fix Unit dimension vectors, QUDT IRI, and SI conversion factors (DAT-05 / #98)
-- =============================================================================

UPDATE [dbo].[Unit] SET [UnitVector] = N'-3,1,0,0,0,0,0' WHERE [Unit_ID] = 1 AND [Unit] = N'mg/L';
UPDATE [dbo].[Unit] SET [QUDT_IRI] = NULL WHERE [Unit_ID] = 10 AND [Unit] = N'AU';
UPDATE [dbo].[Unit] SET [SI_Multiplier] = 0.0002777777777777778 WHERE [Unit_ID] = 12 AND [Unit] = N'm³/h';
UPDATE [dbo].[Unit] SET [UnitVector] = NULL, [SI_Multiplier] = NULL WHERE [Unit_ID] = 14 AND [Unit] = N'Nm³/h';
UPDATE [dbo].[Unit] SET [SI_Multiplier] = 0.0002777777777777778 WHERE [Unit_ID] = 16 AND [Unit] = N'm/h';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 4. Tenant-scoped uniqueness: leading [OrgId] on 6 constraints/indexes (DAT-04 / #99)
-- =============================================================================

IF EXISTS (SELECT 1 FROM sys.key_constraints WHERE [name] = N'UQ_AnalysisSeries_Identity' AND [parent_object_id] = OBJECT_ID(N'dbo.AnalysisSeries'))
    ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [UQ_AnalysisSeries_Identity];
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [UQ_AnalysisSeries_Identity] UNIQUE ([OrgId], [Parameter_ID], [SamplingPoint_ID], [ValueKind_ID], [Laboratory_ID]);

IF EXISTS (SELECT 1 FROM sys.key_constraints WHERE [name] = N'UQ_Sample_Identity' AND [parent_object_id] = OBJECT_ID(N'dbo.Sample'))
    ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [UQ_Sample_Identity];
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [UQ_Sample_Identity] UNIQUE ([OrgId], [SamplingPoint_ID], [SampleDateTimeStart], [SampleKind_ID], [Replicate], [ParentSample_ID], [Identifier]);

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Sample_MasterStandardLot' AND [object_id] = OBJECT_ID(N'dbo.Sample'))
    DROP INDEX [UQ_Sample_MasterStandardLot] ON [dbo].[Sample];
CREATE UNIQUE INDEX [UQ_Sample_MasterStandardLot] ON [dbo].[Sample] ([OrgId], [Identifier], [SampleKind_ID]) WHERE [SampleKind_ID] = 3 AND [Identifier] IS NOT NULL;

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    DROP INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep];
CREATE UNIQUE INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep] ([OrgId], [MethodName], [MethodParametersHash]) WHERE [OperationKind_ID] = 8;

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Event_Identity' AND [object_id] = OBJECT_ID(N'dbo.Event'))
    DROP INDEX [UQ_Event_Identity] ON [dbo].[Event];
CREATE UNIQUE INDEX [UQ_Event_Identity] ON [dbo].[Event] ([OrgId], [EventKind_ID], [Channel_ID], [Equipment_ID], [SignalInterface_ID], [DataAcquisitionSystem_ID], [SamplingPoint_ID], [ProcessUnit_ID], [Site_ID], [Campaign_ID], [EventDateTimeStart]);

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Channel_SignalStream' AND [object_id] = OBJECT_ID(N'dbo.Channel'))
    DROP INDEX [UQ_Channel_SignalStream] ON [dbo].[Channel];
CREATE UNIQUE INDEX [UQ_Channel_SignalStream] ON [dbo].[Channel] ([OrgId], [SignalInterface_ID], [TagName], [Parameter_ID], [DataProvenanceKind_ID]) WHERE [ProducedByStep_ID] IS NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 5. Unify timestamp column DEFAULT constraints to SYSUTCDATETIME() (DAT-08 / #100)
-- =============================================================================

DECLARE @df_ann NVARCHAR(200);
SELECT @df_ann = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.Annotation') AND c.name = N'CreatedDateTime';
IF @df_ann IS NOT NULL EXEC(N'ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [' + @df_ann + N']');
ALTER TABLE [dbo].[Annotation] ADD DEFAULT (SYSUTCDATETIME()) FOR [CreatedDateTime];

DECLARE @df_ds NVARCHAR(200);
SELECT @df_ds = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.Dataset') AND c.name = N'CreatedOn';
IF @df_ds IS NOT NULL EXEC(N'ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [' + @df_ds + N']');
ALTER TABLE [dbo].[Dataset] ADD DEFAULT (SYSUTCDATETIME()) FOR [CreatedOn];

DECLARE @df_sv NVARCHAR(200);
SELECT @df_sv = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.SchemaVersion') AND c.name = N'AppliedDateTime';
IF @df_sv IS NOT NULL EXEC(N'ALTER TABLE [dbo].[SchemaVersion] DROP CONSTRAINT [' + @df_sv + N']');
ALTER TABLE [dbo].[SchemaVersion] ADD DEFAULT (SYSUTCDATETIME()) FOR [AppliedDateTime];

DECLARE @df_lp NVARCHAR(200);
SELECT @df_lp = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.LabPanel') AND c.name = N'CreatedAt';
IF @df_lp IS NOT NULL EXEC(N'ALTER TABLE [dbo].[LabPanel] DROP CONSTRAINT [' + @df_lp + N']');
ALTER TABLE [dbo].[LabPanel] ADD DEFAULT (SYSUTCDATETIME()) FOR [CreatedAt];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 6. Relational constraints: QualityCode FKs, interval CHECKs, TPT FKs (DAT-09 / #101)
-- =============================================================================

-- 6a. Supertype unique keys for composite subtype FKs
IF OBJECT_ID('dbo.UQ_Stream_Stream_Kind', 'UQ') IS NULL
    ALTER TABLE [dbo].[Stream] ADD CONSTRAINT [UQ_Stream_Stream_Kind] UNIQUE ([Stream_ID], [StreamKind_ID]);

IF OBJECT_ID('dbo.UQ_Observation_Obs_Kind', 'UQ') IS NULL
    ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [UQ_Observation_Obs_Kind] UNIQUE ([Observation_ID], [ValueKind_ID]);

-- 6b. Persisted computed discriminator columns on subtypes
IF COL_LENGTH('dbo.Channel', 'StreamKind_ID') IS NULL
    ALTER TABLE [dbo].[Channel] ADD [StreamKind_ID] AS (CAST(1 AS INT)) PERSISTED NOT NULL;

IF COL_LENGTH('dbo.AnalysisSeries', 'StreamKind_ID') IS NULL
    ALTER TABLE [dbo].[AnalysisSeries] ADD [StreamKind_ID] AS (CAST(2 AS INT)) PERSISTED NOT NULL;

IF COL_LENGTH('dbo.Value', 'ValueKind_ID') IS NULL
    ALTER TABLE [dbo].[Value] ADD [ValueKind_ID] AS (CAST(1 AS INT)) PERSISTED NOT NULL;

IF COL_LENGTH('dbo.ValueVector', 'ValueKind_ID') IS NULL
    ALTER TABLE [dbo].[ValueVector] ADD [ValueKind_ID] AS (CAST(2 AS INT)) PERSISTED NOT NULL;

IF COL_LENGTH('dbo.ValueMatrix', 'ValueKind_ID') IS NULL
    ALTER TABLE [dbo].[ValueMatrix] ADD [ValueKind_ID] AS (CAST(3 AS INT)) PERSISTED NOT NULL;

IF COL_LENGTH('dbo.ValueImage', 'ValueKind_ID') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD [ValueKind_ID] AS (CAST(4 AS INT)) PERSISTED NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- 6c. QualityCode foreign keys on Value* payload tables
IF OBJECT_ID('dbo.FK_Value_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[Value] ADD CONSTRAINT [FK_Value_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

IF OBJECT_ID('dbo.FK_ValueVector_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[ValueVector] ADD CONSTRAINT [FK_ValueVector_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

IF OBJECT_ID('dbo.FK_ValueMatrix_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[ValueMatrix] ADD CONSTRAINT [FK_ValueMatrix_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

IF OBJECT_ID('dbo.FK_ValueImage_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

-- 6d. Composite TPT / ValueKind disjointness foreign keys
IF OBJECT_ID('dbo.FK_Channel_StreamKind', 'F') IS NULL
    ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_StreamKind] FOREIGN KEY ([Stream_ID], [StreamKind_ID]) REFERENCES [dbo].[Stream] ([Stream_ID], [StreamKind_ID]);

IF OBJECT_ID('dbo.FK_AnalysisSeries_StreamKind', 'F') IS NULL
    ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_StreamKind] FOREIGN KEY ([Stream_ID], [StreamKind_ID]) REFERENCES [dbo].[Stream] ([Stream_ID], [StreamKind_ID]);

IF OBJECT_ID('dbo.FK_Value_ObservationKind', 'F') IS NULL
    ALTER TABLE [dbo].[Value] ADD CONSTRAINT [FK_Value_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);

IF OBJECT_ID('dbo.FK_ValueVector_ObservationKind', 'F') IS NULL
    ALTER TABLE [dbo].[ValueVector] ADD CONSTRAINT [FK_ValueVector_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);

IF OBJECT_ID('dbo.FK_ValueMatrix_ObservationKind', 'F') IS NULL
    ALTER TABLE [dbo].[ValueMatrix] ADD CONSTRAINT [FK_ValueMatrix_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);

IF OBJECT_ID('dbo.FK_ValueImage_ObservationKind', 'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_ObservationKind] FOREIGN KEY ([Observation_ID], [ValueKind_ID]) REFERENCES [dbo].[Observation] ([Observation_ID], [ValueKind_ID]);

-- 6e. Temporal interval & instantaneous-event CHECK constraints
IF OBJECT_ID('dbo.CK_EquipmentLocationHistory_ValidRange', 'C') IS NULL
    ALTER TABLE [dbo].[EquipmentLocationHistory] ADD CONSTRAINT [CK_EquipmentLocationHistory_ValidRange] CHECK ([ValidTo] IS NULL OR [ValidTo] > [ValidFrom]);

IF OBJECT_ID('dbo.CK_EquipmentWiringHistory_ValidRange', 'C') IS NULL
    ALTER TABLE [dbo].[EquipmentWiringHistory] ADD CONSTRAINT [CK_EquipmentWiringHistory_ValidRange] CHECK ([ValidTo] IS NULL OR [ValidTo] > [ValidFrom]);

IF OBJECT_ID('dbo.CK_ChannelPortHistory_ValidRange', 'C') IS NULL
    ALTER TABLE [dbo].[ChannelPortHistory] ADD CONSTRAINT [CK_ChannelPortHistory_ValidRange] CHECK ([ValidTo] IS NULL OR [ValidTo] > [ValidFrom]);

IF OBJECT_ID('dbo.CK_DASLocationHistory_ValidRange', 'C') IS NULL
    ALTER TABLE [dbo].[DASLocationHistory] ADD CONSTRAINT [CK_DASLocationHistory_ValidRange] CHECK ([ValidTo] IS NULL OR [ValidTo] > [ValidFrom]);

IF OBJECT_ID('dbo.CK_ControlLoopApplication_TimeRange', 'C') IS NULL
    ALTER TABLE [dbo].[ControlLoopApplication] ADD CONSTRAINT [CK_ControlLoopApplication_TimeRange] CHECK ([EndTime] IS NULL OR [EndTime] > [StartTime]);

IF OBJECT_ID('dbo.CK_Event_TimeRange', 'C') IS NULL
    ALTER TABLE [dbo].[Event] ADD CONSTRAINT [CK_Event_TimeRange] CHECK ([EventDateTimeEnd] IS NULL OR [EventDateTimeEnd] >= [EventDateTimeStart]);

IF OBJECT_ID('dbo.CK_Event_InstantaneousNoEnd', 'C') IS NULL
    ALTER TABLE [dbo].[Event] ADD CONSTRAINT [CK_Event_InstantaneousNoEnd] CHECK ([IsInstantaneous] = 0 OR [EventDateTimeEnd] IS NULL);

IF OBJECT_ID('dbo.CK_Annotation_TimeRange', 'C') IS NULL
    ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [CK_Annotation_TimeRange] CHECK ([EndTime] IS NULL OR [EndTime] >= [StartTime]);

IF OBJECT_ID('dbo.CK_Sample_TimeRange', 'C') IS NULL
    ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [CK_Sample_TimeRange] CHECK ([SampleDateTimeEnd] IS NULL OR [SampleDateTimeEnd] >= [SampleDateTimeStart]);

IF OBJECT_ID('dbo.CK_ProcessingLineage_TimeRange', 'C') IS NULL
    ALTER TABLE [dbo].[ProcessingLineage] ADD CONSTRAINT [CK_ProcessingLineage_TimeRange] CHECK ([StartTime] IS NULL OR [EndTime] IS NULL OR [EndTime] >= [StartTime]);

IF OBJECT_ID('dbo.CK_SamplingPoint_ValidRange', 'C') IS NULL
    ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [CK_SamplingPoint_ValidRange] CHECK ([ValidFrom] IS NULL OR [ValidTo] IS NULL OR [ValidTo] >= [ValidFrom]);

IF OBJECT_ID('dbo.CK_Campaign_DateRange', 'C') IS NULL
    ALTER TABLE [dbo].[Campaign] ADD CONSTRAINT [CK_Campaign_DateRange] CHECK ([CampaignStartDateTime] IS NULL OR [CampaignEndDateTime] IS NULL OR [CampaignEndDateTime] >= [CampaignStartDateTime]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 7. Temporal pedigree and status views (DAT-03 / #102)
-- =============================================================================

CREATE OR ALTER VIEW [dbo].[vw_ChannelEquipmentAtTime] AS
WITH channel_wiring AS (
    SELECT
        o.[Observation_ID] AS ObservationID,
        c.[Stream_ID]      AS ChannelID,
        o.[Timestamp]      AS Timestamp,
        c.[SignalInterface_ID],
        cph.[SignalInterfacePort_ID],
        ewh.[Equipment_ID] AS EquipmentID,
        ROW_NUMBER() OVER (
            PARTITION BY o.[Observation_ID]
            ORDER BY
                CASE WHEN ewh.[SignalInterfacePort_ID] IS NOT NULL THEN 0 ELSE 1 END,
                ewh.[ValidFrom] DESC
        ) AS rn,
        COUNT(ewh.[EquipmentWiringHistory_ID]) OVER (PARTITION BY o.[Observation_ID]) AS match_count
    FROM [dbo].[Observation] o
    JOIN [dbo].[Channel] c                      ON c.[Stream_ID]             = o.[Channel_ID]
    LEFT JOIN [dbo].[ChannelPortHistory] cph    ON cph.[Channel_ID]          = c.[Stream_ID]
                                                AND cph.[ValidFrom]          <= o.[Timestamp]
                                                AND (cph.[ValidTo] IS NULL OR cph.[ValidTo] > o.[Timestamp])
    LEFT JOIN [dbo].[EquipmentWiringHistory] ewh ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID]
                                                AND (
                                                     ewh.[SignalInterfacePort_ID] = cph.[SignalInterfacePort_ID]
                                                     OR (ewh.[SignalInterfacePort_ID] IS NULL AND cph.[SignalInterfacePort_ID] IS NULL)
                                                     OR cph.[SignalInterfacePort_ID] IS NULL
                                                    )
                                                AND ewh.[ValidFrom] <= o.[Timestamp]
                                                AND (ewh.[ValidTo] IS NULL OR ewh.[ValidTo] > o.[Timestamp])
)
SELECT
    cw.ObservationID,
    cw.ChannelID,
    cw.Timestamp,
    CASE WHEN cw.match_count > 1 AND cw.[SignalInterfacePort_ID] IS NULL THEN NULL ELSE cw.EquipmentID END AS EquipmentID,
    CASE WHEN cw.match_count > 1 AND cw.[SignalInterfacePort_ID] IS NULL THEN NULL ELSE e.[Identifier] END AS EquipmentName,
    CASE
        WHEN cw.EquipmentID IS NULL AND cw.match_count = 0 THEN N'unlinked'
        WHEN cw.match_count > 1 AND cw.[SignalInterfacePort_ID] IS NULL THEN N'ambiguous'
        ELSE N'resolved'
    END AS Resolution
FROM channel_wiring cw
LEFT JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = cw.EquipmentID
WHERE cw.rn = 1;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER VIEW [dbo].[vw_ChannelStatus] AS
WITH status_wiring AS (
    SELECT
        statusC.[Stream_ID]       AS StatusChannelID,
        valueC.[Stream_ID]        AS MeasurementChannelID,
        p.[Parameter]             AS MeasurementParameter,
        o.[Timestamp]             AS Timestamp,
        CAST(v.[Value] AS INT)    AS StatusCodeID,
        cph.[SignalInterfacePort_ID],
        ewh.[Equipment_ID]        AS EquipmentID,
        ROW_NUMBER() OVER (
            PARTITION BY o.[Observation_ID]
            ORDER BY
                CASE WHEN ewh.[SignalInterfacePort_ID] IS NOT NULL THEN 0 ELSE 1 END,
                ewh.[ValidFrom] DESC
        ) AS rn,
        COUNT(ewh.[EquipmentWiringHistory_ID]) OVER (PARTITION BY o.[Observation_ID]) AS match_count
    FROM [dbo].[Value] v
    JOIN [dbo].[Observation]   o       ON o.[Observation_ID]   = v.[Observation_ID]
    JOIN [dbo].[Channel]       statusC ON statusC.[Stream_ID]  = o.[Channel_ID]
    JOIN [dbo].[ChannelKind]   role    ON role.[ChannelKind_ID] = statusC.[ChannelKind_ID]
    JOIN [dbo].[Channel]       valueC  ON valueC.[Stream_ID]   = statusC.[ParentChannel_ID]
    JOIN [dbo].[Parameter]     p       ON p.[Parameter_ID]     = valueC.[Parameter_ID]
    LEFT JOIN [dbo].[ChannelPortHistory] cph
           ON cph.[Channel_ID] = valueC.[Stream_ID]
          AND cph.[ValidFrom] <= o.[Timestamp]
          AND (cph.[ValidTo] IS NULL OR cph.[ValidTo] > o.[Timestamp])
    LEFT JOIN [dbo].[EquipmentWiringHistory] ewh
           ON ewh.[SignalInterface_ID] = valueC.[SignalInterface_ID]
          AND (
               ewh.[SignalInterfacePort_ID] = cph.[SignalInterfacePort_ID]
               OR (ewh.[SignalInterfacePort_ID] IS NULL AND cph.[SignalInterfacePort_ID] IS NULL)
               OR cph.[SignalInterfacePort_ID] IS NULL
              )
          AND ewh.[ValidFrom] <= o.[Timestamp]
          AND (ewh.[ValidTo] IS NULL OR ewh.[ValidTo] > o.[Timestamp])
    WHERE role.[Name] = N'Status'
      AND statusC.[ParentChannel_ID] IS NOT NULL
)
SELECT
    sw.StatusChannelID,
    sw.MeasurementChannelID,
    CASE WHEN sw.match_count > 1 AND sw.[SignalInterfacePort_ID] IS NULL THEN NULL ELSE sw.EquipmentID END AS EquipmentID,
    CASE WHEN sw.match_count > 1 AND sw.[SignalInterfacePort_ID] IS NULL THEN NULL ELSE e.[Identifier] END AS EquipmentName,
    sw.MeasurementParameter,
    sw.Timestamp,
    sw.StatusCodeID
FROM status_wiring sw
LEFT JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = sw.EquipmentID
WHERE sw.rn = 1;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER VIEW [dbo].[vw_DeviceStatus] AS
WITH device_wiring AS (
    SELECT
        statusC.[Stream_ID]        AS StatusChannelID,
        o.[Timestamp]              AS Timestamp,
        CAST(v.[Value] AS INT)     AS StatusCodeID,
        cph.[SignalInterfacePort_ID],
        ewh.[Equipment_ID]         AS EquipmentID,
        ROW_NUMBER() OVER (
            PARTITION BY o.[Observation_ID]
            ORDER BY
                CASE WHEN ewh.[SignalInterfacePort_ID] IS NOT NULL THEN 0 ELSE 1 END,
                ewh.[ValidFrom] DESC
        ) AS rn,
        COUNT(ewh.[EquipmentWiringHistory_ID]) OVER (PARTITION BY o.[Observation_ID]) AS match_count
    FROM [dbo].[Value] v
    JOIN [dbo].[Observation]  o       ON o.[Observation_ID]   = v.[Observation_ID]
    JOIN [dbo].[Channel]      statusC ON statusC.[Stream_ID]  = o.[Channel_ID]
    JOIN [dbo].[ChannelKind]  role    ON role.[ChannelKind_ID] = statusC.[ChannelKind_ID]
    JOIN [dbo].[Channel]      valueC  ON valueC.[Stream_ID]   = statusC.[ParentChannel_ID]
    LEFT JOIN [dbo].[ChannelPortHistory] cph
           ON cph.[Channel_ID] = valueC.[Stream_ID]
          AND cph.[ValidFrom] <= o.[Timestamp]
          AND (cph.[ValidTo] IS NULL OR cph.[ValidTo] > o.[Timestamp])
    LEFT JOIN [dbo].[EquipmentWiringHistory] ewh
           ON ewh.[SignalInterface_ID] = valueC.[SignalInterface_ID]
          AND (
               ewh.[SignalInterfacePort_ID] = cph.[SignalInterfacePort_ID]
               OR (ewh.[SignalInterfacePort_ID] IS NULL AND cph.[SignalInterfacePort_ID] IS NULL)
               OR cph.[SignalInterfacePort_ID] IS NULL
              )
          AND ewh.[ValidFrom] <= o.[Timestamp]
          AND (ewh.[ValidTo] IS NULL OR ewh.[ValidTo] > o.[Timestamp])
    WHERE role.[Name] = N'Status'
)
SELECT
    dw.StatusChannelID,
    e.[Equipment_ID]           AS EquipmentID,
    e.[Identifier]             AS EquipmentName,
    dw.Timestamp,
    dw.StatusCodeID
FROM device_wiring dw
JOIN [dbo].[Equipment] e
  ON e.[Equipment_ID] = CASE
         WHEN dw.match_count > 1 AND dw.[SignalInterfacePort_ID] IS NULL THEN NULL
         ELSE dw.EquipmentID
     END
WHERE dw.rn = 1;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description])
VALUES (N'2.10.0', N'Wave 1 canonical dictionary & schema integrity: PersonRole lookup table, Parameter.Ontology_IRI with verified IRIs, Unit SI dimension fixes, tenant-scoped OrgId unique constraints, unified SYSUTCDATETIME() defaults, QualityCode/interval/TPT relational constraints, and temporal pedigree/status views.');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
