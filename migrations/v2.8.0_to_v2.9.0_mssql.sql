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

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description]) VALUES (N'2.9.0', N'Channel and AnalysisSeries unit integrity: composite foreign keys (UnitParameter_ID, Unit_ID) -> ParameterHasUnit enforce permitted parameter-unit pairs for non-image measurement streams while exempting Image streams (ValueKind_ID = 4) and Status/Alarm channels (ChannelKind_ID IN (2, 3)).');
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
