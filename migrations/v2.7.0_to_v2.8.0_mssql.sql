-- Migration: v2.7.0 -> v2.8.0
-- Platform: mssql
-- Rollback: v2.7.0_to_v2.8.0_mssql_rollback.sql
--
-- Calibration and validation. Adds calibration readings and curves on events and
-- an equipment link on lab analyses. Standards and in situ measurements can be
-- recorded without a sampling point: Sample and AnalysisSeries sampling points
-- become optional (a check keeps ordinary samples tied to one), and a sample
-- identifier joins the sample identity. Which kinds of sample need a sampling
-- point becomes data (SampleKindSamplingPoint), checked by a composite foreign
-- key, and a master standard lot is one sample. A lab experiment can name the
-- event whose reference measurements it holds. A reconstructed series is
-- identified by its recipe: ProcessingStep gets a computed hash of its
-- parameters, unique for adjustment-reversal steps. Calibration readings are
-- unique per reference and curve ranges are checked. Seeds the In situ
-- collection kind, the Reference value certification procedure kind with the
-- Manufacturer certificate procedure, the AdjustmentReversal operation kind,
-- and reworded Validation and Verification event kinds. Existing rows are
-- unchanged. Also seeds the WeatherEvent and Failure event kinds (ids 16 and
-- 17), so a storm or a device failure is not filed under a kind that means
-- something else.
--
-- One transaction. The new tables are empty, so they join the row-level
-- security policy as they are created.

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.8.0')
BEGIN
    PRINT 'Already at v2.8.0; nothing to do.';
    SET NOEXEC ON;
END
GO

IF EXISTS (SELECT 1 FROM [dbo].[SampleCollectionKind] WHERE [SampleCollectionKind_ID] = 6)
   OR EXISTS (SELECT 1 FROM [dbo].[Procedures] WHERE [Procedure_ID] = 4)
   OR EXISTS (SELECT 1 FROM [dbo].[OperationKind] WHERE [OperationKind_ID] = 8)
   OR EXISTS (SELECT 1 FROM [dbo].[ProcedureKind] WHERE [ProcedureKind_ID] = 6)
BEGIN
    RAISERROR('SampleCollectionKind 6, Procedures 4, ProcedureKind 6 or OperationKind 8 is already in use; free those ids before migrating to v2.8.0.', 16, 1);
    SET NOEXEC ON;
END
GO

IF EXISTS (SELECT 1 FROM [dbo].[EventKind] WHERE ([EventKind_ID] = 16 AND [Name] <> N'WeatherEvent') OR ([EventKind_ID] = 17 AND [Name] <> N'Failure') OR ([Name] = N'WeatherEvent' AND [EventKind_ID] <> 16) OR ([Name] = N'Failure' AND [EventKind_ID] <> 17))
BEGIN
    RAISERROR('EventKind 16 or 17, or the names WeatherEvent or Failure, are already in use by other kinds; resolve them before migrating to v2.8.0.', 16, 1);
    SET NOEXEC ON;
END
GO

IF EXISTS (SELECT 1 FROM [dbo].[Sample] WHERE [SamplingPoint_ID] IS NOT NULL AND [SampleKind_ID] IN (2, 3, 4))
BEGIN
    RAISERROR('Synthetic, master standard or derived standard samples with a sampling point exist; v2.8.0 allows none for those kinds. Clear their SamplingPoint_ID, then migrate again.', 16, 1);
    SET NOEXEC ON;
END
GO

IF EXISTS (SELECT 1 FROM [dbo].[Event] GROUP BY [EventKind_ID], [Channel_ID], [Equipment_ID], [SignalInterface_ID], [DataAcquisitionSystem_ID], [SamplingPoint_ID], [ProcessUnit_ID], [Site_ID], [Campaign_ID], [EventDateTimeStart] HAVING COUNT(*) > 1)
BEGIN
    RAISERROR('Events with the same kind, target and start time exist; v2.8.0 allows one. Delete the duplicates, then migrate again.', 16, 1);
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

-- An error rolls everything back, but some clients go on to the next batch: the
-- check after each one stops the rest from running outside the transaction.

CREATE TABLE [dbo].[CalibrationCurve] (
    [CalibrationCurve_ID] INT IDENTITY(1,1) NOT NULL,
    [Event_ID] INT NOT NULL,
    [Channel_ID] INT NOT NULL,
    [InputUnit_ID] INT NOT NULL,
    [InputMin] FLOAT,
    [InputMax] FLOAT,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CalibrationCurve] PRIMARY KEY ([CalibrationCurve_ID]),
    CONSTRAINT [UQ_CalibrationCurve_EventChannel] UNIQUE ([Event_ID], [Channel_ID]),
    CONSTRAINT [CK_CalibrationCurve_Range] CHECK ([InputMin] IS NULL OR [InputMax] IS NULL OR [InputMin] < [InputMax])
);

CREATE TABLE [dbo].[CalibrationCurveCoefficient] (
    [CalibrationCurve_ID] INT NOT NULL,
    [Power] INT NOT NULL,
    [Value] FLOAT NOT NULL,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CalibrationCurveCoefficient] PRIMARY KEY ([CalibrationCurve_ID], [Power]),
    CONSTRAINT [CK_CalibrationCurveCoefficient_Power] CHECK ([Power] >= 0)
);

CREATE TABLE [dbo].[CalibrationReading] (
    [CalibrationReading_ID] INT IDENTITY(1,1) NOT NULL,
    [Event_ID] INT NOT NULL,
    [Channel_ID] INT NOT NULL,
    [ReferenceObservation_ID] INT,
    [AsFoundValue] FLOAT NOT NULL,
    [AsLeftValue] FLOAT,
    [RawSignal] FLOAT,
    [RawSignalUnit_ID] INT,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CalibrationReading] PRIMARY KEY ([CalibrationReading_ID]),
    CONSTRAINT [UQ_CalibrationReading_Reference] UNIQUE ([Event_ID], [Channel_ID], [ReferenceObservation_ID]),
    CONSTRAINT [CK_CalibrationReading_RawSignal] CHECK (([RawSignal] IS NULL AND [RawSignalUnit_ID] IS NULL) OR ([RawSignal] IS NOT NULL AND [RawSignalUnit_ID] IS NOT NULL))
);

CREATE TABLE [dbo].[SampleKindSamplingPoint] (
    [SampleKind_ID] INT NOT NULL,
    [HasSamplingPoint] BIT NOT NULL,
    CONSTRAINT [PK_SampleKindSamplingPoint] PRIMARY KEY ([SampleKind_ID], [HasSamplingPoint])
);

ALTER TABLE [dbo].[LabAnalysis] ADD [Equipment_ID] INT;

ALTER TABLE [dbo].[LabExperiment] ADD [Event_ID] INT;

ALTER TABLE [dbo].[ProcessingStep] ADD [MethodParametersHash] AS (CAST(HASHBYTES('SHA2_256', [MethodParameters]) AS VARBINARY(32))) PERSISTED;

ALTER TABLE [dbo].[ProcessingStep] ADD CONSTRAINT [CK_ProcessingStep_ReconstructionRecipe] CHECK ([OperationKind_ID] <> 8 OR ([MethodName] IS NOT NULL AND [MethodParameters] IS NOT NULL));

ALTER TABLE [dbo].[Sample] ADD [Identifier] NVARCHAR(100);

ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [UQ_Sample_Identity];

ALTER TABLE [dbo].[Sample] ALTER COLUMN [SamplingPoint_ID] INT NULL;

ALTER TABLE [dbo].[AnalysisSeries] ALTER COLUMN [SamplingPoint_ID] INT NULL;

ALTER TABLE [dbo].[Sample] ADD [HasSamplingPoint] AS (CAST(CASE WHEN [SamplingPoint_ID] IS NULL THEN 0 ELSE 1 END AS BIT)) PERSISTED NOT NULL;

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE UNIQUE INDEX [UQ_LabExperiment_Event] ON [dbo].[LabExperiment] ([Event_ID]) WHERE [Event_ID] IS NOT NULL;

CREATE UNIQUE INDEX [UQ_Event_Identity] ON [dbo].[Event] ([EventKind_ID], [Channel_ID], [Equipment_ID], [SignalInterface_ID], [DataAcquisitionSystem_ID], [SamplingPoint_ID], [ProcessUnit_ID], [Site_ID], [Campaign_ID], [EventDateTimeStart]);

CREATE UNIQUE INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep] ([MethodName], [MethodParametersHash]) WHERE [OperationKind_ID] = 8;

CREATE UNIQUE INDEX [UQ_Sample_MasterStandardLot] ON [dbo].[Sample] ([Identifier], [SampleKind_ID]) WHERE [SampleKind_ID] = 3 AND [Identifier] IS NOT NULL;

CREATE INDEX [IX_CalibrationCurve_Channel] ON [dbo].[CalibrationCurve] ([Channel_ID], [Event_ID]);

CREATE INDEX [IX_CalibrationCurve_OrgId] ON [dbo].[CalibrationCurve] ([OrgId]);

CREATE INDEX [IX_CalibrationCurveCoefficient_OrgId] ON [dbo].[CalibrationCurveCoefficient] ([OrgId]);

CREATE INDEX [IX_CalibrationReading_Event] ON [dbo].[CalibrationReading] ([Event_ID]);

CREATE INDEX [IX_CalibrationReading_Channel] ON [dbo].[CalibrationReading] ([Channel_ID], [Event_ID]);

CREATE INDEX [IX_CalibrationReading_OrgId] ON [dbo].[CalibrationReading] ([OrgId]);

ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [UQ_Sample_Identity] UNIQUE ([SamplingPoint_ID], [SampleDateTimeStart], [SampleKind_ID], [Replicate], [ParentSample_ID], [Identifier]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [CK_Sample_KindOrSamplingPoint] CHECK ([SamplingPoint_ID] IS NOT NULL OR [SampleKind_ID] IS NOT NULL);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

INSERT INTO [dbo].[SampleKindSamplingPoint] ([SampleKind_ID], [HasSamplingPoint]) VALUES (1, 1), (2, 0), (3, 0), (4, 0), (5, 0), (5, 1);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_SampleKindSamplingPoint] FOREIGN KEY ([SampleKind_ID], [HasSamplingPoint]) REFERENCES [dbo].[SampleKindSamplingPoint] ([SampleKind_ID], [HasSamplingPoint]);

ALTER TABLE [dbo].[SampleKindSamplingPoint] ADD CONSTRAINT [FK_SampleKindSamplingPoint_SampleKind_ID] FOREIGN KEY ([SampleKind_ID]) REFERENCES [dbo].[SampleKind] ([SampleKind_ID]);

ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [FK_LabExperiment_Event_ID] FOREIGN KEY ([Event_ID]) REFERENCES [dbo].[Event] ([Event_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_Equipment_ID] FOREIGN KEY ([Equipment_ID]) REFERENCES [dbo].[Equipment] ([Equipment_ID]);

ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_Event_ID] FOREIGN KEY ([Event_ID]) REFERENCES [dbo].[Event] ([Event_ID]);

ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);

ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_InputUnit_ID] FOREIGN KEY ([InputUnit_ID]) REFERENCES [dbo].[Unit] ([Unit_ID]);

ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[CalibrationCurveCoefficient] ADD CONSTRAINT [FK_CalibrationCurveCoefficient_CalibrationCurve_ID] FOREIGN KEY ([CalibrationCurve_ID]) REFERENCES [dbo].[CalibrationCurve] ([CalibrationCurve_ID]);

ALTER TABLE [dbo].[CalibrationCurveCoefficient] ADD CONSTRAINT [FK_CalibrationCurveCoefficient_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_Event_ID] FOREIGN KEY ([Event_ID]) REFERENCES [dbo].[Event] ([Event_ID]);

ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);

ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_ReferenceObservation_ID] FOREIGN KEY ([ReferenceObservation_ID]) REFERENCES [dbo].[Observation] ([Observation_ID]);

ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_RawSignalUnit_ID] FOREIGN KEY ([RawSignalUnit_ID]) REFERENCES [dbo].[Unit] ([Unit_ID]);

ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

SET IDENTITY_INSERT [dbo].[SampleCollectionKind] ON;
INSERT INTO [dbo].[SampleCollectionKind] ([SampleCollectionKind_ID], [Name], [Description]) VALUES (6, N'In situ', N'Measured in place by an instrument at the sampling point; the measured medium is not taken away');
SET IDENTITY_INSERT [dbo].[SampleCollectionKind] OFF;

SET IDENTITY_INSERT [dbo].[ProcedureKind] ON;
INSERT INTO [dbo].[ProcedureKind] ([ProcedureKind_ID], [Name], [Description]) VALUES (6, N'Reference value certification', N'How the value of a reference standard was established, as stated on its certificate of analysis');
SET IDENTITY_INSERT [dbo].[ProcedureKind] OFF;

SET IDENTITY_INSERT [dbo].[Procedures] ON;
INSERT INTO [dbo].[Procedures] ([Procedure_ID], [ProcedureName], [ProcedureKind_ID], [Description]) VALUES (4, N'Manufacturer certificate', 6, N'Value certified by the manufacturer of a reference standard, as printed on its certificate of analysis');
SET IDENTITY_INSERT [dbo].[Procedures] OFF;

UPDATE [dbo].[EventKind] SET [Description] = N'Comparison of a sensor''s output against a reference value (a standard, a grab sample or a reference meter), with or without recorded acceptance criteria; nothing is adjusted' WHERE [EventKind_ID] = 7;
UPDATE [dbo].[EventKind] SET [Description] = N'Functional check of an instrument under controlled conditions (bench test, simulated or injected signal) against its specification, not against a process reference' WHERE [EventKind_ID] = 8;

INSERT INTO [dbo].[OperationKind] ([OperationKind_ID], [Name], [Description]) VALUES (8, N'AdjustmentReversal', N'Adjustments made at calibration undone, restoring the signal as it would have read without them');

SET IDENTITY_INSERT [dbo].[EventKind] ON;
INSERT INTO [dbo].[EventKind] ([EventKind_ID], [Name], [Description])
SELECT v.[EventKind_ID], v.[Name], v.[Description] FROM (VALUES
    (16, N'WeatherEvent', N'Rainfall, snowmelt or other weather affecting the plant''s inflow or operation'),
    (17, N'Failure', N'Unplanned loss of function of a device, interface or system node')
) AS v([EventKind_ID], [Name], [Description])
WHERE NOT EXISTS (SELECT 1 FROM [dbo].[EventKind] e WHERE e.[EventKind_ID] = v.[EventKind_ID]);
SET IDENTITY_INSERT [dbo].[EventKind] OFF;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurve],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurve] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurve] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurveCoefficient],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurveCoefficient] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurveCoefficient] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationReading],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationReading] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationReading] AFTER UPDATE');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description]) VALUES (N'2.8.0', N'Calibration and validation: calibration readings and curves on events; standards and in situ measurements without a sampling point; lab analyses linked to equipment and lab experiments to events; reconstructed series identified by their recipe. A channel''s parent is only the value channel a sub-signal accompanies. EventKind gains WeatherEvent and Failure. Each login is linked to its person in every organization it belongs to.');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- ----------------------------------------------------------------------------
-- Channel parents: ParentChannel_ID names only the Value channel that a Status,
-- Alarm or Uncertainty channel accompanies, on the same signal interface.
-- Derivation is recorded by ProducedByStep_ID and ProcessingLineage alone, so a
-- derived channel's parent is cleared once its parent is an input edge of its
-- step (inserted where missing). Refuses to run while any other channel has a
-- parent that does not fit; nothing is changed then.
-- Row-level security is switched off for this block (the edges are written for
-- every organization) and back on at its end.
-- ----------------------------------------------------------------------------
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (
    SELECT 1 FROM [dbo].[Channel] c
    WHERE c.[ParentChannel_ID] IS NOT NULL
      AND c.[ProducedByStep_ID] IS NULL
      AND NOT (
          c.[ChannelKind_ID] <> 1
          AND c.[SignalInterface_ID] IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM [dbo].[Channel] p
              WHERE p.[Stream_ID] = c.[ParentChannel_ID]
                AND p.[SignalInterface_ID] = c.[SignalInterface_ID]
                AND p.[ChannelKind_ID] = 1
          )
      )
)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Channels have a parent but are not sub-signals of a value channel on the same signal interface (a Value channel with a parent and no processing step, or a parent that is not a Value channel of the same interface); v2.8.0 allows a parent only for Status, Alarm and Uncertainty channels. Clear or correct their ParentChannel_ID, then migrate again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

INSERT INTO [dbo].[ProcessingLineage] ([ProcessingStep_ID], [Stream_ID], [OrgId])
SELECT c.[ProducedByStep_ID], c.[ParentChannel_ID], c.[OrgId]
FROM [dbo].[Channel] c
WHERE c.[ProducedByStep_ID] IS NOT NULL
  AND c.[ParentChannel_ID] IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM [dbo].[ProcessingLineage] l
      WHERE l.[ProcessingStep_ID] = c.[ProducedByStep_ID] AND l.[Stream_ID] = c.[ParentChannel_ID]
  )
GROUP BY c.[ProducedByStep_ID], c.[ParentChannel_ID], c.[OrgId];

UPDATE [dbo].[Channel] SET [ParentChannel_ID] = NULL
WHERE [ProducedByStep_ID] IS NOT NULL AND [ParentChannel_ID] IS NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Channel] ADD [ParentChannelKind_ID] AS (CAST(CASE WHEN [ParentChannel_ID] IS NULL THEN NULL ELSE 1 END AS INT)) PERSISTED;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [FK_Channel_ParentChannel_ID];

ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [UQ_Channel_ParentTarget] UNIQUE ([Stream_ID], [SignalInterface_ID], [ChannelKind_ID]);

ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [CK_Channel_ParentIsSubSignal] CHECK ([ParentChannel_ID] IS NULL OR ([ChannelKind_ID] <> 1 AND [ProducedByStep_ID] IS NULL AND [SignalInterface_ID] IS NOT NULL));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_ParentChannel] FOREIGN KEY ([ParentChannel_ID], [SignalInterface_ID], [ParentChannelKind_ID]) REFERENCES [dbo].[Channel] ([Stream_ID], [SignalInterface_ID], [ChannelKind_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- ----------------------------------------------------------------------------
-- Channel origin and identity. Every channel is on a signal interface or
-- produced by a processing step. A produced channel is not a tag: its TagName is
-- cleared (its name is composed from its parameter and its step's name), and
-- it is identified by (step, parameter, kind). A step consumes a given stream
-- once. Refuses to run, changing nothing, while the data breaks one of these.
-- Row-level security is switched off for this block and back on at its end.
-- ----------------------------------------------------------------------------
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM [dbo].[Channel] WHERE [SignalInterface_ID] IS NULL AND [ProducedByStep_ID] IS NULL)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('Channels exist that are neither on a signal interface nor produced by a processing step; v2.8.0 requires one or the other. Give them a signal interface or delete them, then migrate again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (
    SELECT 1 FROM [dbo].[Channel] WHERE [ProducedByStep_ID] IS NOT NULL
    GROUP BY [ProducedByStep_ID], [Parameter_ID], [ChannelKind_ID] HAVING COUNT(*) > 1
)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('A processing step produced several channels for the same parameter and channel kind; v2.8.0 allows one per step, parameter and kind. Delete the duplicates, then migrate again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (
    SELECT 1 FROM [dbo].[ProcessingLineage]
    GROUP BY [ProcessingStep_ID], [Stream_ID] HAVING COUNT(*) > 1
)
BEGIN
    ROLLBACK TRANSACTION;
    RAISERROR('A processing step has the same input stream recorded more than once in ProcessingLineage; v2.8.0 allows one edge per step and stream. Delete the duplicate edges, then migrate again. Nothing was changed.', 16, 1);
    SET NOEXEC ON;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DROP INDEX [UQ_Channel_SignalStream] ON [dbo].[Channel];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Channel] ALTER COLUMN [TagName] NVARCHAR(200) NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

UPDATE [dbo].[Channel] SET [TagName] = NULL WHERE [ProducedByStep_ID] IS NOT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

EXEC sp_refreshview N'dbo.vw_ChannelResolved';
EXEC sp_refreshview N'dbo.vw_UnlinkedChannels';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [CK_Channel_HasOrigin] CHECK ([SignalInterface_ID] IS NOT NULL OR [ProducedByStep_ID] IS NOT NULL);
ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [CK_Channel_TagIffNotDerived] CHECK (([ProducedByStep_ID] IS NULL AND [TagName] IS NOT NULL) OR ([ProducedByStep_ID] IS NOT NULL AND [TagName] IS NULL));
CREATE UNIQUE INDEX [UQ_Channel_SignalStream] ON [dbo].[Channel] ([SignalInterface_ID], [TagName], [Parameter_ID], [DataProvenanceKind_ID]) WHERE [ProducedByStep_ID] IS NULL;
CREATE UNIQUE INDEX [UQ_Channel_StepOutput] ON [dbo].[Channel] ([ProducedByStep_ID], [Parameter_ID], [ChannelKind_ID]) WHERE [ProducedByStep_ID] IS NOT NULL;
ALTER TABLE [dbo].[ProcessingLineage] ADD CONSTRAINT [UQ_ProcessingLineage_StepStream] UNIQUE ([ProcessingStep_ID], [Stream_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- ============================================================================
-- Each login is linked to the person it is in every organization it joined.
-- Self-contained: touches only UserAccount, Person and Membership. Row-level
-- security filters every login, so the policy is off for this block.
-- An account takes its first and last name from the one person in its
-- organizations that carries its e-mail address; an account for which that
-- cannot be said unambiguously stops the migration, and so do two people of
-- one organization sharing an address. A membership takes the organization's
-- person with the account's e-mail, or gets a new person made from the
-- account's names.
-- ============================================================================
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM [dbo].[Person] WHERE [Email] IS NOT NULL GROUP BY [OrgId], [Email] HAVING COUNT(*) > 1)
BEGIN
    DECLARE @shared NVARCHAR(MAX) = (
        SELECT STRING_AGG(CAST([Email] AS NVARCHAR(MAX)), N', ') FROM (
            SELECT DISTINCT [Email] FROM [dbo].[Person] WHERE [Email] IS NOT NULL
            GROUP BY [OrgId], [Email] HAVING COUNT(*) > 1
        ) d);
    ROLLBACK TRANSACTION;
    RAISERROR('More than one person of an organization has the same e-mail address (%s); v2.8.0 allows one. Merge or correct them, then migrate again. Nothing was changed.', 16, 1, @shared);
    SET NOEXEC ON;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[UserAccount] ADD [FirstName] NVARCHAR(255) NULL, [LastName] NVARCHAR(100) NULL;

ALTER TABLE [dbo].[Person] ALTER COLUMN [Email] NVARCHAR(255) NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

UPDATE ua SET [FirstName] = p.[FirstName], [LastName] = p.[LastName]
FROM [dbo].[UserAccount] ua
JOIN [dbo].[Membership] m ON m.[UserAccount_ID] = ua.[UserAccount_ID]
JOIN [dbo].[Person] p ON p.[OrgId] = m.[Organization_ID] AND p.[Email] = ua.[Email]
WHERE NULLIF(LTRIM(RTRIM(p.[FirstName])), N'') IS NOT NULL
  AND NULLIF(LTRIM(RTRIM(p.[LastName])), N'') IS NOT NULL
  AND (
      SELECT COUNT(*) FROM [dbo].[Membership] m2
      JOIN [dbo].[Person] p2 ON p2.[OrgId] = m2.[Organization_ID] AND p2.[Email] = ua.[Email]
      WHERE m2.[UserAccount_ID] = ua.[UserAccount_ID]
  ) = 1;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM [dbo].[UserAccount] WHERE [FirstName] IS NULL OR [LastName] IS NULL)
BEGIN
    DECLARE @unnamed NVARCHAR(MAX) = (
        SELECT STRING_AGG(CAST([Email] AS NVARCHAR(MAX)), N', ') FROM [dbo].[UserAccount]
        WHERE [FirstName] IS NULL OR [LastName] IS NULL);
    ROLLBACK TRANSACTION;
    RAISERROR('These accounts have no first and last name to take from a person: %s. Give exactly one person in each account''s organizations the account''s e-mail address, a first name and a last name, then migrate again. Nothing was changed.', 16, 1, @unnamed);
    SET NOEXEC ON;
END
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[UserAccount] ALTER COLUMN [FirstName] NVARCHAR(255) NOT NULL;

ALTER TABLE [dbo].[UserAccount] ALTER COLUMN [LastName] NVARCHAR(100) NOT NULL;

ALTER TABLE [dbo].[UserAccount] DROP COLUMN [FullName];

ALTER TABLE [dbo].[Person] ADD CONSTRAINT [UQ_Person_Person_Org] UNIQUE ([Person_ID], [OrgId]);

CREATE UNIQUE INDEX [UQ_Person_Org_Email] ON [dbo].[Person] ([OrgId], [Email]) WHERE [Email] IS NOT NULL;

ALTER TABLE [dbo].[Membership] ADD [Person_ID] INT NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

INSERT INTO [dbo].[Person] ([FirstName], [LastName], [Email], [IsActive], [OrgId])
SELECT ua.[FirstName], ua.[LastName], ua.[Email], 1, m.[Organization_ID]
FROM [dbo].[Membership] m
JOIN [dbo].[UserAccount] ua ON ua.[UserAccount_ID] = m.[UserAccount_ID]
WHERE NOT EXISTS (
    SELECT 1 FROM [dbo].[Person] p WHERE p.[OrgId] = m.[Organization_ID] AND p.[Email] = ua.[Email]
);

UPDATE m SET [Person_ID] = p.[Person_ID]
FROM [dbo].[Membership] m
JOIN [dbo].[UserAccount] ua ON ua.[UserAccount_ID] = m.[UserAccount_ID]
JOIN [dbo].[Person] p ON p.[OrgId] = m.[Organization_ID] AND p.[Email] = ua.[Email];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Membership] ALTER COLUMN [Person_ID] INT NOT NULL;

ALTER TABLE [dbo].[Membership] ADD CONSTRAINT [UQ_Membership_Person] UNIQUE ([Person_ID]);

ALTER TABLE [dbo].[Membership] ADD CONSTRAINT [FK_Membership_Person_Org] FOREIGN KEY ([Person_ID], [Organization_ID]) REFERENCES [dbo].[Person] ([Person_ID], [OrgId]);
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
