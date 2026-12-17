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

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description]) VALUES (N'2.9.0', N'Channel and AnalysisSeries unit integrity: composite foreign keys (UnitParameter_ID, Unit_ID) -> ParameterHasUnit enforce permitted parameter-unit pairs for non-image measurement streams while exempting Image streams (ValueKind_ID = 4) and Status/Alarm channels (ChannelKind_ID IN (2, 3)).');
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
