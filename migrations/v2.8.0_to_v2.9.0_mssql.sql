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

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description]) VALUES (N'2.9.0', N'Channel and AnalysisSeries unit integrity: composite foreign keys (UnitParameter_ID, Unit_ID) -> ParameterHasUnit enforce permitted parameter-unit pairs for non-image measurement streams while exempting Image streams (ValueKind_ID = 4) and Status/Alarm channels (ChannelKind_ID IN (2, 3)).');
GO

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

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
