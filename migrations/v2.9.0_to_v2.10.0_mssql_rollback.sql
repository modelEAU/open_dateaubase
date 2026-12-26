-- Rollback: v2.10.0 -> v2.9.0
-- Platform: mssql
-- Reverses: v2.9.0_to_v2.10.0_mssql.sql

IF NOT EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.10.0')
BEGIN
    PRINT 'Not at v2.10.0; nothing to roll back.';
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

DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.10.0';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 7. Restore v2.9.0 pedigree and status views (DAT-03 rollback)
-- =============================================================================

CREATE OR ALTER VIEW [dbo].[vw_ChannelEquipmentAtTime] AS
WITH channel_wiring AS (
    SELECT
        o.[Observation_ID] AS ObservationID,
        c.[Stream_ID]      AS ChannelID,
        o.[Timestamp]      AS Timestamp,
        c.[SignalInterface_ID],
        c.[SignalInterfacePort_ID],
        ewh.[Equipment_ID] AS EquipmentID,
        ROW_NUMBER() OVER (
            PARTITION BY o.[Observation_ID]
            ORDER BY
                CASE WHEN ewh.[SignalInterfacePort_ID] IS NOT NULL THEN 0 ELSE 1 END,
                ewh.[ValidFrom] DESC
        ) AS rn,
        COUNT(*) OVER (PARTITION BY o.[Observation_ID]) AS match_count
    FROM [dbo].[Observation] o
    JOIN [dbo].[vw_ChannelResolved] c           ON c.[Stream_ID]            = o.[Channel_ID]
    LEFT JOIN [dbo].[EquipmentWiringHistory] ewh ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID]
                                                AND (
                                                     ewh.[SignalInterfacePort_ID] = c.[SignalInterfacePort_ID]
                                                     OR (ewh.[SignalInterfacePort_ID] IS NULL AND c.[SignalInterfacePort_ID] IS NULL)
                                                     OR c.[SignalInterfacePort_ID] IS NULL
                                                    )
                                                AND ewh.[ValidFrom] <= o.[Timestamp]
                                                AND (ewh.[ValidTo] IS NULL OR ewh.[ValidTo] > o.[Timestamp])
)
SELECT
    cw.ObservationID,
    cw.ChannelID,
    cw.Timestamp,
    CASE WHEN cw.match_count > 1 AND cw.[SignalInterfacePort_ID] IS NULL THEN NULL ELSE cw.EquipmentID END AS EquipmentID,
    e.[Identifier]     AS EquipmentName,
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
SELECT
    statusC.[Stream_ID]       AS StatusChannelID,
    valueC.[Stream_ID]        AS MeasurementChannelID,
    e.[Equipment_ID]          AS EquipmentID,
    e.[Identifier]            AS EquipmentName,
    p.[Parameter]             AS MeasurementParameter,
    o.[Timestamp],
    CAST(v.[Value] AS INT)    AS StatusCodeID
FROM [dbo].[Value] v
JOIN [dbo].[Observation]   o       ON o.[Observation_ID]   = v.[Observation_ID]
JOIN [dbo].[Channel]       statusC ON statusC.[Stream_ID]  = o.[Channel_ID]
JOIN [dbo].[ChannelKind]   role    ON role.[ChannelKind_ID] = statusC.[ChannelKind_ID]
JOIN [dbo].[vw_ChannelResolved] valueC ON valueC.[Stream_ID] = statusC.[ParentChannel_ID]
JOIN [dbo].[Parameter]     p       ON p.[Parameter_ID]     = valueC.[Parameter_ID]
LEFT JOIN [dbo].[EquipmentWiringHistory] ewh
       ON ewh.[SignalInterface_ID] = valueC.[SignalInterface_ID]
      AND (
           ewh.[SignalInterfacePort_ID] = valueC.[SignalInterfacePort_ID]
           OR valueC.[SignalInterfacePort_ID] IS NULL
          )
      AND ewh.[ValidTo] IS NULL
LEFT JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ewh.[Equipment_ID]
WHERE role.[Name] = N'Status'
  AND statusC.[ParentChannel_ID] IS NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE OR ALTER VIEW [dbo].[vw_DeviceStatus] AS
SELECT
    statusC.[Stream_ID]        AS StatusChannelID,
    e.[Equipment_ID]           AS EquipmentID,
    e.[Identifier]             AS EquipmentName,
    o.[Timestamp],
    CAST(v.[Value] AS INT)     AS StatusCodeID
FROM [dbo].[Value] v
JOIN [dbo].[Observation]  o       ON o.[Observation_ID]   = v.[Observation_ID]
JOIN [dbo].[Channel]      statusC ON statusC.[Stream_ID]  = o.[Channel_ID]
JOIN [dbo].[ChannelKind]  role    ON role.[ChannelKind_ID] = statusC.[ChannelKind_ID]
JOIN [dbo].[vw_ChannelResolved] valueC ON valueC.[Stream_ID] = statusC.[ParentChannel_ID]
JOIN [dbo].[EquipmentWiringHistory] ewh
       ON ewh.[SignalInterface_ID] = valueC.[SignalInterface_ID]
      AND (
           ewh.[SignalInterfacePort_ID] = valueC.[SignalInterfacePort_ID]
           OR valueC.[SignalInterfacePort_ID] IS NULL
          )
      AND ewh.[ValidTo] IS NULL
JOIN [dbo].[Equipment]    e       ON e.[Equipment_ID]     = ewh.[Equipment_ID]
WHERE role.[Name] = N'Status';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 6. Drop relational constraints (DAT-09 rollback)
-- =============================================================================

-- 6e. Drop CHECK constraints
IF OBJECT_ID('dbo.CK_Campaign_DateRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[Campaign] DROP CONSTRAINT [CK_Campaign_DateRange];
IF OBJECT_ID('dbo.CK_SamplingPoint_ValidRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[SamplingPoint] DROP CONSTRAINT [CK_SamplingPoint_ValidRange];
IF OBJECT_ID('dbo.CK_ProcessingLineage_TimeRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[ProcessingLineage] DROP CONSTRAINT [CK_ProcessingLineage_TimeRange];
IF OBJECT_ID('dbo.CK_Sample_TimeRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [CK_Sample_TimeRange];
IF OBJECT_ID('dbo.CK_Annotation_TimeRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [CK_Annotation_TimeRange];
IF OBJECT_ID('dbo.CK_Event_InstantaneousNoEnd', 'C') IS NOT NULL
    ALTER TABLE [dbo].[Event] DROP CONSTRAINT [CK_Event_InstantaneousNoEnd];
IF OBJECT_ID('dbo.CK_Event_TimeRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[Event] DROP CONSTRAINT [CK_Event_TimeRange];
IF OBJECT_ID('dbo.CK_ControlLoopApplication_TimeRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[ControlLoopApplication] DROP CONSTRAINT [CK_ControlLoopApplication_TimeRange];
IF OBJECT_ID('dbo.CK_DASLocationHistory_ValidRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[DASLocationHistory] DROP CONSTRAINT [CK_DASLocationHistory_ValidRange];
IF OBJECT_ID('dbo.CK_ChannelPortHistory_ValidRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[ChannelPortHistory] DROP CONSTRAINT [CK_ChannelPortHistory_ValidRange];
IF OBJECT_ID('dbo.CK_EquipmentWiringHistory_ValidRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[EquipmentWiringHistory] DROP CONSTRAINT [CK_EquipmentWiringHistory_ValidRange];
IF OBJECT_ID('dbo.CK_EquipmentLocationHistory_ValidRange', 'C') IS NOT NULL
    ALTER TABLE [dbo].[EquipmentLocationHistory] DROP CONSTRAINT [CK_EquipmentLocationHistory_ValidRange];

-- 6d & 6c. Drop QualityCode and composite TPT / ValueKind FKs
IF OBJECT_ID('dbo.FK_ValueImage_ObservationKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_ObservationKind];
IF OBJECT_ID('dbo.FK_ValueMatrix_ObservationKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueMatrix] DROP CONSTRAINT [FK_ValueMatrix_ObservationKind];
IF OBJECT_ID('dbo.FK_ValueVector_ObservationKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueVector] DROP CONSTRAINT [FK_ValueVector_ObservationKind];
IF OBJECT_ID('dbo.FK_Value_ObservationKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[Value] DROP CONSTRAINT [FK_Value_ObservationKind];
IF OBJECT_ID('dbo.FK_AnalysisSeries_StreamKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [FK_AnalysisSeries_StreamKind];
IF OBJECT_ID('dbo.FK_Channel_StreamKind', 'F') IS NOT NULL
    ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [FK_Channel_StreamKind];
IF OBJECT_ID('dbo.FK_ValueImage_QualityCode', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_QualityCode];
IF OBJECT_ID('dbo.FK_ValueMatrix_QualityCode', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueMatrix] DROP CONSTRAINT [FK_ValueMatrix_QualityCode];
IF OBJECT_ID('dbo.FK_ValueVector_QualityCode', 'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueVector] DROP CONSTRAINT [FK_ValueVector_QualityCode];
IF OBJECT_ID('dbo.FK_Value_QualityCode', 'F') IS NOT NULL
    ALTER TABLE [dbo].[Value] DROP CONSTRAINT [FK_Value_QualityCode];

-- 6a. Drop supertype unique constraints
IF OBJECT_ID('dbo.UQ_Observation_Obs_Kind', 'UQ') IS NOT NULL
    ALTER TABLE [dbo].[Observation] DROP CONSTRAINT [UQ_Observation_Obs_Kind];
IF OBJECT_ID('dbo.UQ_Stream_Stream_Kind', 'UQ') IS NOT NULL
    ALTER TABLE [dbo].[Stream] DROP CONSTRAINT [UQ_Stream_Stream_Kind];

-- 6b. Drop persisted computed discriminator columns
IF COL_LENGTH('dbo.ValueImage', 'ValueKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP COLUMN [ValueKind_ID];
IF COL_LENGTH('dbo.ValueMatrix', 'ValueKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[ValueMatrix] DROP COLUMN [ValueKind_ID];
IF COL_LENGTH('dbo.ValueVector', 'ValueKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[ValueVector] DROP COLUMN [ValueKind_ID];
IF COL_LENGTH('dbo.Value', 'ValueKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[Value] DROP COLUMN [ValueKind_ID];
IF COL_LENGTH('dbo.AnalysisSeries', 'StreamKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[AnalysisSeries] DROP COLUMN [StreamKind_ID];
IF COL_LENGTH('dbo.Channel', 'StreamKind_ID') IS NOT NULL
    ALTER TABLE [dbo].[Channel] DROP COLUMN [StreamKind_ID];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 5. Restore original timestamp column DEFAULT constraints (DAT-08 rollback)
-- =============================================================================

DECLARE @df_ann NVARCHAR(200);
SELECT @df_ann = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.Annotation') AND c.name = N'CreatedDateTime';
IF @df_ann IS NOT NULL EXEC(N'ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [' + @df_ann + N']');
ALTER TABLE [dbo].[Annotation] ADD DEFAULT (CURRENT_TIMESTAMP) FOR [CreatedDateTime];

DECLARE @df_ds NVARCHAR(200);
SELECT @df_ds = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.Dataset') AND c.name = N'CreatedOn';
IF @df_ds IS NOT NULL EXEC(N'ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [' + @df_ds + N']');
ALTER TABLE [dbo].[Dataset] ADD DEFAULT (CURRENT_TIMESTAMP) FOR [CreatedOn];

DECLARE @df_sv NVARCHAR(200);
SELECT @df_sv = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.SchemaVersion') AND c.name = N'AppliedDateTime';
IF @df_sv IS NOT NULL EXEC(N'ALTER TABLE [dbo].[SchemaVersion] DROP CONSTRAINT [' + @df_sv + N']');
ALTER TABLE [dbo].[SchemaVersion] ADD DEFAULT (CURRENT_TIMESTAMP) FOR [AppliedDateTime];

DECLARE @df_lp NVARCHAR(200);
SELECT @df_lp = dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID(N'dbo.LabPanel') AND c.name = N'CreatedAt';
IF @df_lp IS NOT NULL EXEC(N'ALTER TABLE [dbo].[LabPanel] DROP CONSTRAINT [' + @df_lp + N']');
ALTER TABLE [dbo].[LabPanel] ADD DEFAULT (GETUTCDATE()) FOR [CreatedAt];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 4. Restore v2.9.0 unique constraints and indexes (DAT-04 rollback)
-- =============================================================================

IF EXISTS (SELECT 1 FROM sys.key_constraints WHERE [name] = N'UQ_AnalysisSeries_Identity' AND [parent_object_id] = OBJECT_ID(N'dbo.AnalysisSeries'))
    ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [UQ_AnalysisSeries_Identity];
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [UQ_AnalysisSeries_Identity] UNIQUE ([Parameter_ID], [SamplingPoint_ID], [ValueKind_ID], [Laboratory_ID]);

IF EXISTS (SELECT 1 FROM sys.key_constraints WHERE [name] = N'UQ_Sample_Identity' AND [parent_object_id] = OBJECT_ID(N'dbo.Sample'))
    ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [UQ_Sample_Identity];
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [UQ_Sample_Identity] UNIQUE ([SamplingPoint_ID], [SampleDateTimeStart], [SampleKind_ID], [Replicate], [ParentSample_ID], [Identifier]);

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Sample_MasterStandardLot' AND [object_id] = OBJECT_ID(N'dbo.Sample'))
    DROP INDEX [UQ_Sample_MasterStandardLot] ON [dbo].[Sample];
CREATE UNIQUE INDEX [UQ_Sample_MasterStandardLot] ON [dbo].[Sample] ([Identifier], [SampleKind_ID]) WHERE [SampleKind_ID] = 3 AND [Identifier] IS NOT NULL;

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    DROP INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep];
CREATE UNIQUE INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep] ([MethodName], [MethodParametersHash]) WHERE [OperationKind_ID] = 8;

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Event_Identity' AND [object_id] = OBJECT_ID(N'dbo.Event'))
    DROP INDEX [UQ_Event_Identity] ON [dbo].[Event];
CREATE UNIQUE INDEX [UQ_Event_Identity] ON [dbo].[Event] ([EventKind_ID], [Channel_ID], [Equipment_ID], [SignalInterface_ID], [DataAcquisitionSystem_ID], [SamplingPoint_ID], [ProcessUnit_ID], [Site_ID], [Campaign_ID], [EventDateTimeStart]);

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Channel_SignalStream' AND [object_id] = OBJECT_ID(N'dbo.Channel'))
    DROP INDEX [UQ_Channel_SignalStream] ON [dbo].[Channel];
CREATE UNIQUE INDEX [UQ_Channel_SignalStream] ON [dbo].[Channel] ([SignalInterface_ID], [TagName], [Parameter_ID], [DataProvenanceKind_ID]) WHERE [ProducedByStep_ID] IS NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 3. Restore v2.9.0 Unit values (DAT-05 rollback)
-- =============================================================================

UPDATE [dbo].[Unit] SET [UnitVector] = N'0,1,-3,0,0,0,0' WHERE [Unit_ID] = 1 AND [Unit] = N'mg/L';
UPDATE [dbo].[Unit] SET [QUDT_IRI] = N'https://qudt.org/vocab/unit/ABSORBANCE_UNIT' WHERE [Unit_ID] = 10 AND [Unit] = N'AU';
UPDATE [dbo].[Unit] SET [SI_Multiplier] = 0.000277778 WHERE [Unit_ID] = 12 AND [Unit] = N'm³/h';
UPDATE [dbo].[Unit] SET [UnitVector] = N'3,0,-1,0,0,0,0', [SI_Multiplier] = 0.000277778 WHERE [Unit_ID] = 14 AND [Unit] = N'Nm³/h';
UPDATE [dbo].[Unit] SET [SI_Multiplier] = 0.000277778 WHERE [Unit_ID] = 16 AND [Unit] = N'm/h';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 2. Revert Parameter ontology IRIs and rename Ontology_IRI -> ENVO_IRI (SCI-01 rollback)
-- =============================================================================

IF COL_LENGTH(N'dbo.Parameter', N'Ontology_IRI') IS NOT NULL
BEGIN
    EXEC sp_executesql N'
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001502''
    WHERE [Parameter_ID] = 1 AND [Ontology_IRI] IS NULL;
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01000632''
    WHERE [Parameter_ID] = 2 AND [Ontology_IRI] IS NULL;
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_09200019''
    WHERE [Parameter_ID] = 3 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001842'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001501''
    WHERE [Parameter_ID] = 4 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_09200014'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_09200010''
    WHERE [Parameter_ID] = 5 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001757'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001111''
    WHERE [Parameter_ID] = 8 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_15379'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001573''
    WHERE [Parameter_ID] = 9 AND [Ontology_IRI] IS NULL;
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_49786''
    WHERE [Parameter_ID] = 11 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_28938'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = N''http://purl.obolibrary.org/obo/ENVO_01001020''
    WHERE [Parameter_ID] = 14 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001574'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 15 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001595'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 17 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_29103'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 19 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/CHEBI_16301'';
UPDATE [dbo].[Parameter] SET [Ontology_IRI] = NULL
    WHERE [Parameter_ID] = 21 AND [Ontology_IRI] = N''http://purl.obolibrary.org/obo/PATO_0001574'';
';
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Parameter', N'Ontology_IRI') IS NOT NULL
   AND COL_LENGTH(N'dbo.Parameter', N'ENVO_IRI') IS NULL
BEGIN
    EXEC sp_rename N'dbo.Parameter.Ontology_IRI', N'ENVO_IRI', N'COLUMN';
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- =============================================================================
-- 1. Restore Person.Role and drop PersonRole (ARC-05 rollback)
-- =============================================================================

IF COL_LENGTH(N'dbo.Person', N'Role') IS NULL
    ALTER TABLE [dbo].[Person] ADD [Role] NVARCHAR(255) NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Person', N'PersonRole_ID') IS NOT NULL
   AND OBJECT_ID(N'dbo.PersonRole', N'U') IS NOT NULL
BEGIN
    EXEC sp_executesql N'
        UPDATE p
        SET p.[Role] = pr.[Name]
        FROM [dbo].[Person] AS p
        JOIN [dbo].[PersonRole] AS pr
          ON pr.[PersonRole_ID] = p.[PersonRole_ID];
    ';
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.FK_Person_PersonRole_ID', N'F') IS NOT NULL
    ALTER TABLE [dbo].[Person] DROP CONSTRAINT [FK_Person_PersonRole_ID];
IF COL_LENGTH(N'dbo.Person', N'PersonRole_ID') IS NOT NULL
    ALTER TABLE [dbo].[Person] DROP COLUMN [PersonRole_ID];
IF OBJECT_ID(N'dbo.PersonRole', N'U') IS NOT NULL
    DROP TABLE [dbo].[PersonRole];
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
