-- Rollback: v2.7.0 -> v2.6.0
-- Platform: mssql
-- Forward: v2.6.0_to_v2.7.0_mssql.sql
--
-- Refuses to run once a second organization exists: v2.6.0 has no way to keep
-- organizations apart, so their rows would merge. Dropped with the v2.7.0
-- tables: organizations, memberships, invites, service tokens, dataset shares,
-- campaign roles and channel lists; dropped with the v2.7.0 columns: row owners,
-- platform admin flags and dataset dates. Every other row stays.
--
-- One transaction. Row-level security goes first, so nothing below is filtered.

IF NOT EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.7.0')
BEGIN
    PRINT 'Not at v2.7.0; nothing to roll back.';
    SET NOEXEC ON;
END
GO

IF (SELECT COUNT(*) FROM [dbo].[Organization]) > 1
BEGIN
    RAISERROR('More than one organization exists; rolling back to v2.6.0 would merge their data.', 16, 1);
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

-- An error rolls everything back, but some clients go on to the next batch: the
-- check after each one stops the rest from running outside the transaction.

DROP SECURITY POLICY rls.OrgPolicy;
DROP FUNCTION rls.fn_Observation;
DROP FUNCTION rls.fn_Observation_write;
DROP FUNCTION rls.fn_read_Observation;
DROP FUNCTION rls.fn_read_Channel;
DROP FUNCTION rls.fn_read_Dataset;
DROP FUNCTION rls.fn_read_DatasetChannel;
DROP FUNCTION rls.fn_read_DatasetShare;
DROP FUNCTION rls.fn_read_Stream;
DROP FUNCTION rls.fn_org;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DROP SCHEMA rls;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.7.0';

ALTER TABLE [dbo].[CampaignChannel] DROP CONSTRAINT [FK_CampaignChannel_Campaign_ID];

ALTER TABLE [dbo].[CampaignChannel] DROP CONSTRAINT [FK_CampaignChannel_Channel_ID];

ALTER TABLE [dbo].[CampaignChannel] DROP CONSTRAINT [FK_CampaignChannel_OrgId];

ALTER TABLE [dbo].[CampaignMembership] DROP CONSTRAINT [FK_CampaignMembership_Campaign_ID];

ALTER TABLE [dbo].[CampaignMembership] DROP CONSTRAINT [FK_CampaignMembership_UserAccount_ID];

ALTER TABLE [dbo].[CampaignMembership] DROP CONSTRAINT [FK_CampaignMembership_OrgId];

ALTER TABLE [dbo].[DatasetShare] DROP CONSTRAINT [FK_DatasetShare_Dataset_ID];

ALTER TABLE [dbo].[DatasetShare] DROP CONSTRAINT [FK_DatasetShare_Organization_ID];

ALTER TABLE [dbo].[DatasetShare] DROP CONSTRAINT [FK_DatasetShare_OrgId];

ALTER TABLE [dbo].[Invite] DROP CONSTRAINT [FK_Invite_Organization_ID];

ALTER TABLE [dbo].[Invite] DROP CONSTRAINT [FK_Invite_Campaign_ID];

ALTER TABLE [dbo].[Invite] DROP CONSTRAINT [FK_Invite_CreatedByAccount_ID];

ALTER TABLE [dbo].[Invite] DROP CONSTRAINT [FK_Invite_AcceptedByAccount_ID];

ALTER TABLE [dbo].[Membership] DROP CONSTRAINT [FK_Membership_UserAccount_ID];

ALTER TABLE [dbo].[Membership] DROP CONSTRAINT [FK_Membership_Organization_ID];

ALTER TABLE [dbo].[ServiceToken] DROP CONSTRAINT [FK_ServiceToken_Organization_ID];

ALTER TABLE [dbo].[ServiceToken] DROP CONSTRAINT [FK_ServiceToken_CreatedByAccount_ID];

ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [FK_AnalysisSeries_OrgId];

ALTER TABLE [dbo].[AnalysisSeriesAxis] DROP CONSTRAINT [FK_AnalysisSeriesAxis_OrgId];

ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [FK_Annotation_OrgId];

ALTER TABLE [dbo].[AuditLog] DROP CONSTRAINT [FK_AuditLog_OrgId];

ALTER TABLE [dbo].[Campaign] DROP CONSTRAINT [FK_Campaign_OrgId];

ALTER TABLE [dbo].[Campaign] DROP CONSTRAINT [FK_Campaign_OwnerAccount_ID];

ALTER TABLE [dbo].[CampaignEquipment] DROP CONSTRAINT [FK_CampaignEquipment_OrgId];

ALTER TABLE [dbo].[CampaignSamplingLocation] DROP CONSTRAINT [FK_CampaignSamplingLocation_OrgId];

ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [FK_Channel_OrgId];

ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [FK_Channel_OwnerAccount_ID];

ALTER TABLE [dbo].[ChannelAxis] DROP CONSTRAINT [FK_ChannelAxis_OrgId];

ALTER TABLE [dbo].[ChannelPortHistory] DROP CONSTRAINT [FK_ChannelPortHistory_OrgId];

ALTER TABLE [dbo].[ChannelTrait] DROP CONSTRAINT [FK_ChannelTrait_OrgId];

ALTER TABLE [dbo].[ControlLoop] DROP CONSTRAINT [FK_ControlLoop_OrgId];

ALTER TABLE [dbo].[ControlLoopApplication] DROP CONSTRAINT [FK_ControlLoopApplication_OrgId];

ALTER TABLE [dbo].[ControlLoopPort] DROP CONSTRAINT [FK_ControlLoopPort_OrgId];

ALTER TABLE [dbo].[DASLocationHistory] DROP CONSTRAINT [FK_DASLocationHistory_OrgId];

ALTER TABLE [dbo].[DataAcquisitionSystem] DROP CONSTRAINT [FK_DataAcquisitionSystem_OrgId];

ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [FK_Dataset_OwnerAccount_ID];

ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [FK_Dataset_OrgId];

ALTER TABLE [dbo].[DatasetChannel] DROP CONSTRAINT [FK_DatasetChannel_OrgId];

ALTER TABLE [dbo].[Equipment] DROP CONSTRAINT [FK_Equipment_OrgId];

ALTER TABLE [dbo].[Equipment] DROP CONSTRAINT [FK_Equipment_OwnerAccount_ID];

ALTER TABLE [dbo].[EquipmentLocationHistory] DROP CONSTRAINT [FK_EquipmentLocationHistory_OrgId];

ALTER TABLE [dbo].[EquipmentWiringHistory] DROP CONSTRAINT [FK_EquipmentWiringHistory_OrgId];

ALTER TABLE [dbo].[Event] DROP CONSTRAINT [FK_Event_OrgId];

ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [FK_LabAnalysis_OrgId];

ALTER TABLE [dbo].[LabExperiment] DROP CONSTRAINT [FK_LabExperiment_OrgId];

ALTER TABLE [dbo].[LabPanel] DROP CONSTRAINT [FK_LabPanel_OrgId];

ALTER TABLE [dbo].[LabPanelSeries] DROP CONSTRAINT [FK_LabPanelSeries_OrgId];

ALTER TABLE [dbo].[Observation] DROP CONSTRAINT [FK_Observation_OrgId];

ALTER TABLE [dbo].[Person] DROP CONSTRAINT [FK_Person_OrgId];

ALTER TABLE [dbo].[ProcessUnit] DROP CONSTRAINT [FK_ProcessUnit_OrgId];

ALTER TABLE [dbo].[ProcessingLineage] DROP CONSTRAINT [FK_ProcessingLineage_OrgId];

ALTER TABLE [dbo].[ProcessingStep] DROP CONSTRAINT [FK_ProcessingStep_OrgId];

ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [FK_Sample_OrgId];

ALTER TABLE [dbo].[SamplingPoint] DROP CONSTRAINT [FK_SamplingPoint_OrgId];

ALTER TABLE [dbo].[SignalInterface] DROP CONSTRAINT [FK_SignalInterface_OrgId];

ALTER TABLE [dbo].[SignalInterfacePort] DROP CONSTRAINT [FK_SignalInterfacePort_OrgId];

ALTER TABLE [dbo].[Site] DROP CONSTRAINT [FK_Site_OrgId];

ALTER TABLE [dbo].[Site] DROP CONSTRAINT [FK_Site_OwnerAccount_ID];

ALTER TABLE [dbo].[Stream] DROP CONSTRAINT [FK_Stream_OrgId];

ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [CK_Dataset_DateRange];

DROP INDEX [IX_CampaignChannel_OrgId] ON [dbo].[CampaignChannel];

DROP INDEX [IX_CampaignMembership_OrgId] ON [dbo].[CampaignMembership];

DROP INDEX [IX_CampaignMembership_User] ON [dbo].[CampaignMembership];

DROP INDEX [IX_DatasetShare_Organization_Dataset] ON [dbo].[DatasetShare];

DROP INDEX [IX_DatasetShare_OrgId] ON [dbo].[DatasetShare];

DROP INDEX [IX_ServiceToken_Organization_ID] ON [dbo].[ServiceToken];

DROP INDEX [IX_AnalysisSeries_OrgId] ON [dbo].[AnalysisSeries];

DROP INDEX [IX_AnalysisSeriesAxis_OrgId] ON [dbo].[AnalysisSeriesAxis];

DROP INDEX [IX_Annotation_OrgId] ON [dbo].[Annotation];

DROP INDEX [IX_AuditLog_OrgId] ON [dbo].[AuditLog];

DROP INDEX [IX_Campaign_OrgId] ON [dbo].[Campaign];

DROP INDEX [IX_CampaignEquipment_OrgId] ON [dbo].[CampaignEquipment];

DROP INDEX [IX_CampaignSamplingLocation_OrgId] ON [dbo].[CampaignSamplingLocation];

DROP INDEX [IX_Channel_OrgId] ON [dbo].[Channel];

DROP INDEX [IX_ChannelAxis_OrgId] ON [dbo].[ChannelAxis];

DROP INDEX [IX_ChannelPortHistory_OrgId] ON [dbo].[ChannelPortHistory];

DROP INDEX [IX_ChannelTrait_OrgId] ON [dbo].[ChannelTrait];

DROP INDEX [IX_ControlLoop_OrgId] ON [dbo].[ControlLoop];

DROP INDEX [IX_ControlLoopApplication_OrgId] ON [dbo].[ControlLoopApplication];

DROP INDEX [IX_ControlLoopPort_OrgId] ON [dbo].[ControlLoopPort];

DROP INDEX [IX_DASLocationHistory_OrgId] ON [dbo].[DASLocationHistory];

DROP INDEX [IX_DataAcquisitionSystem_OrgId] ON [dbo].[DataAcquisitionSystem];

DROP INDEX [IX_Dataset_OrgId] ON [dbo].[Dataset];

DROP INDEX [IX_DatasetChannel_OrgId] ON [dbo].[DatasetChannel];

DROP INDEX [IX_Equipment_OrgId] ON [dbo].[Equipment];

DROP INDEX [IX_EquipmentLocationHistory_OrgId] ON [dbo].[EquipmentLocationHistory];

DROP INDEX [IX_EquipmentWiringHistory_OrgId] ON [dbo].[EquipmentWiringHistory];

DROP INDEX [IX_Event_OrgId] ON [dbo].[Event];

DROP INDEX [IX_LabAnalysis_OrgId] ON [dbo].[LabAnalysis];

DROP INDEX [IX_LabExperiment_OrgId] ON [dbo].[LabExperiment];

DROP INDEX [IX_LabPanel_OrgId] ON [dbo].[LabPanel];

DROP INDEX [IX_LabPanelSeries_OrgId] ON [dbo].[LabPanelSeries];

DROP INDEX [IX_Observation_OrgId] ON [dbo].[Observation];

DROP INDEX [IX_Person_OrgId] ON [dbo].[Person];

DROP INDEX [IX_ProcessUnit_OrgId] ON [dbo].[ProcessUnit];

DROP INDEX [IX_ProcessingLineage_OrgId] ON [dbo].[ProcessingLineage];

DROP INDEX [IX_ProcessingStep_OrgId] ON [dbo].[ProcessingStep];

DROP INDEX [IX_Sample_OrgId] ON [dbo].[Sample];

DROP INDEX [IX_SamplingPoint_OrgId] ON [dbo].[SamplingPoint];

DROP INDEX [IX_SignalInterface_OrgId] ON [dbo].[SignalInterface];

DROP INDEX [IX_SignalInterfacePort_OrgId] ON [dbo].[SignalInterfacePort];

DROP INDEX [IX_Site_OrgId] ON [dbo].[Site];

DROP INDEX [IX_Stream_OrgId] ON [dbo].[Stream];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.AnalysisSeries') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[AnalysisSeries] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[AnalysisSeries] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.AnalysisSeriesAxis') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[AnalysisSeriesAxis] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[AnalysisSeriesAxis] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Annotation') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Annotation] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Annotation] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.AuditLog') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[AuditLog] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[AuditLog] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Campaign') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Campaign] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Campaign] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Campaign') AND c.name = 'OwnerAccount_ID';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Campaign] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Campaign] DROP COLUMN [OwnerAccount_ID];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.CampaignEquipment') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[CampaignEquipment] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[CampaignEquipment] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.CampaignSamplingLocation') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[CampaignSamplingLocation] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[CampaignSamplingLocation] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Channel') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Channel] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Channel') AND c.name = 'OwnerAccount_ID';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Channel] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Channel] DROP COLUMN [OwnerAccount_ID];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.ChannelAxis') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[ChannelAxis] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ChannelAxis] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.ChannelPortHistory') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[ChannelPortHistory] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ChannelPortHistory] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.ChannelTrait') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[ChannelTrait] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ChannelTrait] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.ControlLoop') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[ControlLoop] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ControlLoop] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.ControlLoopApplication') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[ControlLoopApplication] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ControlLoopApplication] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.ControlLoopPort') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[ControlLoopPort] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ControlLoopPort] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.DASLocationHistory') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[DASLocationHistory] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[DASLocationHistory] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.DataAcquisitionSystem') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[DataAcquisitionSystem] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[DataAcquisitionSystem] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Dataset') AND c.name = 'StartDateTime';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Dataset] DROP COLUMN [StartDateTime];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Dataset') AND c.name = 'EndDateTime';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Dataset] DROP COLUMN [EndDateTime];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Dataset') AND c.name = 'OwnerAccount_ID';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Dataset] DROP COLUMN [OwnerAccount_ID];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Dataset') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Dataset] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Dataset] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.DatasetChannel') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[DatasetChannel] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[DatasetChannel] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Equipment') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Equipment] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Equipment] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Equipment') AND c.name = 'OwnerAccount_ID';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Equipment] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Equipment] DROP COLUMN [OwnerAccount_ID];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.EquipmentLocationHistory') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[EquipmentLocationHistory] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[EquipmentLocationHistory] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.EquipmentWiringHistory') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[EquipmentWiringHistory] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[EquipmentWiringHistory] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Event') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Event] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Event] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.LabAnalysis') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[LabAnalysis] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[LabAnalysis] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.LabExperiment') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[LabExperiment] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[LabExperiment] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.LabPanel') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[LabPanel] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[LabPanel] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.LabPanelSeries') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[LabPanelSeries] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[LabPanelSeries] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Observation') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Observation] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Observation] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Person') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Person] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Person] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.ProcessUnit') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[ProcessUnit] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ProcessUnit] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.ProcessingLineage') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[ProcessingLineage] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ProcessingLineage] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.ProcessingStep') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[ProcessingStep] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[ProcessingStep] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Sample') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Sample] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Sample] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.SamplingPoint') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[SamplingPoint] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[SamplingPoint] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.SignalInterface') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[SignalInterface] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[SignalInterface] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.SignalInterfacePort') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[SignalInterfacePort] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[SignalInterfacePort] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Site') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Site] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Site] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Site') AND c.name = 'OwnerAccount_ID';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Site] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Site] DROP COLUMN [OwnerAccount_ID];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.Stream') AND c.name = 'OrgId';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[Stream] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Stream] DROP COLUMN [OrgId];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

DECLARE @df NVARCHAR(200);
SELECT @df = dc.name FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id
WHERE dc.parent_object_id = OBJECT_ID('dbo.UserAccount') AND c.name = 'IsPlatformAdmin';
IF @df IS NOT NULL EXEC('ALTER TABLE [dbo].[UserAccount] DROP CONSTRAINT [' + @df + ']');

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[UserAccount] DROP COLUMN [IsPlatformAdmin];

DROP TABLE [dbo].[ServiceToken];

DROP TABLE [dbo].[Membership];

DROP TABLE [dbo].[Invite];

DROP TABLE [dbo].[DatasetShare];

DROP TABLE [dbo].[CampaignMembership];

DROP TABLE [dbo].[CampaignChannel];

DROP TABLE [dbo].[Organization];

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
