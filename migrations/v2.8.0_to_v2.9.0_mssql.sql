-- Migration: v2.8.0 -> v2.9.0
-- Platform: mssql
-- Rollback: v2.8.0_to_v2.9.0_mssql_rollback.sql
--
-- Channel and AnalysisSeries unit integrity: adds computed persisted column
-- UnitParameter_ID and composite foreign keys (UnitParameter_ID, Unit_ID) ->
-- ParameterHasUnit on Channel (exempting ValueKind_ID = 4 Image and
-- ChannelKind_ID IN (2, 3) Status/Alarm) and AnalysisSeries (exempting
-- ValueKind_ID = 4 Image). Refuses to run if any non-exempt row holds a
-- (Parameter_ID, Unit_ID) pair missing from ParameterHasUnit.

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.9.0')
BEGIN
    PRINT 'Already at v2.9.0; nothing to do.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO

IF EXISTS (
    SELECT 1
    FROM [dbo].[Channel] c
    WHERE c.[ValueKind_ID] <> 4
      AND c.[ChannelKind_ID] NOT IN (2, 3)
      AND c.[Parameter_ID] IS NOT NULL
      AND c.[Unit_ID] IS NOT NULL
      AND NOT EXISTS (
          SELECT 1 FROM [dbo].[ParameterHasUnit] phu
          WHERE phu.[Parameter_ID] = c.[Parameter_ID]
            AND phu.[Unit_ID] = c.[Unit_ID]
      )
)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Channel rows exist whose (Parameter_ID, Unit_ID) pair is not in ParameterHasUnit; v2.9.0 enforces FK_Channel_ParameterHasUnit for non-image measurement channels. Run scripts/maintenance/audit_channel_units.py to inspect and remediate invalid pairs, then migrate again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

IF EXISTS (
    SELECT 1
    FROM [dbo].[AnalysisSeries] a
    WHERE a.[ValueKind_ID] <> 4
      AND NOT EXISTS (
          SELECT 1 FROM [dbo].[ParameterHasUnit] phu
          WHERE phu.[Parameter_ID] = a.[Parameter_ID]
            AND phu.[Unit_ID] = a.[Unit_ID]
      )
)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('AnalysisSeries rows exist whose (Parameter_ID, Unit_ID) pair is not in ParameterHasUnit; v2.9.0 enforces FK_AnalysisSeries_ParameterHasUnit for non-image lab series. Run scripts/maintenance/audit_channel_units.py to inspect and remediate invalid pairs, then migrate again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO

ALTER TABLE [dbo].[AnalysisSeries] ADD [UnitParameter_ID] AS (CAST(CASE WHEN [ValueKind_ID] = 4 THEN NULL ELSE [Parameter_ID] END AS INT)) PERSISTED;

ALTER TABLE [dbo].[Channel] ADD [UnitParameter_ID] AS (CAST(CASE WHEN [ValueKind_ID] = 4 OR [ChannelKind_ID] IN (2, 3) THEN NULL ELSE [Parameter_ID] END AS INT)) PERSISTED;

GO

ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_ParameterHasUnit] FOREIGN KEY ([UnitParameter_ID], [Unit_ID]) REFERENCES [dbo].[ParameterHasUnit] ([Parameter_ID], [Unit_ID]);

ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_ParameterHasUnit] FOREIGN KEY ([UnitParameter_ID], [Unit_ID]) REFERENCES [dbo].[ParameterHasUnit] ([Parameter_ID], [Unit_ID]);
GO

CREATE TABLE [dbo].[PersonRole] (
    [PersonRole_ID] INT IDENTITY(1,1) NOT NULL,
    [Name] NVARCHAR(100) NOT NULL,
    [Description] NVARCHAR(300),
    CONSTRAINT [PK_PersonRole] PRIMARY KEY ([PersonRole_ID])
);
GO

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
GO

ALTER TABLE [dbo].[Person] ADD [PersonRole_ID] INT NULL;
GO

ALTER TABLE [dbo].[Person] ADD CONSTRAINT [FK_Person_PersonRole_ID] FOREIGN KEY ([PersonRole_ID]) REFERENCES [dbo].[PersonRole] ([PersonRole_ID]);
GO

UPDATE p
SET p.[PersonRole_ID] = pr.[PersonRole_ID]
FROM [dbo].[Person] AS p
JOIN [dbo].[PersonRole] AS pr
  ON LOWER(LTRIM(RTRIM(p.[Role]))) = LOWER(pr.[Name]);
GO

ALTER TABLE [dbo].[Person] DROP COLUMN [Role];
GO

-- Rename Parameter.ENVO_IRI -> Ontology_IRI and update seeded ontology IRIs (SCI-01).
IF COL_LENGTH('dbo.Parameter', 'ENVO_IRI') IS NOT NULL
   AND COL_LENGTH('dbo.Parameter', 'Ontology_IRI') IS NULL
BEGIN
    EXEC sp_rename N'dbo.Parameter.ENVO_IRI', N'Ontology_IRI', N'COLUMN';
END
GO

IF COL_LENGTH('dbo.Parameter', 'Ontology_IRI') IS NOT NULL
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

-- Unify timestamp column DEFAULT constraints to SYSUTCDATETIME()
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

-- ── DAT-09: Relational constraints (QualityCode FKs, interval CHECKs, TPT/ValueKind disjointness) ─

-- 1. Supertype unique keys for composite subtype FKs
IF OBJECT_ID('dbo.UQ_Stream_Stream_Kind', 'UQ') IS NULL
    ALTER TABLE [dbo].[Stream] ADD CONSTRAINT [UQ_Stream_Stream_Kind] UNIQUE ([Stream_ID], [StreamKind_ID]);

IF OBJECT_ID('dbo.UQ_Observation_Obs_Kind', 'UQ') IS NULL
    ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [UQ_Observation_Obs_Kind] UNIQUE ([Observation_ID], [ValueKind_ID]);

-- 2. Persisted computed discriminator columns on subtypes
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

-- 3. QualityCode foreign keys on Value* payload tables
IF OBJECT_ID('dbo.FK_Value_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[Value] ADD CONSTRAINT [FK_Value_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

IF OBJECT_ID('dbo.FK_ValueVector_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[ValueVector] ADD CONSTRAINT [FK_ValueVector_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

IF OBJECT_ID('dbo.FK_ValueMatrix_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[ValueMatrix] ADD CONSTRAINT [FK_ValueMatrix_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

IF OBJECT_ID('dbo.FK_ValueImage_QualityCode', 'F') IS NULL
    ALTER TABLE [dbo].[ValueImage] ADD CONSTRAINT [FK_ValueImage_QualityCode] FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);

-- 4. Composite TPT / ValueKind disjointness foreign keys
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

-- 5. Temporal interval & instantaneous-event CHECK constraints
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

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description]) VALUES (N'2.9.0', N'Channel and AnalysisSeries unit integrity: composite foreign keys (UnitParameter_ID, Unit_ID) -> ParameterHasUnit enforce permitted parameter-unit pairs for non-image measurement streams while exempting Image streams (ValueKind_ID = 4) and Status/Alarm channels (ChannelKind_ID IN (2, 3)).');
GO

-- Fix Unit dimension vectors, QUDT IRI, and SI conversion factors (DAT-05)
UPDATE [dbo].[Unit] SET [UnitVector] = N'-3,1,0,0,0,0,0' WHERE [Unit_ID] = 1 AND [Unit] = N'mg/L';
UPDATE [dbo].[Unit] SET [QUDT_IRI] = NULL WHERE [Unit_ID] = 10 AND [Unit] = N'AU';
UPDATE [dbo].[Unit] SET [SI_Multiplier] = 0.0002777777777777778 WHERE [Unit_ID] = 12 AND [Unit] = N'm³/h';
UPDATE [dbo].[Unit] SET [UnitVector] = NULL, [SI_Multiplier] = NULL WHERE [Unit_ID] = 14 AND [Unit] = N'Nm³/h';
UPDATE [dbo].[Unit] SET [SI_Multiplier] = 0.0002777777777777778 WHERE [Unit_ID] = 16 AND [Unit] = N'm/h';
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
