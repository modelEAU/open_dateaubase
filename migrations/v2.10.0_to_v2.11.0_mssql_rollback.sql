-- Rollback: v2.11.0 -> v2.10.0
-- Platform: mssql
-- Reverses: v2.10.0_to_v2.11.0_mssql.sql

IF NOT EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.11.0')
BEGIN
    PRINT 'Not at v2.11.0; nothing to roll back.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

-- An error rolls everything back, but some clients go on to the next batch: the
-- check after each one stops the rest from running outside the transaction.

DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.11.0';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [CK_Channel_MeasurementHasUnit];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- Rules spanning several rows are no longer kept.
DROP TRIGGER [dbo].[EX_ChannelPortHistory_NoOverlap];
DROP TRIGGER [dbo].[EX_DASLocationHistory_NoOverlap];
DROP TRIGGER [dbo].[EX_EquipmentLocationHistory_NoOverlap];
DROP TRIGGER [dbo].[EX_EquipmentWiringHistory_NoOverlap];
DROP TRIGGER [dbo].[TR_ValueVector_BinnedValuesOffAxis];
DROP TRIGGER [dbo].[TR_ValueMatrix_BinnedValuesOffAxis];
DROP TRIGGER [dbo].[TR_ValueBin_BinnedValuesOffAxis];
DROP TRIGGER [dbo].[TR_Observation_BinnedValuesOffAxis];
DROP TRIGGER [dbo].[TR_LabAnalysis_BinnedValuesOffAxis];
DROP TRIGGER [dbo].[TR_ChannelAxis_BinnedValuesOffAxis];
DROP TRIGGER [dbo].[TR_AnalysisSeriesAxis_BinnedValuesOffAxis];
DROP TRIGGER [dbo].[TR_EquipmentModelHasProcedures_RedundantProcedureLinks];
DROP VIEW [dbo].[vw_BinnedValuesOffAxis];
DROP VIEW [dbo].[vw_RedundantProcedureLinks];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- References lose their organization.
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

ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [UQ_AnalysisSeries_Org];
ALTER TABLE [dbo].[CalibrationCurve] DROP CONSTRAINT [UQ_CalibrationCurve_Org];
ALTER TABLE [dbo].[Campaign] DROP CONSTRAINT [UQ_Campaign_Org];
ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [UQ_Channel_Org];
ALTER TABLE [dbo].[ControlLoop] DROP CONSTRAINT [UQ_ControlLoop_Org];
ALTER TABLE [dbo].[DataAcquisitionSystem] DROP CONSTRAINT [UQ_DataAcquisitionSystem_Org];
ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [UQ_Dataset_Org];
ALTER TABLE [dbo].[Equipment] DROP CONSTRAINT [UQ_Equipment_Org];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT [UQ_Event_Org];
ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [UQ_LabAnalysis_Org];
ALTER TABLE [dbo].[LabExperiment] DROP CONSTRAINT [UQ_LabExperiment_Org];
ALTER TABLE [dbo].[LabPanel] DROP CONSTRAINT [UQ_LabPanel_Org];
ALTER TABLE [dbo].[Laboratory] DROP CONSTRAINT [UQ_Laboratory_Org];
ALTER TABLE [dbo].[Observation] DROP CONSTRAINT [UQ_Observation_Org];
ALTER TABLE [dbo].[ProcessUnit] DROP CONSTRAINT [UQ_ProcessUnit_Org];
ALTER TABLE [dbo].[ProcessingStep] DROP CONSTRAINT [UQ_ProcessingStep_Org];
ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [UQ_Sample_Org];
ALTER TABLE [dbo].[SamplingPoint] DROP CONSTRAINT [UQ_SamplingPoint_Org];
ALTER TABLE [dbo].[SignalInterface] DROP CONSTRAINT [UQ_SignalInterface_Org];
ALTER TABLE [dbo].[SignalInterfacePort] DROP CONSTRAINT [UQ_SignalInterfacePort_Org];
ALTER TABLE [dbo].[Site] DROP CONSTRAINT [UQ_Site_Org];
ALTER TABLE [dbo].[Stream] DROP CONSTRAINT [UQ_Stream_Org];
ALTER TABLE [dbo].[ValueBinningAxis] DROP CONSTRAINT [UQ_ValueBinningAxis_Org];
ALTER TABLE [dbo].[Watershed] DROP CONSTRAINT [UQ_Watershed_Org];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_Stream_ID] FOREIGN KEY ([Stream_ID]) REFERENCES [dbo].[Stream] ([Stream_ID]);
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_SamplingPoint_ID] FOREIGN KEY ([SamplingPoint_ID]) REFERENCES [dbo].[SamplingPoint] ([SamplingPoint_ID]);
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_Laboratory_ID] FOREIGN KEY ([Laboratory_ID]) REFERENCES [dbo].[Laboratory] ([Laboratory_ID]);
ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[AnalysisSeriesAxis] ADD CONSTRAINT [FK_AnalysisSeriesAxis_AnalysisSeries_ID] FOREIGN KEY ([AnalysisSeries_ID]) REFERENCES [dbo].[AnalysisSeries] ([Stream_ID]);
ALTER TABLE [dbo].[AnalysisSeriesAxis] ADD CONSTRAINT [FK_AnalysisSeriesAxis_ValueBinningAxis_ID] FOREIGN KEY ([ValueBinningAxis_ID]) REFERENCES [dbo].[ValueBinningAxis] ([ValueBinningAxis_ID]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_Stream_ID] FOREIGN KEY ([Stream_ID]) REFERENCES [dbo].[Stream] ([Stream_ID]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_AuthorPerson_ID] FOREIGN KEY ([AuthorPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_Event_ID] FOREIGN KEY ([Event_ID]) REFERENCES [dbo].[Event] ([Event_ID]);
ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_Observation_ID] FOREIGN KEY ([Observation_ID]) REFERENCES [dbo].[Observation] ([Observation_ID]);
ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_Event_ID] FOREIGN KEY ([Event_ID]) REFERENCES [dbo].[Event] ([Event_ID]);
ALTER TABLE [dbo].[CalibrationCurve] ADD CONSTRAINT [FK_CalibrationCurve_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);
ALTER TABLE [dbo].[CalibrationCurveCoefficient] ADD CONSTRAINT [FK_CalibrationCurveCoefficient_CalibrationCurve_ID] FOREIGN KEY ([CalibrationCurve_ID]) REFERENCES [dbo].[CalibrationCurve] ([CalibrationCurve_ID]);
ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_Event_ID] FOREIGN KEY ([Event_ID]) REFERENCES [dbo].[Event] ([Event_ID]);
ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);
ALTER TABLE [dbo].[CalibrationReading] ADD CONSTRAINT [FK_CalibrationReading_ReferenceObservation_ID] FOREIGN KEY ([ReferenceObservation_ID]) REFERENCES [dbo].[Observation] ([Observation_ID]);
ALTER TABLE [dbo].[Campaign] ADD CONSTRAINT [FK_Campaign_ResponsiblePerson_ID] FOREIGN KEY ([ResponsiblePerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[CampaignChannel] ADD CONSTRAINT [FK_CampaignChannel_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[CampaignChannel] ADD CONSTRAINT [FK_CampaignChannel_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);
ALTER TABLE [dbo].[CampaignEquipment] ADD CONSTRAINT [FK_CampaignEquipment_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[CampaignEquipment] ADD CONSTRAINT [FK_CampaignEquipment_Equipment_ID] FOREIGN KEY ([Equipment_ID]) REFERENCES [dbo].[Equipment] ([Equipment_ID]);
ALTER TABLE [dbo].[CampaignMembership] ADD CONSTRAINT [FK_CampaignMembership_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[CampaignSamplingLocation] ADD CONSTRAINT [FK_CampaignSamplingLocation_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[CampaignSamplingLocation] ADD CONSTRAINT [FK_CampaignSamplingLocation_SamplingPoint_ID] FOREIGN KEY ([SamplingPoint_ID]) REFERENCES [dbo].[SamplingPoint] ([SamplingPoint_ID]);
ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_Stream_ID] FOREIGN KEY ([Stream_ID]) REFERENCES [dbo].[Stream] ([Stream_ID]);
ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_SignalInterface_ID] FOREIGN KEY ([SignalInterface_ID]) REFERENCES [dbo].[SignalInterface] ([SignalInterface_ID]);
ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_ProducedByStep_ID] FOREIGN KEY ([ProducedByStep_ID]) REFERENCES [dbo].[ProcessingStep] ([ProcessingStep_ID]);
ALTER TABLE [dbo].[ChannelAxis] ADD CONSTRAINT [FK_ChannelAxis_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);
ALTER TABLE [dbo].[ChannelAxis] ADD CONSTRAINT [FK_ChannelAxis_ValueBinningAxis_ID] FOREIGN KEY ([ValueBinningAxis_ID]) REFERENCES [dbo].[ValueBinningAxis] ([ValueBinningAxis_ID]);
ALTER TABLE [dbo].[ChannelPortHistory] ADD CONSTRAINT [FK_ChannelPortHistory_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);
ALTER TABLE [dbo].[ChannelPortHistory] ADD CONSTRAINT [FK_ChannelPortHistory_SignalInterfacePort_ID] FOREIGN KEY ([SignalInterfacePort_ID]) REFERENCES [dbo].[SignalInterfacePort] ([SignalInterfacePort_ID]);
ALTER TABLE [dbo].[ChannelTrait] ADD CONSTRAINT [FK_ChannelTrait_Stream_ID] FOREIGN KEY ([Stream_ID]) REFERENCES [dbo].[Stream] ([Stream_ID]);
ALTER TABLE [dbo].[ControlLoop] ADD CONSTRAINT [FK_ControlLoop_FallbackControlLoop_ID] FOREIGN KEY ([FallbackControlLoop_ID]) REFERENCES [dbo].[ControlLoop] ([ControlLoop_ID]);
ALTER TABLE [dbo].[ControlLoopApplication] ADD CONSTRAINT [FK_ControlLoopApplication_ControlLoop_ID] FOREIGN KEY ([ControlLoop_ID]) REFERENCES [dbo].[ControlLoop] ([ControlLoop_ID]);
ALTER TABLE [dbo].[ControlLoopApplication] ADD CONSTRAINT [FK_ControlLoopApplication_AppliedByPerson_ID] FOREIGN KEY ([AppliedByPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[ControlLoopPort] ADD CONSTRAINT [FK_ControlLoopPort_ControlLoop_ID] FOREIGN KEY ([ControlLoop_ID]) REFERENCES [dbo].[ControlLoop] ([ControlLoop_ID]);
ALTER TABLE [dbo].[ControlLoopPort] ADD CONSTRAINT [FK_ControlLoopPort_Stream_ID] FOREIGN KEY ([Stream_ID]) REFERENCES [dbo].[Stream] ([Stream_ID]);
ALTER TABLE [dbo].[DASLocationHistory] ADD CONSTRAINT [FK_DASLocationHistory_DataAcquisitionSystem_ID] FOREIGN KEY ([DataAcquisitionSystem_ID]) REFERENCES [dbo].[DataAcquisitionSystem] ([DataAcquisitionSystem_ID]);
ALTER TABLE [dbo].[DASLocationHistory] ADD CONSTRAINT [FK_DASLocationHistory_Site_ID] FOREIGN KEY ([Site_ID]) REFERENCES [dbo].[Site] ([Site_ID]);
ALTER TABLE [dbo].[DASLocationHistory] ADD CONSTRAINT [FK_DASLocationHistory_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[DataAcquisitionSystem] ADD CONSTRAINT [FK_DataAcquisitionSystem_ParentSystem_ID] FOREIGN KEY ([ParentSystem_ID]) REFERENCES [dbo].[DataAcquisitionSystem] ([DataAcquisitionSystem_ID]);
ALTER TABLE [dbo].[Dataset] ADD CONSTRAINT [FK_Dataset_CreatedByPerson_ID] FOREIGN KEY ([CreatedByPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[DatasetChannel] ADD CONSTRAINT [FK_DatasetChannel_Dataset_ID] FOREIGN KEY ([Dataset_ID]) REFERENCES [dbo].[Dataset] ([Dataset_ID]);
ALTER TABLE [dbo].[DatasetChannel] ADD CONSTRAINT [FK_DatasetChannel_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);
ALTER TABLE [dbo].[DatasetShare] ADD CONSTRAINT [FK_DatasetShare_Dataset_ID] FOREIGN KEY ([Dataset_ID]) REFERENCES [dbo].[Dataset] ([Dataset_ID]);
ALTER TABLE [dbo].[EquipmentLocationHistory] ADD CONSTRAINT [FK_EquipmentLocationHistory_Equipment_ID] FOREIGN KEY ([Equipment_ID]) REFERENCES [dbo].[Equipment] ([Equipment_ID]);
ALTER TABLE [dbo].[EquipmentLocationHistory] ADD CONSTRAINT [FK_EquipmentLocationHistory_SamplingPoint_ID] FOREIGN KEY ([SamplingPoint_ID]) REFERENCES [dbo].[SamplingPoint] ([SamplingPoint_ID]);
ALTER TABLE [dbo].[EquipmentLocationHistory] ADD CONSTRAINT [FK_EquipmentLocationHistory_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[EquipmentWiringHistory] ADD CONSTRAINT [FK_EquipmentWiringHistory_Equipment_ID] FOREIGN KEY ([Equipment_ID]) REFERENCES [dbo].[Equipment] ([Equipment_ID]);
ALTER TABLE [dbo].[EquipmentWiringHistory] ADD CONSTRAINT [FK_EquipmentWiringHistory_SignalInterface_ID] FOREIGN KEY ([SignalInterface_ID]) REFERENCES [dbo].[SignalInterface] ([SignalInterface_ID]);
ALTER TABLE [dbo].[EquipmentWiringHistory] ADD CONSTRAINT [FK_EquipmentWiringHistory_SignalInterfacePort_ID] FOREIGN KEY ([SignalInterfacePort_ID]) REFERENCES [dbo].[SignalInterfacePort] ([SignalInterfacePort_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_Equipment_ID] FOREIGN KEY ([Equipment_ID]) REFERENCES [dbo].[Equipment] ([Equipment_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_SignalInterface_ID] FOREIGN KEY ([SignalInterface_ID]) REFERENCES [dbo].[SignalInterface] ([SignalInterface_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_DataAcquisitionSystem_ID] FOREIGN KEY ([DataAcquisitionSystem_ID]) REFERENCES [dbo].[DataAcquisitionSystem] ([DataAcquisitionSystem_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_SamplingPoint_ID] FOREIGN KEY ([SamplingPoint_ID]) REFERENCES [dbo].[SamplingPoint] ([SamplingPoint_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_ProcessUnit_ID] FOREIGN KEY ([ProcessUnit_ID]) REFERENCES [dbo].[ProcessUnit] ([ProcessUnit_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_Site_ID] FOREIGN KEY ([Site_ID]) REFERENCES [dbo].[Site] ([Site_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_PerformedByPerson_ID] FOREIGN KEY ([PerformedByPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_RecordedByPerson_ID] FOREIGN KEY ([RecordedByPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_LabExperiment_ID] FOREIGN KEY ([LabExperiment_ID]) REFERENCES [dbo].[LabExperiment] ([LabExperiment_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_AnalysisSeries_ID] FOREIGN KEY ([AnalysisSeries_ID]) REFERENCES [dbo].[AnalysisSeries] ([Stream_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_Sample_ID] FOREIGN KEY ([Sample_ID]) REFERENCES [dbo].[Sample] ([Sample_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_ReviewedByPerson_ID] FOREIGN KEY ([ReviewedByPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_Laboratory_ID] FOREIGN KEY ([Laboratory_ID]) REFERENCES [dbo].[Laboratory] ([Laboratory_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_Equipment_ID] FOREIGN KEY ([Equipment_ID]) REFERENCES [dbo].[Equipment] ([Equipment_ID]);
ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_AnalystPerson_ID] FOREIGN KEY ([AnalystPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [FK_LabExperiment_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [FK_LabExperiment_CreatedByPerson_ID] FOREIGN KEY ([CreatedByPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [FK_LabExperiment_LabPanel_ID] FOREIGN KEY ([LabPanel_ID]) REFERENCES [dbo].[LabPanel] ([LabPanel_ID]);
ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [FK_LabExperiment_Event_ID] FOREIGN KEY ([Event_ID]) REFERENCES [dbo].[Event] ([Event_ID]);
ALTER TABLE [dbo].[LabPanel] ADD CONSTRAINT [FK_LabPanel_CreatedByPerson_ID] FOREIGN KEY ([CreatedByPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[LabPanel] ADD CONSTRAINT [FK_LabPanel_DefaultSampleEquipment_ID] FOREIGN KEY ([DefaultSampleEquipment_ID]) REFERENCES [dbo].[Equipment] ([Equipment_ID]);
ALTER TABLE [dbo].[LabPanelSeries] ADD CONSTRAINT [FK_LabPanelSeries_LabPanel_ID] FOREIGN KEY ([LabPanel_ID]) REFERENCES [dbo].[LabPanel] ([LabPanel_ID]);
ALTER TABLE [dbo].[LabPanelSeries] ADD CONSTRAINT [FK_LabPanelSeries_AnalysisSeries_ID] FOREIGN KEY ([AnalysisSeries_ID]) REFERENCES [dbo].[AnalysisSeries] ([Stream_ID]);
ALTER TABLE [dbo].[Laboratory] ADD CONSTRAINT [FK_Laboratory_Site_ID] FOREIGN KEY ([Site_ID]) REFERENCES [dbo].[Site] ([Site_ID]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [FK_Observation_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);
ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [FK_Observation_LabAnalysis_ID] FOREIGN KEY ([LabAnalysis_ID]) REFERENCES [dbo].[LabAnalysis] ([LabAnalysis_ID]);
ALTER TABLE [dbo].[ProcessUnit] ADD CONSTRAINT [FK_ProcessUnit_Site_ID] FOREIGN KEY ([Site_ID]) REFERENCES [dbo].[Site] ([Site_ID]);
ALTER TABLE [dbo].[ProcessUnit] ADD CONSTRAINT [FK_ProcessUnit_Parent_ID] FOREIGN KEY ([Parent_ID]) REFERENCES [dbo].[ProcessUnit] ([ProcessUnit_ID]);
ALTER TABLE [dbo].[ProcessingLineage] ADD CONSTRAINT [FK_ProcessingLineage_ProcessingStep_ID] FOREIGN KEY ([ProcessingStep_ID]) REFERENCES [dbo].[ProcessingStep] ([ProcessingStep_ID]);
ALTER TABLE [dbo].[ProcessingLineage] ADD CONSTRAINT [FK_ProcessingLineage_Stream_ID] FOREIGN KEY ([Stream_ID]) REFERENCES [dbo].[Stream] ([Stream_ID]);
ALTER TABLE [dbo].[ProcessingStep] ADD CONSTRAINT [FK_ProcessingStep_ExecutedByPerson_ID] FOREIGN KEY ([ExecutedByPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[ProcessingStep] ADD CONSTRAINT [FK_ProcessingStep_Dataset_ID] FOREIGN KEY ([Dataset_ID]) REFERENCES [dbo].[Dataset] ([Dataset_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_ParentSample_ID] FOREIGN KEY ([ParentSample_ID]) REFERENCES [dbo].[Sample] ([Sample_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_SamplingPoint_ID] FOREIGN KEY ([SamplingPoint_ID]) REFERENCES [dbo].[SamplingPoint] ([SamplingPoint_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_SampledByPerson_ID] FOREIGN KEY ([SampledByPerson_ID]) REFERENCES [dbo].[Person] ([Person_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_SampleEquipment_ID] FOREIGN KEY ([SampleEquipment_ID]) REFERENCES [dbo].[Equipment] ([Equipment_ID]);
ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [FK_SamplingPoint_Site_ID] FOREIGN KEY ([Site_ID]) REFERENCES [dbo].[Site] ([Site_ID]);
ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [FK_SamplingPoint_ProcessUnit_ID] FOREIGN KEY ([ProcessUnit_ID]) REFERENCES [dbo].[ProcessUnit] ([ProcessUnit_ID]);
ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [FK_SamplingPoint_CreatedByCampaign_ID] FOREIGN KEY ([CreatedByCampaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);
ALTER TABLE [dbo].[SignalInterface] ADD CONSTRAINT [FK_SignalInterface_DataAcquisitionSystem_ID] FOREIGN KEY ([DataAcquisitionSystem_ID]) REFERENCES [dbo].[DataAcquisitionSystem] ([DataAcquisitionSystem_ID]);
ALTER TABLE [dbo].[SignalInterfacePort] ADD CONSTRAINT [FK_SignalInterfacePort_SignalInterface_ID] FOREIGN KEY ([SignalInterface_ID]) REFERENCES [dbo].[SignalInterface] ([SignalInterface_ID]);
ALTER TABLE [dbo].[Site] ADD CONSTRAINT [FK_Site_Watershed_ID] FOREIGN KEY ([Watershed_ID]) REFERENCES [dbo].[Watershed] ([Watershed_ID]);
ALTER TABLE [dbo].[Watershed] ADD CONSTRAINT [FK_Watershed_ParentWatershed_ID] FOREIGN KEY ([ParentWatershed_ID]) REFERENCES [dbo].[Watershed] ([Watershed_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- The application's login keeps its role; an unused role goes.
REVOKE SELECT, INSERT, UPDATE, DELETE ON SCHEMA::[dbo] FROM [dateaubase_app];
IF NOT EXISTS (
    SELECT 1 FROM sys.database_role_members WHERE [role_principal_id] = DATABASE_PRINCIPAL_ID(N'dateaubase_app')
)
    DROP ROLE [dateaubase_app];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Run' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    DROP INDEX [UQ_ProcessingStep_Run] ON [dbo].[ProcessingStep];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_LabExperiment_Session' AND [object_id] = OBJECT_ID(N'dbo.LabExperiment'))
    DROP INDEX [UQ_LabExperiment_Session] ON [dbo].[LabExperiment];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Laboratory_Name' AND [object_id] = OBJECT_ID(N'dbo.Laboratory'))
    DROP INDEX [UQ_Laboratory_Name] ON [dbo].[Laboratory];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Campaign_Name' AND [object_id] = OBJECT_ID(N'dbo.Campaign'))
    DROP INDEX [UQ_Campaign_Name] ON [dbo].[Campaign];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_LabPanel_Name' AND [object_id] = OBJECT_ID(N'dbo.LabPanel'))
    DROP INDEX [UQ_LabPanel_Name] ON [dbo].[LabPanel];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ValueBinningAxis_Name' AND [object_id] = OBJECT_ID(N'dbo.ValueBinningAxis'))
    DROP INDEX [UQ_ValueBinningAxis_Name] ON [dbo].[ValueBinningAxis];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_DataAcquisitionSystem_Name' AND [object_id] = OBJECT_ID(N'dbo.DataAcquisitionSystem'))
    DROP INDEX [UQ_DataAcquisitionSystem_Name] ON [dbo].[DataAcquisitionSystem];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_SamplingPoint_Name' AND [object_id] = OBJECT_ID(N'dbo.SamplingPoint'))
    DROP INDEX [UQ_SamplingPoint_Name] ON [dbo].[SamplingPoint];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Annotation_Identity' AND [object_id] = OBJECT_ID(N'dbo.Annotation'))
    DROP INDEX [UQ_Annotation_Identity] ON [dbo].[Annotation];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentWiringHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.EquipmentWiringHistory'))
    DROP INDEX [UQ_EquipmentWiringHistory_Start] ON [dbo].[EquipmentWiringHistory];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentLocationHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.EquipmentLocationHistory'))
    DROP INDEX [UQ_EquipmentLocationHistory_Start] ON [dbo].[EquipmentLocationHistory];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_DASLocationHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.DASLocationHistory'))
    DROP INDEX [UQ_DASLocationHistory_Start] ON [dbo].[DASLocationHistory];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ChannelPortHistory_Start' AND [object_id] = OBJECT_ID(N'dbo.ChannelPortHistory'))
    DROP INDEX [UQ_ChannelPortHistory_Start] ON [dbo].[ChannelPortHistory];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

EXEC(N'ALTER SECURITY POLICY rls.OrgPolicy
    DROP FILTER PREDICATE ON dbo.[Laboratory],
    DROP BLOCK PREDICATE ON dbo.[Laboratory] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[Laboratory] AFTER UPDATE,
    DROP FILTER PREDICATE ON dbo.[Procedures],
    DROP BLOCK PREDICATE ON dbo.[Procedures] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[Procedures] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Procedures] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Procedures] BEFORE DELETE,
    DROP FILTER PREDICATE ON dbo.[ValueBinningAxis],
    DROP BLOCK PREDICATE ON dbo.[ValueBinningAxis] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[ValueBinningAxis] AFTER UPDATE,
    DROP FILTER PREDICATE ON dbo.[Watershed],
    DROP BLOCK PREDICATE ON dbo.[Watershed] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[Watershed] AFTER UPDATE,
    DROP FILTER PREDICATE ON dbo.[EquipmentModelHasProcedures],
    DROP BLOCK PREDICATE ON dbo.[EquipmentModelHasProcedures] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[EquipmentModelHasProcedures] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[EquipmentModelHasProcedures] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[EquipmentModelHasProcedures] BEFORE DELETE,
    ALTER BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabAnalysis] AFTER INSERT,
    ALTER BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabAnalysis] AFTER UPDATE,
    DROP FILTER PREDICATE ON dbo.[HydrologicalCharacteristics],
    DROP BLOCK PREDICATE ON dbo.[HydrologicalCharacteristics] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[HydrologicalCharacteristics] AFTER UPDATE,
    DROP FILTER PREDICATE ON dbo.[LandUse],
    DROP BLOCK PREDICATE ON dbo.[LandUse] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[LandUse] AFTER UPDATE,
    DROP FILTER PREDICATE ON dbo.[ValueBin],
    DROP BLOCK PREDICATE ON dbo.[ValueBin] AFTER INSERT,
    DROP BLOCK PREDICATE ON dbo.[ValueBin] AFTER UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Channel] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Dataset] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[DatasetChannel] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[DatasetShare] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Observation] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Stream] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[Value] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ValueImage] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ValueMatrix] BEFORE UPDATE,
    DROP BLOCK PREDICATE ON dbo.[ValueVector] BEFORE UPDATE');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DROP FUNCTION IF EXISTS rls.fn_write_LabAnalysis;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DROP FUNCTION IF EXISTS rls.fn_write_EquipmentModelHasProcedures;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DROP FUNCTION IF EXISTS rls.fn_read_EquipmentModelHasProcedures;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- A model's procedure is linked once again for everyone: the links of every
-- organization merge into one per model and procedure.
EXEC(N'WITH ranked AS (
    SELECT ROW_NUMBER() OVER (PARTITION BY [EquipmentModel_ID], [Procedure_ID] ORDER BY [EquipmentModelHasProcedures_ID]) AS n
    FROM [dbo].[EquipmentModelHasProcedures]
)
DELETE FROM ranked WHERE n > 1');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[EquipmentModelHasProcedures] DROP CONSTRAINT
    [FK_EquipmentModelHasProcedures_OrgId], [UQ_EquipmentModelHasProcedures_Link], [PK_EquipmentModelHasProcedures];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @emhp_default NVARCHAR(MAX) = (
    SELECT N'ALTER TABLE [dbo].[EquipmentModelHasProcedures] DROP CONSTRAINT ' + QUOTENAME(dc.[name])
    FROM sys.default_constraints dc
    JOIN sys.columns c ON c.[default_object_id] = dc.[object_id] AND c.[object_id] = dc.[parent_object_id]
    WHERE dc.[parent_object_id] = OBJECT_ID(N'dbo.EquipmentModelHasProcedures') AND c.[name] = N'OrgId'
);
IF @emhp_default IS NOT NULL
    EXEC(@emhp_default);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[EquipmentModelHasProcedures] DROP COLUMN [EquipmentModelHasProcedures_ID], [OrgId];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[EquipmentModelHasProcedures] ADD
    CONSTRAINT [PK_EquipmentModelHasProcedures] PRIMARY KEY ([EquipmentModel_ID], [Procedure_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DROP FUNCTION IF EXISTS rls.fn_read_Procedures;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DROP FUNCTION IF EXISTS rls.fn_ValueBinningAxis;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DROP FUNCTION IF EXISTS rls.fn_Watershed;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Watershed_Name' AND [object_id] = OBJECT_ID(N'dbo.Watershed'))
    DROP INDEX [UQ_Watershed_Name] ON [dbo].[Watershed];
IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Site_Name' AND [object_id] = OBJECT_ID(N'dbo.Site'))
    DROP INDEX [UQ_Site_Name] ON [dbo].[Site];
IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Equipment_Identifier' AND [object_id] = OBJECT_ID(N'dbo.Equipment'))
    DROP INDEX [UQ_Equipment_Identifier] ON [dbo].[Equipment];
IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_EquipmentModel_Name' AND [object_id] = OBJECT_ID(N'dbo.EquipmentModel'))
    DROP INDEX [UQ_EquipmentModel_Name] ON [dbo].[EquipmentModel];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_Procedures_Name' AND [object_id] = OBJECT_ID(N'dbo.Procedures'))
    DROP INDEX [UQ_Procedures_Name] ON [dbo].[Procedures];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_Laboratory_OrgId' AND [object_id] = OBJECT_ID(N'dbo.Laboratory'))
    DROP INDEX [IX_Laboratory_OrgId] ON [dbo].[Laboratory];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_ValueBinningAxis_OrgId' AND [object_id] = OBJECT_ID(N'dbo.ValueBinningAxis'))
    DROP INDEX [IX_ValueBinningAxis_OrgId] ON [dbo].[ValueBinningAxis];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_Watershed_OrgId' AND [object_id] = OBJECT_ID(N'dbo.Watershed'))
    DROP INDEX [IX_Watershed_OrgId] ON [dbo].[Watershed];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'IX_Procedures_OrgId' AND [object_id] = OBJECT_ID(N'dbo.Procedures'))
    DROP INDEX [IX_Procedures_OrgId] ON [dbo].[Procedures];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- Row-level security filters every session, sysadmin included: switch the
-- policy off to read every organization's equipment.
ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Equipment', N'ManualLocation') IS NOT NULL
    EXEC(N'
    DECLARE @disagree NVARCHAR(MAX) = (
        SELECT STRING_AGG(CAST([EquipmentModel_ID] AS NVARCHAR(MAX)), N'', '') WITHIN GROUP (ORDER BY [EquipmentModel_ID])
        FROM (
            SELECT [EquipmentModel_ID] FROM [dbo].[Equipment]
            WHERE [EquipmentModel_ID] IS NOT NULL AND [ManualLocation] IS NOT NULL
            GROUP BY [EquipmentModel_ID] HAVING COUNT(DISTINCT [ManualLocation]) > 1
        ) AS models
    );
    IF @disagree IS NOT NULL
    BEGIN
        DECLARE @message NVARCHAR(2048) = LEFT(
            N''Equipment models whose equipment have different manual locations: '' + @disagree
            + N''. A model holds one manual location: make them agree, then roll back again.'', 2048);
        THROW 51000, @message, 1;
    END
    IF COL_LENGTH(N''dbo.EquipmentModel'', N''ManualLocation'') IS NULL
        ALTER TABLE [dbo].[EquipmentModel] ADD [ManualLocation] NVARCHAR(1000) NULL;
    ');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Equipment', N'ManualLocation') IS NOT NULL
    EXEC(N'
    UPDATE m SET m.[ManualLocation] = e.[ManualLocation]
    FROM [dbo].[EquipmentModel] m
    JOIN (
        SELECT [EquipmentModel_ID], MAX([ManualLocation]) AS [ManualLocation] FROM [dbo].[Equipment]
        WHERE [ManualLocation] IS NOT NULL GROUP BY [EquipmentModel_ID]
    ) AS e ON e.[EquipmentModel_ID] = m.[EquipmentModel_ID];
    ');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Equipment', N'ManualLocation') IS NOT NULL
    ALTER TABLE [dbo].[Equipment] DROP COLUMN [ManualLocation];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Laboratory] DROP CONSTRAINT IF EXISTS [FK_Laboratory_OrgId], [FK_Laboratory_OwnerAccount_ID];
ALTER TABLE [dbo].[ValueBinningAxis] DROP CONSTRAINT IF EXISTS [FK_ValueBinningAxis_OrgId], [FK_ValueBinningAxis_OwnerAccount_ID];
ALTER TABLE [dbo].[Watershed] DROP CONSTRAINT IF EXISTS [FK_Watershed_OrgId], [FK_Watershed_OwnerAccount_ID];
ALTER TABLE [dbo].[Procedures] DROP CONSTRAINT IF EXISTS [FK_Procedures_OrgId], [FK_Procedures_OwnerAccount_ID];
ALTER TABLE [dbo].[DataAcquisitionSystem] DROP CONSTRAINT IF EXISTS [FK_DataAcquisitionSystem_OwnerAccount_ID];
ALTER TABLE [dbo].[SignalInterface] DROP CONSTRAINT IF EXISTS [FK_SignalInterface_OwnerAccount_ID];
ALTER TABLE [dbo].[Event] DROP CONSTRAINT IF EXISTS [FK_Event_OwnerAccount_ID];
ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT IF EXISTS [FK_Annotation_OwnerAccount_ID];
ALTER TABLE [dbo].[LabPanel] DROP CONSTRAINT IF EXISTS [FK_LabPanel_OwnerAccount_ID];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @sql NVARCHAR(MAX) = N'';
SELECT @sql += N'ALTER TABLE [dbo].' + QUOTENAME(OBJECT_NAME(dc.[parent_object_id])) + N' DROP CONSTRAINT ' + QUOTENAME(dc.[name]) + N';'
FROM sys.default_constraints dc
JOIN sys.columns c ON c.[default_object_id] = dc.[object_id] AND c.[object_id] = dc.[parent_object_id]
WHERE (OBJECT_NAME(dc.[parent_object_id]) IN (N'Laboratory', N'ValueBinningAxis', N'Watershed', N'Procedures')
       AND c.[name] IN (N'OrgId', N'OwnerAccount_ID'))
   OR (OBJECT_NAME(dc.[parent_object_id]) IN (N'DataAcquisitionSystem', N'SignalInterface', N'Event', N'Annotation', N'LabPanel')
       AND c.[name] = N'OwnerAccount_ID');
EXEC (@sql);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Laboratory] DROP COLUMN IF EXISTS [OrgId], [OwnerAccount_ID];
ALTER TABLE [dbo].[ValueBinningAxis] DROP COLUMN IF EXISTS [OrgId], [OwnerAccount_ID];
ALTER TABLE [dbo].[Watershed] DROP COLUMN IF EXISTS [OrgId], [OwnerAccount_ID];
ALTER TABLE [dbo].[Procedures] DROP COLUMN IF EXISTS [OrgId], [OwnerAccount_ID];
ALTER TABLE [dbo].[DataAcquisitionSystem] DROP COLUMN IF EXISTS [OwnerAccount_ID];
ALTER TABLE [dbo].[SignalInterface] DROP COLUMN IF EXISTS [OwnerAccount_ID];
ALTER TABLE [dbo].[Event] DROP COLUMN IF EXISTS [OwnerAccount_ID];
ALTER TABLE [dbo].[Annotation] DROP COLUMN IF EXISTS [OwnerAccount_ID];
ALTER TABLE [dbo].[LabPanel] DROP COLUMN IF EXISTS [OwnerAccount_ID];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Watershed] ALTER COLUMN [Name] NVARCHAR(100) NULL;
ALTER TABLE [dbo].[Procedures] ALTER COLUMN [ProcedureName] NVARCHAR(100) NULL;
ALTER TABLE [dbo].[Equipment] ALTER COLUMN [Identifier] NVARCHAR(100) NULL;
ALTER TABLE [dbo].[Site] ALTER COLUMN [Name] NVARCHAR(100) NULL;
ALTER TABLE [dbo].[EquipmentModel] ALTER COLUMN [Manufacturer] NVARCHAR(100) NULL;
ALTER TABLE [dbo].[EquipmentModel] ALTER COLUMN [EquipmentModel] NVARCHAR(100) NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

EXEC sp_refreshview N'dbo.vw_DeploymentCoherence';
EXEC sp_refreshview N'dbo.vw_DeviceStatus';
EXEC sp_refreshview N'dbo.vw_UnclassifiedEquipment';
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ProcessingStep] ALTER COLUMN [ExecutedDateTime] DATETIME2(7) NULL;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (
    SELECT 1 FROM sys.computed_columns
    WHERE [object_id] = OBJECT_ID(N'dbo.ProcessingStep') AND [name] = N'MethodParametersHash'
      AND [definition] LIKE N'%UTF8%'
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
    ALTER TABLE [dbo].[ProcessingStep] ADD [MethodParametersHash] AS (CAST(HASHBYTES('SHA2_256', [MethodParameters]) AS VARBINARY(32))) PERSISTED;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE [name] = N'UQ_ProcessingStep_Reconstruction' AND [object_id] = OBJECT_ID(N'dbo.ProcessingStep'))
    CREATE UNIQUE INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep] ([OrgId], [MethodName], [MethodParametersHash]) WHERE [OperationKind_ID] = 8;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'UQ_ValueImage_LabImage' AND object_id = OBJECT_ID(N'dbo.ValueImage'))
    DROP INDEX [UQ_ValueImage_LabImage] ON [dbo].[ValueImage];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.FK_ValueImage_LabAnalysis', N'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_LabAnalysis];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.FK_ValueImage_ObservationSource', N'F') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [FK_ValueImage_ObservationSource];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.CK_ValueImage_Sha256Length', N'C') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [CK_ValueImage_Sha256Length];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.CK_ValueImage_LabIdentity', N'C') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP CONSTRAINT [CK_ValueImage_LabIdentity];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ValueImage', N'LabAnalysisKey') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP COLUMN [LabAnalysisKey];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ValueImage', N'ImageSha256') IS NOT NULL
    ALTER TABLE [dbo].[ValueImage] DROP COLUMN [ImageSha256], [LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.UQ_LabAnalysis_SeriesSample', N'UQ') IS NOT NULL
    ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [UQ_LabAnalysis_SeriesSample];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.UQ_Observation_LabAnalysisKey', N'UQ') IS NOT NULL
    ALTER TABLE [dbo].[Observation] DROP CONSTRAINT [UQ_Observation_LabAnalysisKey];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.Observation', N'LabAnalysisKey') IS NOT NULL
    ALTER TABLE [dbo].[Observation] DROP COLUMN [LabAnalysisKey];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF OBJECT_ID(N'dbo.CK_UserAccount_TokenVersion', N'C') IS NOT NULL
    ALTER TABLE [dbo].[UserAccount] DROP CONSTRAINT [CK_UserAccount_TokenVersion];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.UserAccount') AND c.name = 'TokenVersion';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[UserAccount] DROP CONSTRAINT [' + @df + ']');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.UserAccount', N'TokenVersion') IS NOT NULL
    ALTER TABLE [dbo].[UserAccount] DROP COLUMN [TokenVersion];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'OutputSuffix') IS NOT NULL
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [OutputSuffix];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'RequiresCalibration') IS NOT NULL
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [RequiresCalibration];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodReference') IS NOT NULL
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [MethodReference];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

IF COL_LENGTH(N'dbo.ProcessingStep', N'MethodAuthor') IS NOT NULL
    ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [MethodAuthor];
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
