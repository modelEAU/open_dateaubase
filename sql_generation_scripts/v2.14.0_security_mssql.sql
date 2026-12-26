-- Row-level security: generated from schema_dictionary/tables/*.yaml
CREATE SCHEMA rls;
GO

CREATE FUNCTION rls.fn_org(@OrgId int)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int);
GO

CREATE FUNCTION rls.fn_read_Channel(@OrgId int, @Stream_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 FROM dbo.[DatasetChannel] AS dc JOIN dbo.[DatasetShare] AS s ON s.[Dataset_ID] = dc.[Dataset_ID] WHERE dc.[Channel_ID] = @Stream_ID AND dc.[OrgId] = @OrgId AND s.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO

CREATE FUNCTION rls.fn_read_Dataset(@OrgId int, @Dataset_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 FROM dbo.[DatasetShare] AS s WHERE s.[Dataset_ID] = @Dataset_ID AND s.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO

CREATE FUNCTION rls.fn_read_DatasetChannel(@OrgId int, @Dataset_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 FROM dbo.[DatasetShare] AS s WHERE s.[Dataset_ID] = @Dataset_ID AND s.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO

CREATE FUNCTION rls.fn_read_DatasetShare(@OrgId int, @Organization_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 WHERE @Organization_ID = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO

CREATE FUNCTION rls.fn_read_EquipmentModelHasProcedures(@OrgId int)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR @OrgId IS NULL;
GO

CREATE FUNCTION rls.fn_read_ImportRecipe(@OrgId int, @ImportRecipe_ID INT, @Visibility NVARCHAR(30))
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 WHERE @Visibility = N'public_template' AND CAST(SESSION_CONTEXT(N'OrgId') AS int) IS NOT NULL UNION ALL SELECT 1 FROM dbo.[ImportRecipeShare] AS s WHERE @Visibility = N'shared_orgs' AND s.[ImportRecipe_ID] = @ImportRecipe_ID AND s.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO

CREATE FUNCTION rls.fn_read_ImportRecipeShare(@OrgId int, @Organization_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 WHERE @Organization_ID = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO

CREATE FUNCTION rls.fn_read_Observation(@OrgId int, @Channel_ID INT, @Timestamp DATETIME2(7))
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 FROM dbo.[DatasetChannel] AS dc JOIN dbo.[DatasetShare] AS s ON s.[Dataset_ID] = dc.[Dataset_ID] JOIN dbo.[Dataset] AS d ON d.[Dataset_ID] = dc.[Dataset_ID] WHERE dc.[Channel_ID] = @Channel_ID AND dc.[OrgId] = @OrgId AND s.[OrgId] = @OrgId AND d.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int) AND @Timestamp >= d.[StartDateTime] AND @Timestamp <= d.[EndDateTime]);
GO

CREATE FUNCTION rls.fn_read_Procedures(@OrgId int)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR @OrgId IS NULL;
GO

CREATE FUNCTION rls.fn_read_Stream(@OrgId int, @Stream_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 FROM dbo.[DatasetChannel] AS dc JOIN dbo.[DatasetShare] AS s ON s.[Dataset_ID] = dc.[Dataset_ID] WHERE dc.[Channel_ID] = @Stream_ID AND dc.[OrgId] = @OrgId AND s.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO

CREATE FUNCTION rls.fn_Observation(@Observation_ID BIGINT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    FROM dbo.[Observation] AS p
    CROSS APPLY rls.fn_read_Observation(p.[OrgId], p.[Channel_ID], p.[Timestamp])
    WHERE p.[Observation_ID] = @Observation_ID;
GO

CREATE FUNCTION rls.fn_Observation_write(@Observation_ID BIGINT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    FROM dbo.[Observation] AS p
    CROSS APPLY rls.fn_org(p.[OrgId])
    WHERE p.[Observation_ID] = @Observation_ID;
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

CREATE FUNCTION rls.fn_write_EquipmentModelHasProcedures(@OrgId int, @Procedure_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
      AND (@Procedure_ID IS NULL OR EXISTS (SELECT 1 FROM dbo.[Procedures] AS r WHERE r.[Procedure_ID] = @Procedure_ID AND (r.[OrgId] IS NULL OR r.[OrgId] = @OrgId)));
GO

CREATE FUNCTION rls.fn_write_LabAnalysis(@OrgId int, @Procedure_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
      AND (@Procedure_ID IS NULL OR EXISTS (SELECT 1 FROM dbo.[Procedures] AS r WHERE r.[Procedure_ID] = @Procedure_ID AND (r.[OrgId] IS NULL OR r.[OrgId] = @OrgId)));
GO

CREATE SECURITY POLICY rls.OrgPolicy
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[AnalysisSeries],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[AnalysisSeries] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[AnalysisSeries] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[AnalysisSeriesAxis],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[AnalysisSeriesAxis] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[AnalysisSeriesAxis] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Annotation],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Annotation] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Annotation] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[AuditLog],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[AuditLog] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[AuditLog] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurve],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurve] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurve] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurveCoefficient],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurveCoefficient] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationCurveCoefficient] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationReading],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationReading] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CalibrationReading] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Campaign],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Campaign] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Campaign] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignEquipment],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignEquipment] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignEquipment] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignMembership],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignMembership] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignMembership] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignSamplingLocation],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignSamplingLocation] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignSamplingLocation] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignStream],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignStream] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignStream] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignWorkbook],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignWorkbook] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignWorkbook] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_Channel([OrgId], [Stream_ID]) ON dbo.[Channel],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Channel] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Channel] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Channel] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Channel] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ChannelAxis],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ChannelAxis] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ChannelAxis] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ChannelPortHistory],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ChannelPortHistory] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ChannelPortHistory] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ChannelTrait],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ChannelTrait] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ChannelTrait] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ControlLoop],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ControlLoop] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ControlLoop] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ControlLoopApplication],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ControlLoopApplication] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ControlLoopApplication] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ControlLoopPort],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ControlLoopPort] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ControlLoopPort] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[DASLocationHistory],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DASLocationHistory] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DASLocationHistory] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[DataAcquisitionSystem],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DataAcquisitionSystem] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DataAcquisitionSystem] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_Dataset([OrgId], [Dataset_ID]) ON dbo.[Dataset],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Dataset] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Dataset] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Dataset] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Dataset] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_read_DatasetChannel([OrgId], [Dataset_ID]) ON dbo.[DatasetChannel],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetChannel] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetChannel] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetChannel] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetChannel] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_read_DatasetShare([OrgId], [Organization_ID]) ON dbo.[DatasetShare],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetShare] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetShare] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetShare] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetShare] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Equipment],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Equipment] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Equipment] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentLocationHistory],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentLocationHistory] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentLocationHistory] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_EquipmentModelHasProcedures([OrgId]) ON dbo.[EquipmentModelHasProcedures],
    ADD BLOCK PREDICATE rls.fn_write_EquipmentModelHasProcedures([OrgId], [Procedure_ID]) ON dbo.[EquipmentModelHasProcedures] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_write_EquipmentModelHasProcedures([OrgId], [Procedure_ID]) ON dbo.[EquipmentModelHasProcedures] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentModelHasProcedures] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentModelHasProcedures] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentWiringHistory],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentWiringHistory] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentWiringHistory] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Event],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Event] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Event] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_ImportRecipe([OrgId], [ImportRecipe_ID], [Visibility]) ON dbo.[ImportRecipe],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipe] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipe] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipe] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipe] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_read_ImportRecipeShare([OrgId], [Organization_ID]) ON dbo.[ImportRecipeShare],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipeShare] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipeShare] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipeShare] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ImportRecipeShare] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[LabAnalysis],
    ADD BLOCK PREDICATE rls.fn_write_LabAnalysis([OrgId], [Procedure_ID]) ON dbo.[LabAnalysis] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_write_LabAnalysis([OrgId], [Procedure_ID]) ON dbo.[LabAnalysis] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[LabExperiment],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabExperiment] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabExperiment] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanel],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanel] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanel] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanelSeries],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanelSeries] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanelSeries] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Laboratory],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Laboratory] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Laboratory] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_Observation([OrgId], [Channel_ID], [Timestamp]) ON dbo.[Observation],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Person],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Person] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Person] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_Procedures([OrgId]) ON dbo.[Procedures],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Procedures] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Procedures] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Procedures] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Procedures] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ProcessUnit],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ProcessUnit] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ProcessUnit] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ProcessingLineage],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ProcessingLineage] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ProcessingLineage] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ProcessingStep],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ProcessingStep] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ProcessingStep] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Sample],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Sample] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Sample] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[SamplingPoint],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[SamplingPoint] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[SamplingPoint] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[SignalInterface],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[SignalInterface] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[SignalInterface] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[SignalInterfacePort],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[SignalInterfacePort] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[SignalInterfacePort] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Site],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Site] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Site] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_Stream([OrgId], [Stream_ID]) ON dbo.[Stream],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Stream] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Stream] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Stream] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Stream] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[ValueBinningAxis],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ValueBinningAxis] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[ValueBinningAxis] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Watershed],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Watershed] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Watershed] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[HydrologicalCharacteristics],
    ADD BLOCK PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[HydrologicalCharacteristics] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[HydrologicalCharacteristics] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[LandUse],
    ADD BLOCK PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[LandUse] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Watershed([Watershed_ID]) ON dbo.[LandUse] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[Value],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_ValueBinningAxis([ValueBinningAxis_ID]) ON dbo.[ValueBin],
    ADD BLOCK PREDICATE rls.fn_ValueBinningAxis([ValueBinningAxis_ID]) ON dbo.[ValueBin] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_ValueBinningAxis([ValueBinningAxis_ID]) ON dbo.[ValueBin] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[ValueImage],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[ValueMatrix],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[ValueVector],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] BEFORE UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] BEFORE DELETE
    WITH (STATE = ON);
GO

-- The application connects as a database user in this role. The role reads
-- and writes rows but owns nothing, so it can neither alter a table nor turn
-- the security policy off.
IF DATABASE_PRINCIPAL_ID(N'dateaubase_app') IS NULL
    CREATE ROLE [dateaubase_app];
GO
GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::[dbo] TO [dateaubase_app];
GO
