-- Migration: v2.6.0 -> v2.7.0
-- Platform: mssql
-- Rollback: v2.6.0_to_v2.7.0_mssql_rollback.sql
--
-- Organization tenancy. Every existing row and user account joins one
-- organization, modelEAU: the first account (lowest UserAccount_ID) becomes its
-- admin and the platform admin, every other account a member. Rows get no
-- owning account, so only admins edit them until an owner is assigned.
-- Existing datasets keep NULL dates and cannot be shared until dates are set.
--
-- One transaction. Row-level security is created last, after the backfill, so
-- no predicate filters the work (it filters sysadmin too).

IF EXISTS (SELECT 1 FROM [dbo].[SchemaVersion] WHERE [Version] = N'2.7.0')
BEGIN
    PRINT 'Already at v2.7.0; nothing to do.';
    SET NOEXEC ON;
END
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;
GO

-- An error rolls everything back, but some clients go on to the next batch: the
-- check after each one stops the rest from running outside the transaction.

CREATE TABLE [dbo].[Organization] (
    [Organization_ID] INT IDENTITY(1,1) NOT NULL,
    [Name] NVARCHAR(255) NOT NULL,
    [CreatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT [PK_Organization] PRIMARY KEY ([Organization_ID]),
    CONSTRAINT [UQ_Organization_Name] UNIQUE ([Name])
);

CREATE TABLE [dbo].[CampaignChannel] (
    [CampaignChannel_ID] INT IDENTITY(1,1) NOT NULL,
    [Campaign_ID] INT NOT NULL,
    [Channel_ID] INT NOT NULL,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CampaignChannel] PRIMARY KEY ([CampaignChannel_ID]),
    CONSTRAINT [UQ_CampaignChannel_Campaign_Channel] UNIQUE ([Campaign_ID], [Channel_ID])
);

CREATE TABLE [dbo].[CampaignMembership] (
    [CampaignMembership_ID] INT IDENTITY(1,1) NOT NULL,
    [Campaign_ID] INT NOT NULL,
    [UserAccount_ID] INT NOT NULL,
    [Role] NVARCHAR(10) NOT NULL,
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_CampaignMembership] PRIMARY KEY ([CampaignMembership_ID]),
    CONSTRAINT [UQ_CampaignMembership_Campaign_User] UNIQUE ([Campaign_ID], [UserAccount_ID]),
    CONSTRAINT [CK_CampaignMembership_Role] CHECK ([Role] IN ('admin', 'editor', 'viewer'))
);

CREATE TABLE [dbo].[DatasetShare] (
    [DatasetShare_ID] INT IDENTITY(1,1) NOT NULL,
    [Dataset_ID] INT NOT NULL,
    [Organization_ID] INT NOT NULL,
    [CreatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME(),
    [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int),
    CONSTRAINT [PK_DatasetShare] PRIMARY KEY ([DatasetShare_ID]),
    CONSTRAINT [UQ_DatasetShare_Dataset_Org] UNIQUE ([Dataset_ID], [Organization_ID])
);

CREATE TABLE [dbo].[Invite] (
    [Invite_ID] INT IDENTITY(1,1) NOT NULL,
    [Organization_ID] INT NOT NULL,
    [Role] NVARCHAR(10) NOT NULL,
    [Campaign_ID] INT,
    [CampaignRole] NVARCHAR(10),
    [TokenHash] NVARCHAR(64) NOT NULL,
    [ExpiresAt] DATETIME2(7) NOT NULL,
    [CreatedByAccount_ID] INT NOT NULL,
    [CreatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME(),
    [AcceptedByAccount_ID] INT,
    [AcceptedAt] DATETIME2(7),
    CONSTRAINT [PK_Invite] PRIMARY KEY ([Invite_ID]),
    CONSTRAINT [UQ_Invite_TokenHash] UNIQUE ([TokenHash]),
    CONSTRAINT [CK_Invite_Role] CHECK ([Role] IN ('admin', 'member', 'guest')),
    CONSTRAINT [CK_Invite_CampaignRole] CHECK ([CampaignRole] IS NULL OR [CampaignRole] IN ('admin', 'editor', 'viewer'))
);

CREATE TABLE [dbo].[Membership] (
    [Membership_ID] INT IDENTITY(1,1) NOT NULL,
    [UserAccount_ID] INT NOT NULL,
    [Organization_ID] INT NOT NULL,
    [Role] NVARCHAR(10) NOT NULL,
    [CreatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT [PK_Membership] PRIMARY KEY ([Membership_ID]),
    CONSTRAINT [UQ_Membership_User_Org] UNIQUE ([UserAccount_ID], [Organization_ID]),
    CONSTRAINT [CK_Membership_Role] CHECK ([Role] IN ('admin', 'member', 'guest'))
);

CREATE TABLE [dbo].[ServiceToken] (
    [ServiceToken_ID] INT IDENTITY(1,1) NOT NULL,
    [Organization_ID] INT NOT NULL,
    [Label] NVARCHAR(100) NOT NULL,
    [TokenHash] NVARCHAR(64) NOT NULL,
    [CreatedByAccount_ID] INT,
    [CreatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME(),
    [RevokedAt] DATETIME2(7),
    CONSTRAINT [PK_ServiceToken] PRIMARY KEY ([ServiceToken_ID]),
    CONSTRAINT [UQ_ServiceToken_TokenHash] UNIQUE ([TokenHash])
);

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- ---------------------------------------------------------------------------
-- The modelEAU organization. Stamping the session with it makes every OrgId
-- column added below fill its existing rows with modelEAU through its default.
-- ---------------------------------------------------------------------------

INSERT INTO [dbo].[Organization] ([Name]) VALUES (N'modelEAU');
DECLARE @OrgId int = SCOPE_IDENTITY();
EXEC sp_set_session_context N'OrgId', @OrgId;

ALTER TABLE [dbo].[AnalysisSeries] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[AnalysisSeriesAxis] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Annotation] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[AuditLog] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Campaign] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Campaign] ADD [OwnerAccount_ID] INT DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int);

ALTER TABLE [dbo].[CampaignEquipment] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[CampaignSamplingLocation] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Channel] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Channel] ADD [OwnerAccount_ID] INT DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int);

ALTER TABLE [dbo].[ChannelAxis] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[ChannelPortHistory] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[ChannelTrait] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[ControlLoop] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[ControlLoopApplication] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[ControlLoopPort] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[DASLocationHistory] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[DataAcquisitionSystem] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Dataset] ADD [StartDateTime] DATETIME2(7);

ALTER TABLE [dbo].[Dataset] ADD [EndDateTime] DATETIME2(7);

ALTER TABLE [dbo].[Dataset] ADD [OwnerAccount_ID] INT DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int);

ALTER TABLE [dbo].[Dataset] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[DatasetChannel] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Equipment] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Equipment] ADD [OwnerAccount_ID] INT DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int);

ALTER TABLE [dbo].[EquipmentLocationHistory] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[EquipmentWiringHistory] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Event] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[LabAnalysis] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[LabExperiment] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[LabPanel] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[LabPanelSeries] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Observation] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Person] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[ProcessUnit] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[ProcessingLineage] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[ProcessingStep] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Sample] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[SamplingPoint] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[SignalInterface] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[SignalInterfacePort] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Site] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[Site] ADD [OwnerAccount_ID] INT DEFAULT CAST(SESSION_CONTEXT(N'UserId') AS int);

ALTER TABLE [dbo].[Stream] ADD [OrgId] INT NOT NULL DEFAULT CAST(SESSION_CONTEXT(N'OrgId') AS int);

ALTER TABLE [dbo].[UserAccount] ADD [IsPlatformAdmin] BIT NOT NULL DEFAULT 0;

CREATE INDEX [IX_AnalysisSeries_OrgId] ON [dbo].[AnalysisSeries] ([OrgId]);

CREATE INDEX [IX_AnalysisSeriesAxis_OrgId] ON [dbo].[AnalysisSeriesAxis] ([OrgId]);

CREATE INDEX [IX_Annotation_OrgId] ON [dbo].[Annotation] ([OrgId]);

CREATE INDEX [IX_AuditLog_OrgId] ON [dbo].[AuditLog] ([OrgId]);

CREATE INDEX [IX_Campaign_OrgId] ON [dbo].[Campaign] ([OrgId]);

CREATE INDEX [IX_CampaignEquipment_OrgId] ON [dbo].[CampaignEquipment] ([OrgId]);

CREATE INDEX [IX_CampaignSamplingLocation_OrgId] ON [dbo].[CampaignSamplingLocation] ([OrgId]);

CREATE INDEX [IX_Channel_OrgId] ON [dbo].[Channel] ([OrgId]);

CREATE INDEX [IX_ChannelAxis_OrgId] ON [dbo].[ChannelAxis] ([OrgId]);

CREATE INDEX [IX_ChannelPortHistory_OrgId] ON [dbo].[ChannelPortHistory] ([OrgId]);

CREATE INDEX [IX_ChannelTrait_OrgId] ON [dbo].[ChannelTrait] ([OrgId]);

CREATE INDEX [IX_ControlLoop_OrgId] ON [dbo].[ControlLoop] ([OrgId]);

CREATE INDEX [IX_ControlLoopApplication_OrgId] ON [dbo].[ControlLoopApplication] ([OrgId]);

CREATE INDEX [IX_ControlLoopPort_OrgId] ON [dbo].[ControlLoopPort] ([OrgId]);

CREATE INDEX [IX_DASLocationHistory_OrgId] ON [dbo].[DASLocationHistory] ([OrgId]);

CREATE INDEX [IX_DataAcquisitionSystem_OrgId] ON [dbo].[DataAcquisitionSystem] ([OrgId]);

CREATE INDEX [IX_Dataset_OrgId] ON [dbo].[Dataset] ([OrgId]);

CREATE INDEX [IX_DatasetChannel_OrgId] ON [dbo].[DatasetChannel] ([OrgId]);

CREATE INDEX [IX_Equipment_OrgId] ON [dbo].[Equipment] ([OrgId]);

CREATE INDEX [IX_EquipmentLocationHistory_OrgId] ON [dbo].[EquipmentLocationHistory] ([OrgId]);

CREATE INDEX [IX_EquipmentWiringHistory_OrgId] ON [dbo].[EquipmentWiringHistory] ([OrgId]);

CREATE INDEX [IX_Event_OrgId] ON [dbo].[Event] ([OrgId]);

CREATE INDEX [IX_LabAnalysis_OrgId] ON [dbo].[LabAnalysis] ([OrgId]);

CREATE INDEX [IX_LabExperiment_OrgId] ON [dbo].[LabExperiment] ([OrgId]);

CREATE INDEX [IX_LabPanel_OrgId] ON [dbo].[LabPanel] ([OrgId]);

CREATE INDEX [IX_LabPanelSeries_OrgId] ON [dbo].[LabPanelSeries] ([OrgId]);

CREATE INDEX [IX_Observation_OrgId] ON [dbo].[Observation] ([OrgId]);

CREATE INDEX [IX_Person_OrgId] ON [dbo].[Person] ([OrgId]);

CREATE INDEX [IX_ProcessUnit_OrgId] ON [dbo].[ProcessUnit] ([OrgId]);

CREATE INDEX [IX_ProcessingLineage_OrgId] ON [dbo].[ProcessingLineage] ([OrgId]);

CREATE INDEX [IX_ProcessingStep_OrgId] ON [dbo].[ProcessingStep] ([OrgId]);

CREATE INDEX [IX_Sample_OrgId] ON [dbo].[Sample] ([OrgId]);

CREATE INDEX [IX_SamplingPoint_OrgId] ON [dbo].[SamplingPoint] ([OrgId]);

CREATE INDEX [IX_SignalInterface_OrgId] ON [dbo].[SignalInterface] ([OrgId]);

CREATE INDEX [IX_SignalInterfacePort_OrgId] ON [dbo].[SignalInterfacePort] ([OrgId]);

CREATE INDEX [IX_Site_OrgId] ON [dbo].[Site] ([OrgId]);

CREATE INDEX [IX_Stream_OrgId] ON [dbo].[Stream] ([OrgId]);

CREATE INDEX [IX_CampaignChannel_OrgId] ON [dbo].[CampaignChannel] ([OrgId]);

CREATE INDEX [IX_CampaignMembership_OrgId] ON [dbo].[CampaignMembership] ([OrgId]);

CREATE INDEX [IX_CampaignMembership_User] ON [dbo].[CampaignMembership] ([UserAccount_ID]);

CREATE INDEX [IX_DatasetShare_Organization_Dataset] ON [dbo].[DatasetShare] ([Organization_ID], [Dataset_ID]);

CREATE INDEX [IX_DatasetShare_OrgId] ON [dbo].[DatasetShare] ([OrgId]);

CREATE INDEX [IX_ServiceToken_Organization_ID] ON [dbo].[ServiceToken] ([Organization_ID]);

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[Dataset] ADD CONSTRAINT [CK_Dataset_DateRange] CHECK (StartDateTime IS NULL OR EndDateTime IS NULL OR StartDateTime <= EndDateTime);

GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

ALTER TABLE [dbo].[AnalysisSeries] ADD CONSTRAINT [FK_AnalysisSeries_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[AnalysisSeriesAxis] ADD CONSTRAINT [FK_AnalysisSeriesAxis_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Annotation] ADD CONSTRAINT [FK_Annotation_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[AuditLog] ADD CONSTRAINT [FK_AuditLog_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Campaign] ADD CONSTRAINT [FK_Campaign_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Campaign] ADD CONSTRAINT [FK_Campaign_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);

ALTER TABLE [dbo].[CampaignEquipment] ADD CONSTRAINT [FK_CampaignEquipment_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[CampaignSamplingLocation] ADD CONSTRAINT [FK_CampaignSamplingLocation_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Channel] ADD CONSTRAINT [FK_Channel_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);

ALTER TABLE [dbo].[ChannelAxis] ADD CONSTRAINT [FK_ChannelAxis_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[ChannelPortHistory] ADD CONSTRAINT [FK_ChannelPortHistory_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[ChannelTrait] ADD CONSTRAINT [FK_ChannelTrait_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[ControlLoop] ADD CONSTRAINT [FK_ControlLoop_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[ControlLoopApplication] ADD CONSTRAINT [FK_ControlLoopApplication_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[ControlLoopPort] ADD CONSTRAINT [FK_ControlLoopPort_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[DASLocationHistory] ADD CONSTRAINT [FK_DASLocationHistory_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[DataAcquisitionSystem] ADD CONSTRAINT [FK_DataAcquisitionSystem_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Dataset] ADD CONSTRAINT [FK_Dataset_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);

ALTER TABLE [dbo].[Dataset] ADD CONSTRAINT [FK_Dataset_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[DatasetChannel] ADD CONSTRAINT [FK_DatasetChannel_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Equipment] ADD CONSTRAINT [FK_Equipment_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Equipment] ADD CONSTRAINT [FK_Equipment_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);

ALTER TABLE [dbo].[EquipmentLocationHistory] ADD CONSTRAINT [FK_EquipmentLocationHistory_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[EquipmentWiringHistory] ADD CONSTRAINT [FK_EquipmentWiringHistory_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Event] ADD CONSTRAINT [FK_Event_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[LabAnalysis] ADD CONSTRAINT [FK_LabAnalysis_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[LabExperiment] ADD CONSTRAINT [FK_LabExperiment_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[LabPanel] ADD CONSTRAINT [FK_LabPanel_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[LabPanelSeries] ADD CONSTRAINT [FK_LabPanelSeries_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Observation] ADD CONSTRAINT [FK_Observation_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Person] ADD CONSTRAINT [FK_Person_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[ProcessUnit] ADD CONSTRAINT [FK_ProcessUnit_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[ProcessingLineage] ADD CONSTRAINT [FK_ProcessingLineage_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[ProcessingStep] ADD CONSTRAINT [FK_ProcessingStep_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[SamplingPoint] ADD CONSTRAINT [FK_SamplingPoint_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[SignalInterface] ADD CONSTRAINT [FK_SignalInterface_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[SignalInterfacePort] ADD CONSTRAINT [FK_SignalInterfacePort_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Site] ADD CONSTRAINT [FK_Site_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Site] ADD CONSTRAINT [FK_Site_OwnerAccount_ID] FOREIGN KEY ([OwnerAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);

ALTER TABLE [dbo].[Stream] ADD CONSTRAINT [FK_Stream_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[CampaignChannel] ADD CONSTRAINT [FK_CampaignChannel_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);

ALTER TABLE [dbo].[CampaignChannel] ADD CONSTRAINT [FK_CampaignChannel_Channel_ID] FOREIGN KEY ([Channel_ID]) REFERENCES [dbo].[Channel] ([Stream_ID]);

ALTER TABLE [dbo].[CampaignChannel] ADD CONSTRAINT [FK_CampaignChannel_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[CampaignMembership] ADD CONSTRAINT [FK_CampaignMembership_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);

ALTER TABLE [dbo].[CampaignMembership] ADD CONSTRAINT [FK_CampaignMembership_UserAccount_ID] FOREIGN KEY ([UserAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);

ALTER TABLE [dbo].[CampaignMembership] ADD CONSTRAINT [FK_CampaignMembership_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[DatasetShare] ADD CONSTRAINT [FK_DatasetShare_Dataset_ID] FOREIGN KEY ([Dataset_ID]) REFERENCES [dbo].[Dataset] ([Dataset_ID]);

ALTER TABLE [dbo].[DatasetShare] ADD CONSTRAINT [FK_DatasetShare_Organization_ID] FOREIGN KEY ([Organization_ID]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[DatasetShare] ADD CONSTRAINT [FK_DatasetShare_OrgId] FOREIGN KEY ([OrgId]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Invite] ADD CONSTRAINT [FK_Invite_Organization_ID] FOREIGN KEY ([Organization_ID]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[Invite] ADD CONSTRAINT [FK_Invite_Campaign_ID] FOREIGN KEY ([Campaign_ID]) REFERENCES [dbo].[Campaign] ([Campaign_ID]);

ALTER TABLE [dbo].[Invite] ADD CONSTRAINT [FK_Invite_CreatedByAccount_ID] FOREIGN KEY ([CreatedByAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);

ALTER TABLE [dbo].[Invite] ADD CONSTRAINT [FK_Invite_AcceptedByAccount_ID] FOREIGN KEY ([AcceptedByAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);

ALTER TABLE [dbo].[Membership] ADD CONSTRAINT [FK_Membership_UserAccount_ID] FOREIGN KEY ([UserAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);

ALTER TABLE [dbo].[Membership] ADD CONSTRAINT [FK_Membership_Organization_ID] FOREIGN KEY ([Organization_ID]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[ServiceToken] ADD CONSTRAINT [FK_ServiceToken_Organization_ID] FOREIGN KEY ([Organization_ID]) REFERENCES [dbo].[Organization] ([Organization_ID]);

ALTER TABLE [dbo].[ServiceToken] ADD CONSTRAINT [FK_ServiceToken_CreatedByAccount_ID] FOREIGN KEY ([CreatedByAccount_ID]) REFERENCES [dbo].[UserAccount] ([UserAccount_ID]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- ---------------------------------------------------------------------------
-- Every existing account joins modelEAU.
-- ---------------------------------------------------------------------------

DECLARE @OrgId int = (SELECT [Organization_ID] FROM [dbo].[Organization] WHERE [Name] = N'modelEAU');
DECLARE @First int = (SELECT MIN([UserAccount_ID]) FROM [dbo].[UserAccount]);
INSERT INTO [dbo].[Membership] ([UserAccount_ID], [Organization_ID], [Role])
SELECT [UserAccount_ID], @OrgId, CASE WHEN [UserAccount_ID] = @First THEN N'admin' ELSE N'member' END
FROM [dbo].[UserAccount];
UPDATE [dbo].[UserAccount] SET [IsPlatformAdmin] = 1 WHERE [UserAccount_ID] = @First;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

-- ---------------------------------------------------------------------------
-- Row-level security
-- ---------------------------------------------------------------------------

CREATE SCHEMA rls;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_org(@OrgId int)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_read_Channel(@OrgId int, @Stream_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 FROM dbo.[DatasetChannel] AS dc JOIN dbo.[DatasetShare] AS s ON s.[Dataset_ID] = dc.[Dataset_ID] WHERE dc.[Channel_ID] = @Stream_ID AND dc.[OrgId] = @OrgId AND s.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_read_Dataset(@OrgId int, @Dataset_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 FROM dbo.[DatasetShare] AS s WHERE s.[Dataset_ID] = @Dataset_ID AND s.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_read_DatasetChannel(@OrgId int, @Dataset_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 FROM dbo.[DatasetShare] AS s WHERE s.[Dataset_ID] = @Dataset_ID AND s.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_read_DatasetShare(@OrgId int, @Organization_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 WHERE @Organization_ID = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_read_Observation(@OrgId int, @Channel_ID INT, @Timestamp DATETIME2(7))
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 FROM dbo.[DatasetChannel] AS dc JOIN dbo.[DatasetShare] AS s ON s.[Dataset_ID] = dc.[Dataset_ID] JOIN dbo.[Dataset] AS d ON d.[Dataset_ID] = dc.[Dataset_ID] WHERE dc.[Channel_ID] = @Channel_ID AND dc.[OrgId] = @OrgId AND s.[OrgId] = @OrgId AND d.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int) AND @Timestamp >= d.[StartDateTime] AND @Timestamp <= d.[EndDateTime]);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_read_Stream(@OrgId int, @Stream_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    WHERE @OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS int)
       OR EXISTS (SELECT 1 FROM dbo.[DatasetChannel] AS dc JOIN dbo.[DatasetShare] AS s ON s.[Dataset_ID] = dc.[Dataset_ID] WHERE dc.[Channel_ID] = @Stream_ID AND dc.[OrgId] = @OrgId AND s.[OrgId] = @OrgId AND s.[Organization_ID] = CAST(SESSION_CONTEXT(N'OrgId') AS int));
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_Observation(@Observation_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    FROM dbo.[Observation] AS p
    CROSS APPLY rls.fn_read_Observation(p.[OrgId], p.[Channel_ID], p.[Timestamp])
    WHERE p.[Observation_ID] = @Observation_ID;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

CREATE FUNCTION rls.fn_Observation_write(@Observation_ID INT)
RETURNS TABLE
WITH SCHEMABINDING
AS RETURN
    SELECT 1 AS allowed
    FROM dbo.[Observation] AS p
    CROSS APPLY rls.fn_org(p.[OrgId])
    WHERE p.[Observation_ID] = @Observation_ID;
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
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
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Campaign],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Campaign] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Campaign] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignChannel],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignChannel] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignChannel] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignEquipment],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignEquipment] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignEquipment] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignMembership],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignMembership] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignMembership] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignSamplingLocation],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignSamplingLocation] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[CampaignSamplingLocation] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_Channel([OrgId], [Stream_ID]) ON dbo.[Channel],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Channel] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Channel] AFTER UPDATE,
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
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Dataset] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_read_DatasetChannel([OrgId], [Dataset_ID]) ON dbo.[DatasetChannel],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetChannel] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetChannel] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetChannel] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_read_DatasetShare([OrgId], [Organization_ID]) ON dbo.[DatasetShare],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetShare] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetShare] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[DatasetShare] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Equipment],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Equipment] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Equipment] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentLocationHistory],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentLocationHistory] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentLocationHistory] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentWiringHistory],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentWiringHistory] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[EquipmentWiringHistory] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Event],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Event] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Event] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[LabAnalysis],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabAnalysis] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabAnalysis] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[LabExperiment],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabExperiment] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabExperiment] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanel],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanel] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanel] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanelSeries],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanelSeries] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[LabPanelSeries] AFTER UPDATE,
    ADD FILTER PREDICATE rls.fn_read_Observation([OrgId], [Channel_ID], [Timestamp]) ON dbo.[Observation],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Observation] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Person],
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Person] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Person] AFTER UPDATE,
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
    ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Stream] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[Value],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[Value] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[ValueImage],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueImage] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[ValueMatrix],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueMatrix] BEFORE DELETE,
    ADD FILTER PREDICATE rls.fn_Observation([Observation_ID]) ON dbo.[ValueVector],
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] AFTER INSERT,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] AFTER UPDATE,
    ADD BLOCK PREDICATE rls.fn_Observation_write([Observation_ID]) ON dbo.[ValueVector] BEFORE DELETE
    WITH (STATE = ON);
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

INSERT INTO [dbo].[SchemaVersion] ([Version], [Description]) VALUES (N'2.7.0', N'Organization tenancy: Organization, Membership, Invite and ServiceToken, UserAccount.IsPlatformAdmin, an OrgId on every organization-owned table isolated by row-level security, and an owning user account on Site, Equipment, Channel and Campaign.');
GO
IF @@TRANCOUNT = 0 SET NOEXEC ON;
GO

COMMIT TRANSACTION;
GO

SET NOEXEC OFF;
GO
