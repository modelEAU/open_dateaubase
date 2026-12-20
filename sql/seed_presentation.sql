-- ============================================================
-- Presentation seed (seed_presentation.sql)
--
-- Builds on seed_demo.sql (same TEST_ pilot site, persons, sampling points,
-- Ops campaign, turbidity sensor TEST_Turb-001 and its signal interface) and
-- adds a two-year history for one turbidity signal:
--
--   Equipment TEST_Turb-001   influent -> primary effluent -> aerobic outlet,
--                             swapped out on the aerobic outlet wire, then
--                             reconditioned and re-wired at the final effluent
--   Equipment TEST_Turb-002   takes over the aerobic outlet wire (same signal
--                             interface, same channel and tag)
--   Channel TEST_Turb-001/Turbidity       2024-12-01 -> 2026-11-20, 6-hourly
--                                         (the demo's hourly Apr-Jun 2026 run stays)
--   Channel TEST_Turb-001/Turbidity-FE    2026-07-15 -> 2026-11-20, 2-hourly
--   Channel ...::fault_flag               0/1 z-score fault flag on the raw channel
--   Equipment TEST_Sonde-01   multiparameter sonde at the aerobic outlet: one
--                             wire, three channels (DO, pH, temperature)
--
-- plus calibration / cleaning / validation events, events filed on every level
-- a stream can sit in, one annotation of each kind and point-level quality flags.
-- Everything is looked up by name from seed_demo.sql; nothing relies on IDs.
-- ============================================================
SET NOCOUNT ON;

-- ------------------------------------------------------------
-- Lookups (seed_demo.sql)
-- ------------------------------------------------------------
DECLARE @SiteID INT = (SELECT [Site_ID] FROM [dbo].[Site] WHERE [Name] = N'TEST_pilEAUte WWTP');
DECLARE @SP_Influent INT = (SELECT [SamplingPoint_ID] FROM [dbo].[SamplingPoint] WHERE [Site_ID] = @SiteID AND [SamplingPoint] = N'TEST_ Influent');
DECLARE @SP_PrimEff INT = (SELECT [SamplingPoint_ID] FROM [dbo].[SamplingPoint] WHERE [Site_ID] = @SiteID AND [SamplingPoint] = N'TEST_ Primary effluent');
DECLARE @SP_AerobicOut INT = (SELECT [SamplingPoint_ID] FROM [dbo].[SamplingPoint] WHERE [Site_ID] = @SiteID AND [SamplingPoint] = N'TEST_ Aerobic zone outlet');
DECLARE @SP_FinalEff INT = (SELECT [SamplingPoint_ID] FROM [dbo].[SamplingPoint] WHERE [Site_ID] = @SiteID AND [SamplingPoint] = N'TEST_ Final effluent');
DECLARE @PU_AX220 INT = (SELECT [ProcessUnit_ID] FROM [dbo].[ProcessUnit] WHERE [Site_ID] = @SiteID AND [Tag] = N'AX-220');
DECLARE @CampOpsID INT = (SELECT [Campaign_ID] FROM [dbo].[Campaign] WHERE [Name] = N'TEST_ Routine Operations 2026');
DECLARE @PersonProfID INT = (SELECT [Person_ID] FROM [dbo].[Person] WHERE [LastName] = N'Vigneron');
DECLARE @PersonPhDID INT = (SELECT [Person_ID] FROM [dbo].[Person] WHERE [LastName] = N'Tremblay');
DECLARE @PersonTechID INT = (SELECT [Person_ID] FROM [dbo].[Person] WHERE [LastName] = N'Bergeron');
DECLARE @DAS_ID INT = (SELECT [DataAcquisitionSystem_ID] FROM [dbo].[DataAcquisitionSystem] WHERE [Name] = N'TEST_ pilEAUte basestation');
DECLARE @SI_ID INT = (SELECT [SignalInterface_ID] FROM [dbo].[SignalInterface] WHERE [DataAcquisitionSystem_ID] = @DAS_ID AND [Name] = N'TEST_ basestation-SI-01');
DECLARE @EQ1 INT = (SELECT [Equipment_ID] FROM [dbo].[Equipment] WHERE [Identifier] = N'TEST_Turb-001');
DECLARE @EM_Turb INT = (SELECT [EquipmentModel_ID] FROM [dbo].[EquipmentModel] WHERE [EquipmentModel] = N'SOLITAX sc' AND [Manufacturer] = N'Hach');
DECLARE @CH_Turb INT = (SELECT [Stream_ID] FROM [dbo].[Channel] WHERE [SignalInterface_ID] = @SI_ID AND [TagName] = N'TEST_Turb-001/Turbidity' AND [ProducedByStep_ID] IS NULL);
DECLARE @UnitNone INT = (SELECT [Unit_ID] FROM [dbo].[Unit] WHERE [Unit] = N'-');

-- ------------------------------------------------------------
-- Campaign: influent characterisation, one year before routine operations
-- ------------------------------------------------------------
DECLARE @CampAID INT;
INSERT INTO [dbo].[Campaign] ([CampaignKind_ID], [Name], [Description], [CampaignStartDateTime], [CampaignEndDateTime], [ResponsiblePerson_ID])
VALUES (1, N'TEST_ Influent Characterisation 2025',
        N'TEST campaign - one year of influent and primary effluent turbidity to characterise dry- and wet-weather loading',
        '2024-12-01T00:00:00', '2026-01-01T00:00:00', @PersonPhDID);
SET @CampAID = SCOPE_IDENTITY();

INSERT INTO [dbo].[CampaignSamplingLocation] ([Campaign_ID], [SamplingPoint_ID], [Role])
VALUES (@CampAID, @SP_Influent, N'Inlet'), (@CampAID, @SP_PrimEff, N'After primary treatment');

-- ------------------------------------------------------------
-- Second sensor, second wire, second channel
-- ------------------------------------------------------------
DECLARE @EQ2 INT, @SI2_ID INT, @CH_FE INT;

INSERT INTO [dbo].[Equipment] ([EquipmentModel_ID], [Identifier], [SerialNumber], [Owner])
VALUES (@EM_Turb, N'TEST_Turb-002', N'T002-2026', N'modelEAU Lab');
SET @EQ2 = SCOPE_IDENTITY();

UPDATE [dbo].[Equipment] SET [PurchaseDate] = '2024-11-15' WHERE [Equipment_ID] = @EQ1;
UPDATE [dbo].[Equipment] SET [PurchaseDate] = '2026-06-15' WHERE [Equipment_ID] = @EQ2;

INSERT INTO [dbo].[SignalInterface] ([DataAcquisitionSystem_ID], [Name], [Manufacturer])
VALUES (@DAS_ID, N'TEST_ basestation-SI-02', N'monEAU');
SET @SI2_ID = SCOPE_IDENTITY();

INSERT INTO [dbo].[Stream] ([StreamKind_ID]) VALUES (1); SET @CH_FE = SCOPE_IDENTITY();
INSERT INTO [dbo].[Channel] ([Stream_ID], [SignalInterface_ID], [TagName], [Parameter_ID], [DataProvenanceKind_ID], [ValueKind_ID], [Unit_ID])
VALUES (@CH_FE, @SI2_ID, N'TEST_Turb-001/Turbidity-FE', 9, 1, 1, 2);
INSERT INTO [dbo].[ChannelTrait] ([Stream_ID], [OperationKind_ID]) VALUES (@CH_FE, 1);

-- ------------------------------------------------------------
-- Wiring history
--   SI-01: Turb-001 from commissioning until it is replaced, then Turb-002
--   SI-02: Turb-001 again once it has been reconditioned
-- ------------------------------------------------------------
UPDATE [dbo].[EquipmentWiringHistory]
SET [ValidFrom] = '2024-12-01T08:00:00', [ValidTo] = '2026-07-01T08:00:00',
    [Note] = N'Replaced by TEST_Turb-002 after drift that cleaning did not remove'
WHERE [Equipment_ID] = @EQ1 AND [ValidTo] IS NULL;

INSERT INTO [dbo].[EquipmentWiringHistory] ([Equipment_ID], [SignalInterface_ID], [ValidFrom], [ValidTo], [Note])
VALUES (@EQ2, @SI_ID, '2026-07-01T08:00:00', NULL, N'Takes over the signal interface and tag of TEST_Turb-001'),
       (@EQ1, @SI2_ID, '2026-07-15T09:00:00', NULL, N'Reconditioned, re-wired on the second basestation interface');

-- ------------------------------------------------------------
-- Location history of Turb-001 (influent -> primary effluent -> aerobic outlet
-- -> final effluent) and of Turb-002 (aerobic outlet)
-- ------------------------------------------------------------
UPDATE [dbo].[EquipmentLocationHistory]
SET [ValidFrom] = '2026-01-02T09:00:00', [ValidTo] = '2026-07-01T08:00:00'
WHERE [Equipment_ID] = @EQ1 AND [ValidTo] IS NULL;

INSERT INTO [dbo].[EquipmentLocationHistory] ([Equipment_ID], [SamplingPoint_ID], [ValidFrom], [ValidTo], [Campaign_ID], [Notes])
VALUES (@EQ1, @SP_Influent,  '2024-12-01T08:00:00', '2025-06-30T15:00:00', @CampAID, N'Raw influent channel, after the screens'),
       (@EQ1, @SP_PrimEff,   '2025-06-30T15:00:00', '2026-01-02T09:00:00', @CampAID, N'Primary settling basin effluent weir'),
       (@EQ2, @SP_AerobicOut,'2026-07-01T08:00:00', NULL,                  @CampOpsID, N'Replaces TEST_Turb-001 at the aerobic outlet'),
       (@EQ1, @SP_FinalEff,  '2026-07-15T09:00:00', NULL,                  @CampOpsID, N'Reconditioned unit, final effluent');

-- Campaign membership of the two probes
INSERT INTO [dbo].[CampaignEquipment] ([Campaign_ID], [Equipment_ID], [Role])
VALUES (@CampAID, @EQ1, N'Turbidity probe'),
       (@CampOpsID, @EQ1, N'Turbidity probe'),
       (@CampOpsID, @EQ2, N'Turbidity probe');

-- ------------------------------------------------------------
-- Raw turbidity, Turb-001 / Turb-002 on SI-01: 2024-12-01 -> 2026-11-20, 6-hourly
-- (the demo's hourly 2026-04-01 -> 2026-06-10 run is left as is)
-- Level follows the sensor's location; storms, a bypass, an air exposure,
-- fouling drift before the swap and three spikes are written into the signal.
-- ------------------------------------------------------------
CREATE TABLE #raw (i INT PRIMARY KEY, ts DATETIME2(7) NOT NULL, val FLOAT NULL, q INT NOT NULL);

WITH n AS (SELECT 0 AS i UNION ALL SELECT i + 1 FROM n WHERE i < 2879)
INSERT INTO #raw (i, ts, q)
SELECT i, DATEADD(HOUR, 6 * i, '2024-12-01T00:00:00'), 1 FROM n OPTION (MAXRECURSION 0);

DELETE FROM #raw WHERE ts >= '2026-04-01T00:00:00' AND ts < '2026-06-10T00:00:00';

UPDATE r
SET val =
      b.base
    + b.amp * SIN((DATEPART(HOUR, r.ts) - 8) / 24.0 * 2 * PI())
    + 0.3 * b.amp * SIN(DATEDIFF(DAY, '2024-12-01T00:00:00', r.ts) * 0.21)
    + 0.2 * b.amp * (SIN(r.i * 12.9898) * 43758.5453 - FLOOR(SIN(r.i * 12.9898) * 43758.5453) - 0.5)
FROM #raw r
CROSS APPLY (
    SELECT
        CASE WHEN r.ts < '2025-06-30T15:00:00' THEN 160.0
             WHEN r.ts < '2026-01-02T09:00:00' THEN 70.0
             ELSE 5.0 END AS base,
        CASE WHEN r.ts < '2025-06-30T15:00:00' THEN 45.0
             WHEN r.ts < '2026-01-02T09:00:00' THEN 18.0
             ELSE 1.0 END AS amp
) b;

-- influent channel bypassed: sensor sits in a near-stagnant side channel
UPDATE #raw SET val = val * 0.15, q = 2 WHERE ts >= '2025-03-10T06:00:00' AND ts <= '2025-03-12T18:00:00';
-- influent channel dewatered: sensor reads air
UPDATE #raw SET val = 0.2, q = 3 WHERE ts >= '2025-02-18T00:00:00' AND ts <= '2025-02-20T00:00:00';
-- storms
UPDATE #raw SET val = val * 1.8 WHERE ts >= '2025-09-12T14:00:00' AND ts <= '2025-09-13T06:00:00';
UPDATE #raw SET val = val + 2.0 WHERE ts >= '2026-08-20T14:00:00' AND ts <= '2026-08-21T06:00:00';
-- fouling drift on Turb-001 before the swap, partly recovered by a cleaning
UPDATE #raw SET val = val + 0.07 * DATEDIFF(DAY, '2026-06-10T00:00:00', ts)
WHERE ts >= '2026-06-10T00:00:00' AND ts < '2026-07-01T08:00:00';
UPDATE #raw SET val = val - 0.3 WHERE ts >= '2026-06-24T10:00:00' AND ts < '2026-07-01T08:00:00';
-- Turb-002 reads slightly higher than its predecessor
UPDATE #raw SET val = val + 0.3 WHERE ts >= '2026-07-01T08:00:00';
-- spikes
UPDATE #raw SET val = val + 45.0, q = 2 WHERE ts = '2026-08-12T12:00:00';
UPDATE #raw SET val = val + 60.0, q = 6 WHERE ts = '2026-09-03T06:00:00';
UPDATE #raw SET val = val + 38.0, q = 6 WHERE ts = '2026-10-07T18:00:00';
-- turbidity is never negative
UPDATE #raw SET val = 0.05 WHERE val < 0.05;

DECLARE @RawObs TABLE (obs_id INT, ts DATETIME2(7));
INSERT INTO [dbo].[Observation] ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID])
OUTPUT INSERTED.[Observation_ID], INSERTED.[Timestamp] INTO @RawObs (obs_id, ts)
SELECT @CH_Turb, NULL, ts, 1 FROM #raw ORDER BY i;
INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode])
SELECT o.obs_id, r.val, r.q FROM @RawObs o JOIN #raw r ON r.ts = o.ts;

DROP TABLE #raw;

-- ------------------------------------------------------------
-- Raw turbidity, reconditioned Turb-001 on SI-02: 2026-07-15 -> 2026-11-20, 2-hourly
-- ------------------------------------------------------------
CREATE TABLE #fe (i INT PRIMARY KEY, ts DATETIME2(7) NOT NULL, val FLOAT NULL);

WITH n AS (SELECT 0 AS i UNION ALL SELECT i + 1 FROM n WHERE i < 1535)
INSERT INTO #fe (i, ts)
SELECT i, DATEADD(HOUR, 2 * i, '2026-07-15T10:00:00') FROM n OPTION (MAXRECURSION 0);

UPDATE #fe
SET val = 3.5
        + 0.6 * SIN((DATEPART(HOUR, ts) - 6) / 24.0 * 2 * PI())
        + 0.3 * (SIN(i * 12.9898) * 43758.5453 - FLOOR(SIN(i * 12.9898) * 43758.5453) - 0.5)
        + CASE WHEN ts >= '2026-08-20T14:00:00' AND ts <= '2026-08-21T06:00:00' THEN 2.0 ELSE 0.0 END;

DECLARE @FeObs TABLE (obs_id INT, ts DATETIME2(7));
INSERT INTO [dbo].[Observation] ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID])
OUTPUT INSERTED.[Observation_ID], INSERTED.[Timestamp] INTO @FeObs (obs_id, ts)
SELECT @CH_FE, NULL, ts, 1 FROM #fe ORDER BY i;
INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode])
SELECT o.obs_id, f.val, 1 FROM @FeObs o JOIN #fe f ON f.ts = o.ts;

DROP TABLE #fe;

-- ------------------------------------------------------------
-- Multiparameter sonde at the aerobic outlet: one probe, one wire, three
-- channels, hourly 2026-08-01 -> 2026-09-30. On 2026-09-14 03:00-15:00 the
-- sonde hung and every channel repeated its last reading. The failure is in
-- the data but not recorded: the labels walkthrough records it.
-- ------------------------------------------------------------
DECLARE @EM_Sonde INT, @EQ_Sonde INT, @SI3_ID INT, @CH_SondeDO INT, @CH_SondePH INT, @CH_SondeT INT;

-- The model catalog is shared by every organization: reuse the model if it is there.
SET @EM_Sonde = (SELECT [EquipmentModel_ID] FROM [dbo].[EquipmentModel] WHERE [Manufacturer] = N'YSI' AND [EquipmentModel] = N'EXO2');
IF @EM_Sonde IS NULL
BEGIN
    INSERT INTO [dbo].[EquipmentModel] ([EquipmentModel], [Manufacturer], [Method])
    VALUES (N'EXO2', N'YSI', N'Multiparameter sonde: optical dissolved oxygen, pH glass electrode, thermistor');
    SET @EM_Sonde = SCOPE_IDENTITY();
    INSERT INTO [dbo].[EquipmentModelHasParameter] ([EquipmentModel_ID], [Parameter_ID]) VALUES (@EM_Sonde, 8), (@EM_Sonde, 3), (@EM_Sonde, 4);
END

INSERT INTO [dbo].[Equipment] ([EquipmentModel_ID], [Identifier], [SerialNumber], [Owner], [PurchaseDate])
VALUES (@EM_Sonde, N'TEST_Sonde-01', N'EXO-2026-17', N'modelEAU Lab', '2026-07-20');
SET @EQ_Sonde = SCOPE_IDENTITY();

INSERT INTO [dbo].[SignalInterface] ([DataAcquisitionSystem_ID], [Name], [Manufacturer])
VALUES (@DAS_ID, N'TEST_ basestation-SI-03', N'monEAU');
SET @SI3_ID = SCOPE_IDENTITY();

INSERT INTO [dbo].[Stream] ([StreamKind_ID]) VALUES (1); SET @CH_SondeDO = SCOPE_IDENTITY();
INSERT INTO [dbo].[Stream] ([StreamKind_ID]) VALUES (1); SET @CH_SondePH = SCOPE_IDENTITY();
INSERT INTO [dbo].[Stream] ([StreamKind_ID]) VALUES (1); SET @CH_SondeT = SCOPE_IDENTITY();
INSERT INTO [dbo].[Channel] ([Stream_ID], [SignalInterface_ID], [TagName], [Parameter_ID], [DataProvenanceKind_ID], [ValueKind_ID], [Unit_ID])
VALUES (@CH_SondeDO, @SI3_ID, N'TEST_Sonde-01/DO', 8, 1, 1, 1),
       (@CH_SondePH, @SI3_ID, N'TEST_Sonde-01/pH', 3, 1, 1, 3),
       (@CH_SondeT,  @SI3_ID, N'TEST_Sonde-01/Temperature', 4, 1, 1, 4);
INSERT INTO [dbo].[ChannelTrait] ([Stream_ID], [OperationKind_ID])
VALUES (@CH_SondeDO, 1), (@CH_SondePH, 1), (@CH_SondeT, 1);

INSERT INTO [dbo].[EquipmentWiringHistory] ([Equipment_ID], [SignalInterface_ID], [ValidFrom], [ValidTo], [Note])
VALUES (@EQ_Sonde, @SI3_ID, '2026-08-01T08:00:00', NULL, N'Commissioned on the third basestation interface');
INSERT INTO [dbo].[EquipmentLocationHistory] ([Equipment_ID], [SamplingPoint_ID], [ValidFrom], [ValidTo], [Campaign_ID], [Notes])
VALUES (@EQ_Sonde, @SP_AerobicOut, '2026-08-01T08:00:00', NULL, @CampOpsID, N'Beside TEST_Turb-002 at the aerobic outlet');
INSERT INTO [dbo].[CampaignEquipment] ([Campaign_ID], [Equipment_ID], [Role])
VALUES (@CampOpsID, @EQ_Sonde, N'Multiparameter sonde');

CREATE TABLE #sonde (i INT PRIMARY KEY, ts DATETIME2(7) NOT NULL, do_ FLOAT NULL, ph FLOAT NULL, tc FLOAT NULL);

WITH n AS (SELECT 0 AS i UNION ALL SELECT i + 1 FROM n WHERE i < 1454)
INSERT INTO #sonde (i, ts)
SELECT i, DATEADD(HOUR, i, '2026-08-01T09:00:00') FROM n OPTION (MAXRECURSION 0);

UPDATE #sonde
SET do_ = 2.0 + 0.6 * SIN((DATEPART(HOUR, ts) - 4) / 24.0 * 2 * PI())
            + 0.15 * (SIN(i * 12.9898) * 43758.5453 - FLOOR(SIN(i * 12.9898) * 43758.5453) - 0.5),
    ph  = 7.1 - 0.08 * SIN((DATEPART(HOUR, ts) - 14) / 24.0 * 2 * PI())
            + 0.02 * (SIN(i * 78.233) * 43758.5453 - FLOOR(SIN(i * 78.233) * 43758.5453) - 0.5),
    tc  = 21.0 - 0.06 * DATEDIFF(DAY, '2026-08-01T00:00:00', ts)
            + 0.4 * SIN((DATEPART(HOUR, ts) - 16) / 24.0 * 2 * PI());

-- the sonde hangs: every channel repeats its 02:00 reading
UPDATE s
SET do_ = f.do_, ph = f.ph, tc = f.tc
FROM #sonde s
CROSS JOIN (SELECT do_, ph, tc FROM #sonde WHERE ts = '2026-09-14T02:00:00') f
WHERE s.ts >= '2026-09-14T03:00:00' AND s.ts <= '2026-09-14T15:00:00';

DECLARE @SondeObs TABLE (obs_id INT, ts DATETIME2(7), ch INT);
INSERT INTO [dbo].[Observation] ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID])
OUTPUT INSERTED.[Observation_ID], INSERTED.[Timestamp], INSERTED.[Channel_ID] INTO @SondeObs (obs_id, ts, ch)
SELECT c.ch, NULL, s.ts, 1
FROM #sonde s CROSS JOIN (VALUES (@CH_SondeDO), (@CH_SondePH), (@CH_SondeT)) c(ch)
ORDER BY c.ch, s.i;
INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode])
SELECT o.obs_id,
       CASE o.ch WHEN @CH_SondeDO THEN s.do_ WHEN @CH_SondePH THEN s.ph ELSE s.tc END,
       1
FROM @SondeObs o JOIN #sonde s ON s.ts = o.ts;

DROP TABLE #sonde;

-- ------------------------------------------------------------
-- Fault detection (static): z-score flag over the raw channel since the swap.
-- Derived channel -> ProcessingStep -> ProcessingLineage, like the processing
-- chain in seed_demo.sql: no tag and no parent, it is named by its step. Value 1 = fault, 0 = fine.
-- ------------------------------------------------------------
DECLARE @StepFault INT, @CH_Flag INT;

INSERT INTO [dbo].[ProcessingStep] ([Name], [Description], [MethodName], [MethodVersion], [OperationKind_ID], [MethodParameters], [ExecutedDateTime], [ExecutedByPerson_ID])
VALUES (N'TEST_ Turbidity fault detection', N'Rolling z-score flag on the raw turbidity signal since the sensor swap',
        N'zscore_fault_flag', N'meteaudata 0.6.0', 2, N'{"window": 25, "threshold": 3.0}', '2026-11-21T08:15:00', @PersonPhDID);
SET @StepFault = SCOPE_IDENTITY();

INSERT INTO [dbo].[Stream] ([StreamKind_ID]) VALUES (1); SET @CH_Flag = SCOPE_IDENTITY();
INSERT INTO [dbo].[Channel] ([Stream_ID], [SignalInterface_ID], [TagName], [Parameter_ID], [DataProvenanceKind_ID], [ProducedByStep_ID], [ParentChannel_ID], [ChannelKind_ID], [ValueKind_ID], [Unit_ID])
VALUES (@CH_Flag, NULL, NULL, 9, 7, @StepFault, NULL, 2, 1, @UnitNone);
INSERT INTO [dbo].[ProcessingLineage] ([ProcessingStep_ID], [Stream_ID]) VALUES (@StepFault, @CH_Turb);
INSERT INTO [dbo].[ChannelTrait] ([Stream_ID], [OperationKind_ID]) VALUES (@CH_Flag, 2);

SELECT ts,
       CASE WHEN sd > 0 AND ABS(val - mu) / sd > 3.0 THEN 1.0 ELSE 0.0 END AS flag
INTO #flag
FROM (
    SELECT o.[Timestamp] AS ts, v.[Value] AS val,
           AVG(v.[Value])   OVER (ORDER BY o.[Timestamp] ROWS BETWEEN 12 PRECEDING AND 12 FOLLOWING) AS mu,
           STDEV(v.[Value]) OVER (ORDER BY o.[Timestamp] ROWS BETWEEN 12 PRECEDING AND 12 FOLLOWING) AS sd
    FROM [dbo].[Observation] o
    JOIN [dbo].[Value] v ON v.[Observation_ID] = o.[Observation_ID]
    WHERE o.[Channel_ID] = @CH_Turb AND o.[Timestamp] >= '2026-07-01T08:00:00'
) z;

DECLARE @FlagObs TABLE (obs_id INT, ts DATETIME2(7));
INSERT INTO [dbo].[Observation] ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID])
OUTPUT INSERTED.[Observation_ID], INSERTED.[Timestamp] INTO @FlagObs (obs_id, ts)
SELECT @CH_Flag, NULL, ts, 1 FROM #flag;
INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode])
SELECT o.obs_id, f.flag, 1 FROM @FlagObs o JOIN #flag f ON f.ts = o.ts;

DROP TABLE #flag;

-- ------------------------------------------------------------
-- Events on the equipment: calibration and cleaning (free-text notes only),
-- one validation, the swap and the move
-- ------------------------------------------------------------
INSERT INTO [dbo].[Event] ([Equipment_ID], [EventKind_ID], [EventDateTimeStart], [IsInstantaneous], [PerformedByPerson_ID], [RecordedByPerson_ID], [Notes])
VALUES
 (@EQ1,  1, '2024-11-28T10:00:00', 1, @PersonTechID, @PersonTechID, N'Bench calibration against formazin 0 / 100 / 1000 NTU before installation. Slope 1.01, no gain adjustment needed.'),
 (@EQ1, 10, '2024-12-01T08:00:00', 1, @PersonTechID, @PersonTechID, N'Installed in the influent channel after the screens, 30 cm below the low-water mark. Wired to basestation interface SI-01.'),
 (@EQ1,  2, '2025-02-11T09:30:00', 1, @PersonTechID, @PersonTechID, N'Lens and wiper cleaned: rag and grease build-up. Readings before cleaning were about 12% above the grab sample.'),
 (@EQ1,  1, '2025-05-06T10:00:00', 1, @PersonTechID, @PersonTechID, N'Two-point check at 0 and 100 NTU. Read 96 on the 100 NTU standard, gain raised by 4%.'),
 (@EQ1, 15, '2025-06-30T15:00:00', 1, @PersonTechID, @PersonTechID, N'Moved from the influent channel to the primary effluent weir. Cable re-routed, same basestation interface.'),
 (@EQ1,  2, '2025-10-20T09:00:00', 1, @PersonTechID, @PersonTechID, N'Routine cleaning at the primary effluent weir. Light biofilm on the lens, wiped clean.'),
 (@EQ1,  7, '2025-12-15T13:00:00', 1, @PersonPhDID,  @PersonPhDID,  N'Annual validation against 8 paired grab samples: R2 = 0.97, mean bias -3%. Within the acceptance criterion of 10%, data accepted.'),
 (@EQ1, 15, '2026-01-02T09:00:00', 1, @PersonTechID, @PersonTechID, N'Moved to the aerobic zone outlet after the New Year shutdown; the primary effluent campaign ended on 1 January.'),
 (@EQ1,  1, '2026-01-02T11:00:00', 1, @PersonTechID, @PersonTechID, N'Low-range two-point calibration at 0 and 10 NTU for the cleaner water at the aerobic outlet. Slope 0.99.'),
 (@EQ1,  2, '2026-03-12T09:30:00', 1, @PersonTechID, @PersonTechID, N'Lens wiped, biofilm removed. No change in the calibration.'),
 (@EQ1,  9, '2026-06-22T14:00:00', 1, @PersonTechID, @PersonTechID, N'Visual inspection: the optical window is lightly etched and a film returns within days of cleaning.'),
 (@EQ1,  2, '2026-06-24T10:00:00', 1, @PersonTechID, @PersonTechID, N'Cleaned the lens. Recovered only about 0.3 NTU of the drift seen since 10 June.'),
 (@EQ1,  5, '2026-07-01T08:00:00', 1, @PersonTechID, @PersonTechID, N'Replaced by TEST_Turb-002 on the aerobic outlet wire after drift that cleaning did not remove. Same interface, same tag.'),
 (@EQ1,  3, '2026-07-08T10:00:00', 1, @PersonTechID, @PersonTechID, N'Optical window replaced and the sensor reconditioned on the bench.'),
 (@EQ1,  1, '2026-07-14T10:00:00', 1, @PersonTechID, @PersonTechID, N'Two-point calibration at 0 and 10 NTU after reconditioning. Slope 1.00.'),
 (@EQ1, 10, '2026-07-15T09:00:00', 1, @PersonTechID, @PersonTechID, N'Reconditioned unit installed at the final effluent and wired to basestation interface SI-02.'),
 (@EQ1,  2, '2026-10-05T09:30:00', 1, @PersonTechID, @PersonTechID, N'Routine cleaning at the final effluent. Lens clean, no calibration change.'),
 (@EQ2,  1, '2026-06-29T10:00:00', 1, @PersonTechID, @PersonTechID, N'Bench calibration of the new sensor at 0 / 10 / 100 NTU. Slope 1.00.'),
 (@EQ2, 10, '2026-07-01T08:30:00', 1, @PersonTechID, @PersonTechID, N'Installed at the aerobic zone outlet in place of TEST_Turb-001.'),
 (@EQ2,  1, '2026-07-01T09:00:00', 1, @PersonTechID, @PersonTechID, N'In-situ check at 10 NTU. Reads about 0.3 NTU above the previous sensor; within specification, left unadjusted.'),
 (@EQ2,  2, '2026-09-15T09:00:00', 1, @PersonTechID, @PersonTechID, N'Routine cleaning, lens clean.'),
 (@EQ2,  1, '2026-10-20T10:00:00', 1, @PersonTechID, @PersonTechID, N'Low-range check at 0 and 10 NTU. Slope 1.00, no adjustment.');

DECLARE @EvReplace INT = (SELECT TOP 1 [Event_ID] FROM [dbo].[Event] WHERE [Equipment_ID] = @EQ1 AND [EventKind_ID] = 5 AND [EventDateTimeStart] = '2026-07-01T08:00:00');
DECLARE @EvValidate INT = (SELECT TOP 1 [Event_ID] FROM [dbo].[Event] WHERE [Equipment_ID] = @EQ1 AND [EventKind_ID] = 7 AND [EventDateTimeStart] = '2025-12-15T13:00:00');

-- ------------------------------------------------------------
-- Events on the wider context: channel, wire, logger, sampling point,
-- process unit, site, campaign. One level per row (exclusive arc).
-- ------------------------------------------------------------
INSERT INTO [dbo].[Event] ([Channel_ID], [EventKind_ID], [EventDateTimeStart], [IsInstantaneous], [PerformedByPerson_ID], [RecordedByPerson_ID], [Notes])
VALUES (@CH_Turb, 15, '2026-07-01T08:30:00', 1, @PersonTechID, @PersonTechID, N'Channel scaling checked after the sensor swap: 4-20 mA still maps to 0-100 NTU.');

INSERT INTO [dbo].[Event] ([SignalInterface_ID], [EventKind_ID], [EventDateTimeStart], [IsInstantaneous], [PerformedByPerson_ID], [RecordedByPerson_ID], [Notes])
VALUES (@SI_ID, 3, '2026-03-28T10:15:00', 1, @PersonTechID, @PersonTechID, N'Connector on the turbidity input re-seated after intermittent signal drop-outs.');

INSERT INTO [dbo].[Event] ([DataAcquisitionSystem_ID], [EventKind_ID], [EventDateTimeStart], [IsInstantaneous], [EventDateTimeEnd], [PerformedByPerson_ID], [RecordedByPerson_ID], [Notes])
VALUES (@DAS_ID, 6, '2025-11-04T10:00:00', 0, '2025-11-04T10:12:00', @PersonTechID, @PersonTechID, N'Basestation firmware updated from 3.2 to 3.4. About 12 minutes without data while it rebooted.');

INSERT INTO [dbo].[Event] ([SamplingPoint_ID], [EventKind_ID], [EventDateTimeStart], [IsInstantaneous], [EventDateTimeEnd], [PerformedByPerson_ID], [RecordedByPerson_ID], [Notes])
VALUES (@SP_Influent, 12, '2025-03-10T06:00:00', 0, '2025-03-12T18:00:00', @PersonProfID, @PersonTechID, N'Influent channel bypassed for maintenance. Flow diverted around the channel while the screens were serviced.');

INSERT INTO [dbo].[Event] ([ProcessUnit_ID], [EventKind_ID], [EventDateTimeStart], [IsInstantaneous], [EventDateTimeEnd], [PerformedByPerson_ID], [RecordedByPerson_ID], [Notes])
VALUES (@PU_AX220, 3, '2026-02-17T09:00:00', 0, '2026-02-17T12:00:00', @PersonTechID, @PersonTechID, N'Blower B-2 tripped on overload; dissolved oxygen in the aerobic zone fell below 0.5 mg/L until it was restarted.');

INSERT INTO [dbo].[Event] ([Site_ID], [EventKind_ID], [EventDateTimeStart], [IsInstantaneous], [EventDateTimeEnd], [PerformedByPerson_ID], [RecordedByPerson_ID], [Notes])
VALUES (@SiteID, 16, '2025-09-12T14:00:00', 0, '2025-09-13T06:00:00', @PersonProfID, @PersonTechID, N'Storm event: 38 mm in 6 hours. Plant switched to storm mode, primary bypass open at the peak.');
-- The 2026-08-20 storm is in the data but not recorded: the labels walkthrough records it.

INSERT INTO [dbo].[Event] ([Campaign_ID], [EventKind_ID], [EventDateTimeStart], [IsInstantaneous], [EventDateTimeEnd], [PerformedByPerson_ID], [RecordedByPerson_ID], [Notes])
VALUES (@CampAID, 15, '2025-04-22T08:00:00', 0, '2025-04-24T08:00:00', @PersonPhDID, @PersonPhDID, N'Intensive sampling: autosamplers at the influent and primary effluent, one grab every 2 hours for 48 hours.'),
       (@CampOpsID, 15, '2026-05-18T08:00:00', 1, NULL, @PersonProfID, @PersonTechID, N'Sludge age target raised from 12 to 15 days for the rest of the campaign.');

-- ------------------------------------------------------------
-- Annotations on the raw turbidity stream: one of each kind
-- (Anomaly 4, Data Quality 7, Note 8, Exclusion 9, Confirmed 10)
-- ------------------------------------------------------------
DECLARE @ObsSpike1 INT = (SELECT [Observation_ID] FROM [dbo].[Observation] WHERE [Channel_ID] = @CH_Turb AND [Timestamp] = '2026-08-12T12:00:00');
DECLARE @ObsSpike2 INT = (SELECT [Observation_ID] FROM [dbo].[Observation] WHERE [Channel_ID] = @CH_Turb AND [Timestamp] = '2026-09-03T06:00:00');

INSERT INTO [dbo].[Annotation] ([Stream_ID], [AnnotationKind_ID], [StartTime], [EndTime], [AuthorPerson_ID], [Campaign_ID], [Event_ID], [Observation_ID], [Title], [Comment])
VALUES
 (@CH_Turb, 9, '2025-02-18T00:00:00', '2025-02-20T00:00:00', @PersonTechID, @CampAID, NULL, NULL,
  N'Sensor out of water',
  N'Influent channel was dewatered for a visual inspection and the probe was reading air. Exclude these two days.'),
 (@CH_Turb, 10, '2025-07-01T00:00:00', '2025-12-15T13:00:00', @PersonPhDID, @CampAID, @EvValidate, NULL,
  N'Reviewed against lab grabs',
  N'Checked against the paired grab samples at the December validation. Bias is within 10%, so I am accepting the primary effluent record as is.'),
 (@CH_Turb, 7, '2026-06-10T00:00:00', '2026-07-01T08:00:00', @PersonTechID, @CampOpsID, @EvReplace, NULL,
  N'Slow upward drift before the swap',
  N'Readings crept up about 0.07 NTU per day from 10 June. The grab samples read lower than the sensor, and cleaning on the 24th only took off 0.3 NTU. Treat with caution; the sensor was replaced on 1 July.'),
 (@CH_Turb, 8, '2026-07-01T08:00:00', NULL, @PersonTechID, @CampOpsID, @EvReplace, NULL,
  N'TEST_Turb-002 now on this channel',
  N'Sensor swapped on the aerobic outlet wire. Expect a step of about 0.3 NTU against the old unit; that is within specification and was left uncorrected.'),
 (@CH_Turb, 4, '2026-08-12T12:00:00', NULL, @PersonTechID, @CampOpsID, NULL, @ObsSpike1,
  N'Single spike',
  N'One reading near 50 NTU with nothing matching it in dissolved oxygen or flow. Looks like a bubble or debris crossing the lens. I will check the wiper on the next visit.'),
 (@CH_Turb, 4, '2026-09-03T06:00:00', NULL, @PersonPhDID, @CampOpsID, NULL, @ObsSpike2,
  N'Second spike, same signature',
  N'Another isolated spike of about 65 NTU, one reading wide. Same signature as 12 August, so probably the same cause rather than a process upset.');

-- ------------------------------------------------------------
-- Summary
-- ------------------------------------------------------------
PRINT 'Presentation seed loaded.';
