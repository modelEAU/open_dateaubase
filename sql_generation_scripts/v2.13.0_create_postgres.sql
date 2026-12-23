-- Baseline CREATE script for schema v2.13.0
-- Platform: postgres
-- Generated: 2026-12-23 21:02:49 UTC

CREATE SCHEMA IF NOT EXISTS "dbo";

CREATE OR REPLACE FUNCTION "dbo"."utf8_sha256"(value text) RETURNS bytea
    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
    AS $$ SELECT sha256(convert_to(value, 'UTF8')) $$;

CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE "dbo"."AnnotationKind" (
    "AnnotationKind_ID" INTEGER NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Description" VARCHAR(500),
    "Color" VARCHAR(7),
    CONSTRAINT "PK_AnnotationKind" PRIMARY KEY ("AnnotationKind_ID")
);

CREATE TABLE "dbo"."BinKind" (
    "BinKind_ID" INTEGER NOT NULL,
    "Name" VARCHAR(30) NOT NULL,
    "Description" VARCHAR(300),
    CONSTRAINT "PK_BinKind" PRIMARY KEY ("BinKind_ID")
);

CREATE TABLE "dbo"."CampaignKind" (
    "CampaignKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Description" VARCHAR(300),
    CONSTRAINT "PK_CampaignKind" PRIMARY KEY ("CampaignKind_ID")
);

CREATE TABLE "dbo"."ChannelKind" (
    "ChannelKind_ID" INTEGER NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(200),
    CONSTRAINT "PK_ChannelKind" PRIMARY KEY ("ChannelKind_ID")
);

CREATE TABLE "dbo"."ControlLoopPortKind" (
    "ControlLoopPortKind_ID" INTEGER NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(200),
    CONSTRAINT "PK_ControlLoopPortKind" PRIMARY KEY ("ControlLoopPortKind_ID")
);

CREATE TABLE "dbo"."ControllerKind" (
    "ControllerKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Description" VARCHAR(500),
    CONSTRAINT "PK_ControllerKind" PRIMARY KEY ("ControllerKind_ID")
);

CREATE TABLE "dbo"."DataAcquisitionSystemKind" (
    "DataAcquisitionSystemKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Description" VARCHAR(500),
    CONSTRAINT "PK_DataAcquisitionSystemKind" PRIMARY KEY ("DataAcquisitionSystemKind_ID")
);

CREATE TABLE "dbo"."DataProvenanceKind" (
    "DataProvenanceKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(300),
    CONSTRAINT "PK_DataProvenanceKind" PRIMARY KEY ("DataProvenanceKind_ID")
);

CREATE TABLE "dbo"."EquipmentKind" (
    "EquipmentKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Description" VARCHAR(500),
    CONSTRAINT "PK_EquipmentKind" PRIMARY KEY ("EquipmentKind_ID")
);

CREATE TABLE "dbo"."EventKind" (
    "EventKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Description" VARCHAR(300),
    CONSTRAINT "PK_EventKind" PRIMARY KEY ("EventKind_ID")
);

CREATE TABLE "dbo"."OperationKind" (
    "OperationKind_ID" INTEGER NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(200),
    CONSTRAINT "PK_OperationKind" PRIMARY KEY ("OperationKind_ID")
);

CREATE TABLE "dbo"."Organization" (
    "Organization_ID" SERIAL NOT NULL,
    "Name" VARCHAR(255) NOT NULL,
    "CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    CONSTRAINT "PK_Organization" PRIMARY KEY ("Organization_ID"),
    CONSTRAINT "UQ_Organization_Name" UNIQUE ("Name")
);

CREATE TABLE "dbo"."PersonRole" (
    "PersonRole_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Description" VARCHAR(300),
    CONSTRAINT "PK_PersonRole" PRIMARY KEY ("PersonRole_ID")
);

CREATE TABLE "dbo"."ProcedureKind" (
    "ProcedureKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Description" VARCHAR(300),
    CONSTRAINT "PK_ProcedureKind" PRIMARY KEY ("ProcedureKind_ID")
);

CREATE TABLE "dbo"."ProcessUnitKind" (
    "ProcessUnitKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Category" VARCHAR(20),
    "Description" VARCHAR(300),
    CONSTRAINT "PK_ProcessUnitKind" PRIMARY KEY ("ProcessUnitKind_ID"),
    CONSTRAINT "UQ_ProcessUnitKind_Name" UNIQUE ("Name"),
    CONSTRAINT "CK_ProcessUnitKind_Category" CHECK ("Category" IS NULL OR "Category" IN ('Structural', 'Treatment', 'Conveyance'))
);

CREATE TABLE "dbo"."QualityCode" (
    "QualityCode_ID" INTEGER NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(200),
    "IsUsable" BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT "PK_QualityCode" PRIMARY KEY ("QualityCode_ID")
);

CREATE TABLE "dbo"."ReviewStatus" (
    "ReviewStatus_ID" INTEGER NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(200),
    CONSTRAINT "PK_ReviewStatus" PRIMARY KEY ("ReviewStatus_ID")
);

CREATE TABLE "dbo"."SampleCollectionKind" (
    "SampleCollectionKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(200),
    CONSTRAINT "PK_SampleCollectionKind" PRIMARY KEY ("SampleCollectionKind_ID")
);

CREATE TABLE "dbo"."SampleKind" (
    "SampleKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(200),
    CONSTRAINT "PK_SampleKind" PRIMARY KEY ("SampleKind_ID")
);

CREATE TABLE "dbo"."SampleMaterialKind" (
    "SampleMaterialKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(200),
    CONSTRAINT "PK_SampleMaterialKind" PRIMARY KEY ("SampleMaterialKind_ID")
);

CREATE TABLE "dbo"."SchemaVersion" (
    "VersionID" SERIAL NOT NULL,
    "Version" VARCHAR(20) NOT NULL,
    "AppliedDateTime" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "Description" VARCHAR(500),
    "MigrationScript" VARCHAR(200),
    CONSTRAINT "PK_SchemaVersion" PRIMARY KEY ("VersionID")
);

CREATE TABLE "dbo"."SiteKind" (
    "SiteKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Description" VARCHAR(300),
    CONSTRAINT "PK_SiteKind" PRIMARY KEY ("SiteKind_ID")
);

CREATE TABLE "dbo"."StreamKind" (
    "StreamKind_ID" INTEGER NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(200),
    CONSTRAINT "PK_StreamKind" PRIMARY KEY ("StreamKind_ID")
);

CREATE TABLE "dbo"."TreatmentStage" (
    "TreatmentStage_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "SortOrder" INTEGER NOT NULL,
    "Description" VARCHAR(300),
    CONSTRAINT "PK_TreatmentStage" PRIMARY KEY ("TreatmentStage_ID"),
    CONSTRAINT "UQ_TreatmentStage_Name" UNIQUE ("Name")
);

CREATE TABLE "dbo"."Unit" (
    "Unit_ID" SERIAL NOT NULL,
    "Unit" VARCHAR(100),
    "QUDT_IRI" VARCHAR(256),
    "UnitVector" VARCHAR(64),
    "SI_Multiplier" DOUBLE PRECISION,
    "SI_Offset" DOUBLE PRECISION,
    CONSTRAINT "PK_Unit" PRIMARY KEY ("Unit_ID")
);

CREATE TABLE "dbo"."UserAccount" (
    "UserAccount_ID" SERIAL NOT NULL,
    "Email" VARCHAR(255) NOT NULL,
    "FirstName" VARCHAR(255) NOT NULL,
    "LastName" VARCHAR(100) NOT NULL,
    "PasswordHash" VARCHAR(255) NOT NULL,
    "IsActive" BOOLEAN NOT NULL DEFAULT TRUE,
    "IsVerified" BOOLEAN NOT NULL DEFAULT TRUE,
    "IsPlatformAdmin" BOOLEAN NOT NULL DEFAULT FALSE,
    "TokenVersion" INTEGER NOT NULL DEFAULT 0,
    "CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "UpdatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    CONSTRAINT "PK_UserAccount" PRIMARY KEY ("UserAccount_ID"),
    CONSTRAINT "UQ_UserAccount_Email" UNIQUE ("Email"),
    CONSTRAINT "CK_UserAccount_TokenVersion" CHECK ("TokenVersion" >= 0)
);

CREATE TABLE "dbo"."ValueKind" (
    "ValueKind_ID" SERIAL NOT NULL,
    "Name" VARCHAR(50) NOT NULL,
    "Description" VARCHAR(200),
    CONSTRAINT "PK_ValueKind" PRIMARY KEY ("ValueKind_ID")
);

CREATE TABLE "dbo"."AnalysisSeries" (
    "Stream_ID" INTEGER NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "Parameter_ID" INTEGER NOT NULL,
    "SamplingPoint_ID" INTEGER,
    "ValueKind_ID" INTEGER NOT NULL DEFAULT 1,
    "Unit_ID" INTEGER NOT NULL,
    "Laboratory_ID" INTEGER,
    "Campaign_ID" INTEGER,
    "Description" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "UnitParameter_ID" INTEGER GENERATED ALWAYS AS (CASE WHEN "ValueKind_ID" = 4 THEN NULL ELSE "Parameter_ID" END) STORED,
    "StreamKind_ID" INTEGER GENERATED ALWAYS AS (2) STORED NOT NULL,
    CONSTRAINT "PK_AnalysisSeries" PRIMARY KEY ("Stream_ID"),
    CONSTRAINT "UQ_AnalysisSeries_Identity" UNIQUE NULLS NOT DISTINCT ("OrgId", "Parameter_ID", "SamplingPoint_ID", "ValueKind_ID", "Laboratory_ID"),
    CONSTRAINT "UQ_AnalysisSeries_Org" UNIQUE ("OrgId", "Stream_ID")
);

CREATE TABLE "dbo"."AnalysisSeriesAxis" (
    "AnalysisSeries_ID" INTEGER NOT NULL,
    "AxisRole" INTEGER NOT NULL,
    "ValueBinningAxis_ID" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_AnalysisSeriesAxis" PRIMARY KEY ("AnalysisSeries_ID", "AxisRole"),
    CONSTRAINT "CK_AnalysisSeriesAxis_AxisRole" CHECK ("AxisRole" IN (0, 1))
);

CREATE TABLE "dbo"."Annotation" (
    "Annotation_ID" SERIAL NOT NULL,
    "Stream_ID" INTEGER NOT NULL,
    "AnnotationKind_ID" INTEGER NOT NULL,
    "StartTime" TIMESTAMP(6) NOT NULL,
    "EndTime" TIMESTAMP(6),
    "AuthorPerson_ID" INTEGER,
    "Campaign_ID" INTEGER,
    "Event_ID" INTEGER,
    "Title" VARCHAR(200),
    "Comment" TEXT,
    "CreatedDateTime" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "ModifiedDateTime" TIMESTAMP(6),
    "Observation_ID" INTEGER,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_Annotation" PRIMARY KEY ("Annotation_ID"),
    CONSTRAINT "CK_Annotation_TimeRange" CHECK ("EndTime" IS NULL OR "EndTime" >= "StartTime")
);

CREATE TABLE "dbo"."AuditLog" (
    "AuditLog_ID" BIGSERIAL NOT NULL,
    "UserAccount_ID" INTEGER,
    "Action" VARCHAR(50) NOT NULL,
    "ResourceType" VARCHAR(100) NOT NULL,
    "ResourceID" VARCHAR(255),
    "Details" TEXT,
    "Timestamp" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_AuditLog" PRIMARY KEY ("AuditLog_ID")
);

CREATE TABLE "dbo"."CalibrationCurve" (
    "CalibrationCurve_ID" SERIAL NOT NULL,
    "Event_ID" INTEGER NOT NULL,
    "Channel_ID" INTEGER NOT NULL,
    "InputUnit_ID" INTEGER NOT NULL,
    "InputMin" DOUBLE PRECISION,
    "InputMax" DOUBLE PRECISION,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_CalibrationCurve" PRIMARY KEY ("CalibrationCurve_ID"),
    CONSTRAINT "UQ_CalibrationCurve_Org" UNIQUE ("OrgId", "CalibrationCurve_ID"),
    CONSTRAINT "UQ_CalibrationCurve_EventChannel" UNIQUE ("Event_ID", "Channel_ID"),
    CONSTRAINT "CK_CalibrationCurve_Range" CHECK ("InputMin" IS NULL OR "InputMax" IS NULL OR "InputMin" < "InputMax")
);

CREATE TABLE "dbo"."CalibrationCurveCoefficient" (
    "CalibrationCurve_ID" INTEGER NOT NULL,
    "Power" INTEGER NOT NULL,
    "Value" DOUBLE PRECISION NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_CalibrationCurveCoefficient" PRIMARY KEY ("CalibrationCurve_ID", "Power"),
    CONSTRAINT "CK_CalibrationCurveCoefficient_Power" CHECK ("Power" >= 0)
);

CREATE TABLE "dbo"."CalibrationReading" (
    "CalibrationReading_ID" SERIAL NOT NULL,
    "Event_ID" INTEGER NOT NULL,
    "Channel_ID" INTEGER NOT NULL,
    "ReferenceObservation_ID" INTEGER,
    "AsFoundValue" DOUBLE PRECISION NOT NULL,
    "AsLeftValue" DOUBLE PRECISION,
    "RawSignal" DOUBLE PRECISION,
    "RawSignalUnit_ID" INTEGER,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_CalibrationReading" PRIMARY KEY ("CalibrationReading_ID"),
    CONSTRAINT "UQ_CalibrationReading_Reference" UNIQUE NULLS NOT DISTINCT ("Event_ID", "Channel_ID", "ReferenceObservation_ID"),
    CONSTRAINT "CK_CalibrationReading_RawSignal" CHECK (("RawSignal" IS NULL AND "RawSignalUnit_ID" IS NULL) OR ("RawSignal" IS NOT NULL AND "RawSignalUnit_ID" IS NOT NULL))
);

CREATE TABLE "dbo"."Campaign" (
    "Campaign_ID" SERIAL NOT NULL,
    "CampaignKind_ID" INTEGER NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "Description" VARCHAR(2000),
    "CampaignStartDateTime" TIMESTAMP(6),
    "CampaignEndDateTime" TIMESTAMP(6),
    "ResponsiblePerson_ID" INTEGER,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_Campaign" PRIMARY KEY ("Campaign_ID"),
    CONSTRAINT "UQ_Campaign_Org" UNIQUE ("OrgId", "Campaign_ID"),
    CONSTRAINT "CK_Campaign_DateRange" CHECK ("CampaignStartDateTime" IS NULL OR "CampaignEndDateTime" IS NULL OR "CampaignEndDateTime" >= "CampaignStartDateTime")
);

CREATE TABLE "dbo"."CampaignChannel" (
    "CampaignChannel_ID" SERIAL NOT NULL,
    "Campaign_ID" INTEGER NOT NULL,
    "Channel_ID" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_CampaignChannel" PRIMARY KEY ("CampaignChannel_ID"),
    CONSTRAINT "UQ_CampaignChannel_Campaign_Channel" UNIQUE ("Campaign_ID", "Channel_ID")
);

CREATE TABLE "dbo"."CampaignEquipment" (
    "Campaign_ID" INTEGER NOT NULL,
    "Equipment_ID" INTEGER NOT NULL,
    "Role" VARCHAR(100),
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_CampaignEquipment" PRIMARY KEY ("Campaign_ID", "Equipment_ID")
);

CREATE TABLE "dbo"."CampaignMembership" (
    "CampaignMembership_ID" SERIAL NOT NULL,
    "Campaign_ID" INTEGER NOT NULL,
    "UserAccount_ID" INTEGER NOT NULL,
    "Role" VARCHAR(10) NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_CampaignMembership" PRIMARY KEY ("CampaignMembership_ID"),
    CONSTRAINT "UQ_CampaignMembership_Campaign_User" UNIQUE ("Campaign_ID", "UserAccount_ID"),
    CONSTRAINT "CK_CampaignMembership_Role" CHECK ("Role" IN ('admin', 'editor', 'viewer'))
);

CREATE TABLE "dbo"."CampaignSamplingLocation" (
    "Campaign_ID" INTEGER NOT NULL,
    "SamplingPoint_ID" INTEGER NOT NULL,
    "Role" VARCHAR(100),
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_CampaignSamplingLocation" PRIMARY KEY ("Campaign_ID", "SamplingPoint_ID")
);

CREATE TABLE "dbo"."CampaignWorkbook" (
    "CampaignWorkbook_ID" SERIAL NOT NULL,
    "Campaign_ID" INTEGER NOT NULL,
    "ImportRecipe_ID" INTEGER,
    "Name" VARCHAR(200) NOT NULL,
    "Description" VARCHAR(2000),
    "TargetKind" VARCHAR(30) NOT NULL,
    "RecipeJson" TEXT NOT NULL,
    "ConfigJson" TEXT NOT NULL,
    "CommittedHashesJson" TEXT NOT NULL DEFAULT '[]',
    "CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "UpdatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_CampaignWorkbook" PRIMARY KEY ("CampaignWorkbook_ID"),
    CONSTRAINT "CK_CampaignWorkbook_TargetKind" CHECK ("TargetKind" IN ('lab', 'sensor', 'event', 'calibration'))
);

CREATE TABLE "dbo"."Channel" (
    "Stream_ID" INTEGER NOT NULL,
    "SignalInterface_ID" INTEGER,
    "TagName" VARCHAR(200),
    "ParentChannel_ID" INTEGER,
    "ChannelKind_ID" INTEGER NOT NULL DEFAULT 1,
    "Parameter_ID" INTEGER,
    "DataProvenanceKind_ID" INTEGER,
    "ProducedByStep_ID" INTEGER,
    "ValueKind_ID" INTEGER NOT NULL DEFAULT 1,
    "Unit_ID" INTEGER,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    "ParentChannelKind_ID" INTEGER GENERATED ALWAYS AS (CASE WHEN "ParentChannel_ID" IS NULL THEN NULL ELSE 1 END) STORED,
    "UnitParameter_ID" INTEGER GENERATED ALWAYS AS (CASE WHEN "ValueKind_ID" = 4 OR "ChannelKind_ID" IN (2, 3) THEN NULL ELSE "Parameter_ID" END) STORED,
    "StreamKind_ID" INTEGER GENERATED ALWAYS AS (1) STORED NOT NULL,
    CONSTRAINT "PK_Channel" PRIMARY KEY ("Stream_ID"),
    CONSTRAINT "UQ_Channel_ParentTarget" UNIQUE ("Stream_ID", "SignalInterface_ID", "ChannelKind_ID"),
    CONSTRAINT "UQ_Channel_Org" UNIQUE ("OrgId", "Stream_ID"),
    CONSTRAINT "CK_Channel_ParentIsSubSignal" CHECK ("ParentChannel_ID" IS NULL OR ("ChannelKind_ID" <> 1 AND "ProducedByStep_ID" IS NULL AND "SignalInterface_ID" IS NOT NULL)),
    CONSTRAINT "CK_Channel_HasOrigin" CHECK ("SignalInterface_ID" IS NOT NULL OR "ProducedByStep_ID" IS NOT NULL),
    CONSTRAINT "CK_Channel_TagIffNotDerived" CHECK (("ProducedByStep_ID" IS NULL AND "TagName" IS NOT NULL) OR ("ProducedByStep_ID" IS NOT NULL AND "TagName" IS NULL)),
    CONSTRAINT "CK_Channel_MeasurementHasUnit" CHECK ("UnitParameter_ID" IS NULL OR "Unit_ID" IS NOT NULL)
);

CREATE TABLE "dbo"."ChannelAxis" (
    "Channel_ID" INTEGER NOT NULL,
    "AxisRole" INTEGER NOT NULL,
    "ValueBinningAxis_ID" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ChannelAxis" PRIMARY KEY ("Channel_ID", "AxisRole"),
    CONSTRAINT "CK_MetaDataAxis_AxisRole" CHECK ("AxisRole" IN (0, 1))
);

CREATE TABLE "dbo"."ChannelPortHistory" (
    "ChannelPortHistory_ID" SERIAL NOT NULL,
    "Channel_ID" INTEGER NOT NULL,
    "SignalInterfacePort_ID" INTEGER,
    "ValidFrom" TIMESTAMP(6) NOT NULL,
    "ValidTo" TIMESTAMP(6),
    "GatingNote" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ChannelPortHistory" PRIMARY KEY ("ChannelPortHistory_ID"),
    CONSTRAINT "CK_ChannelPortHistory_ValidRange" CHECK ("ValidTo" IS NULL OR "ValidTo" > "ValidFrom")
);

CREATE TABLE "dbo"."ChannelTrait" (
    "Stream_ID" INTEGER NOT NULL,
    "OperationKind_ID" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ChannelTrait" PRIMARY KEY ("Stream_ID", "OperationKind_ID")
);

CREATE TABLE "dbo"."ControlLoop" (
    "ControlLoop_ID" SERIAL NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "ControllerKind_ID" INTEGER NOT NULL,
    "FallbackControlLoop_ID" INTEGER,
    "AlgorithmReference" VARCHAR(500),
    "Description" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ControlLoop" PRIMARY KEY ("ControlLoop_ID"),
    CONSTRAINT "UQ_ControlLoop_Org" UNIQUE ("OrgId", "ControlLoop_ID")
);

CREATE TABLE "dbo"."ControlLoopApplication" (
    "ControlLoopApplication_ID" SERIAL NOT NULL,
    "ControlLoop_ID" INTEGER NOT NULL,
    "StartTime" TIMESTAMP(6) NOT NULL,
    "EndTime" TIMESTAMP(6),
    "Parameters" TEXT,
    "AppliedByPerson_ID" INTEGER,
    "Notes" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ControlLoopApplication" PRIMARY KEY ("ControlLoopApplication_ID"),
    CONSTRAINT "CK_ControlLoopApplication_TimeRange" CHECK ("EndTime" IS NULL OR "EndTime" > "StartTime")
);

CREATE TABLE "dbo"."ControlLoopPort" (
    "ControlLoopPort_ID" SERIAL NOT NULL,
    "ControlLoop_ID" INTEGER NOT NULL,
    "Stream_ID" INTEGER NOT NULL,
    "ControlLoopPortKind_ID" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ControlLoopPort" PRIMARY KEY ("ControlLoopPort_ID")
);

CREATE TABLE "dbo"."DASLocationHistory" (
    "DASLocationHistory_ID" SERIAL NOT NULL,
    "DataAcquisitionSystem_ID" INTEGER NOT NULL,
    "Site_ID" INTEGER NOT NULL,
    "Campaign_ID" INTEGER,
    "ValidFrom" TIMESTAMP(6) NOT NULL,
    "ValidTo" TIMESTAMP(6),
    "Notes" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_DASLocationHistory" PRIMARY KEY ("DASLocationHistory_ID"),
    CONSTRAINT "CK_DASLocationHistory_ValidRange" CHECK ("ValidTo" IS NULL OR "ValidTo" > "ValidFrom")
);

CREATE TABLE "dbo"."DataAcquisitionSystem" (
    "DataAcquisitionSystem_ID" SERIAL NOT NULL,
    "ParentSystem_ID" INTEGER,
    "Name" VARCHAR(200) NOT NULL,
    "DataAcquisitionSystemKind_ID" INTEGER,
    "Manufacturer" VARCHAR(100),
    "Model" VARCHAR(100),
    "Description" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_DataAcquisitionSystem" PRIMARY KEY ("DataAcquisitionSystem_ID"),
    CONSTRAINT "UQ_DataAcquisitionSystem_Org" UNIQUE ("OrgId", "DataAcquisitionSystem_ID")
);

CREATE TABLE "dbo"."Dataset" (
    "Dataset_ID" SERIAL NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "Description" VARCHAR(2000),
    "Purpose" VARCHAR(500),
    "CreatedOn" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "CreatedByPerson_ID" INTEGER,
    "StartDateTime" TIMESTAMP(6),
    "EndDateTime" TIMESTAMP(6),
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_Dataset" PRIMARY KEY ("Dataset_ID"),
    CONSTRAINT "UQ_Dataset_Org" UNIQUE ("OrgId", "Dataset_ID"),
    CONSTRAINT "CK_Dataset_DateRange" CHECK ("StartDateTime" IS NULL OR "EndDateTime" IS NULL OR "StartDateTime" <= "EndDateTime")
);

CREATE TABLE "dbo"."DatasetChannel" (
    "Dataset_ID" INTEGER NOT NULL,
    "Channel_ID" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_DatasetChannel" PRIMARY KEY ("Dataset_ID", "Channel_ID")
);

CREATE TABLE "dbo"."DatasetShare" (
    "DatasetShare_ID" SERIAL NOT NULL,
    "Dataset_ID" INTEGER NOT NULL,
    "Organization_ID" INTEGER NOT NULL,
    "CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_DatasetShare" PRIMARY KEY ("DatasetShare_ID"),
    CONSTRAINT "UQ_DatasetShare_Dataset_Org" UNIQUE ("Dataset_ID", "Organization_ID")
);

CREATE TABLE "dbo"."Equipment" (
    "Equipment_ID" SERIAL NOT NULL,
    "EquipmentModel_ID" INTEGER,
    "Identifier" VARCHAR(100) NOT NULL,
    "SerialNumber" VARCHAR(100),
    "Owner" TEXT,
    "StorageLocation" VARCHAR(100),
    "ManualLocation" VARCHAR(1000),
    "PurchaseDate" DATE,
    "IsActive" BOOLEAN NOT NULL DEFAULT TRUE,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_Equipment" PRIMARY KEY ("Equipment_ID"),
    CONSTRAINT "UQ_Equipment_Org" UNIQUE ("OrgId", "Equipment_ID")
);

CREATE TABLE "dbo"."EquipmentLocationHistory" (
    "EquipmentLocationHistory_ID" SERIAL NOT NULL,
    "Equipment_ID" INTEGER NOT NULL,
    "SamplingPoint_ID" INTEGER NOT NULL,
    "ValidFrom" TIMESTAMP(6) NOT NULL,
    "ValidTo" TIMESTAMP(6),
    "Campaign_ID" INTEGER,
    "Notes" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_EquipmentLocationHistory" PRIMARY KEY ("EquipmentLocationHistory_ID"),
    CONSTRAINT "CK_EquipmentLocationHistory_ValidRange" CHECK ("ValidTo" IS NULL OR "ValidTo" > "ValidFrom")
);

CREATE TABLE "dbo"."EquipmentModel" (
    "EquipmentModel_ID" SERIAL NOT NULL,
    "EquipmentModel" VARCHAR(100) NOT NULL,
    "Method" VARCHAR(100),
    "Functions" TEXT,
    "Manufacturer" VARCHAR(100) NOT NULL,
    "EquipmentKind_ID" INTEGER,
    CONSTRAINT "PK_EquipmentModel" PRIMARY KEY ("EquipmentModel_ID")
);

CREATE TABLE "dbo"."EquipmentModelHasParameter" (
    "EquipmentModel_ID" INTEGER NOT NULL,
    "Parameter_ID" INTEGER NOT NULL,
    CONSTRAINT "PK_EquipmentModelHasParameter" PRIMARY KEY ("EquipmentModel_ID", "Parameter_ID")
);

CREATE TABLE "dbo"."EquipmentModelHasProcedures" (
    "EquipmentModelHasProcedures_ID" SERIAL NOT NULL,
    "EquipmentModel_ID" INTEGER NOT NULL,
    "Procedure_ID" INTEGER NOT NULL,
    "OrgId" INTEGER DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_EquipmentModelHasProcedures" PRIMARY KEY ("EquipmentModelHasProcedures_ID"),
    CONSTRAINT "UQ_EquipmentModelHasProcedures_Link" UNIQUE NULLS NOT DISTINCT ("OrgId", "EquipmentModel_ID", "Procedure_ID")
);

CREATE TABLE "dbo"."EquipmentWiringHistory" (
    "EquipmentWiringHistory_ID" SERIAL NOT NULL,
    "Equipment_ID" INTEGER NOT NULL,
    "SignalInterface_ID" INTEGER NOT NULL,
    "SignalInterfacePort_ID" INTEGER,
    "ValidFrom" TIMESTAMP(6) NOT NULL,
    "ValidTo" TIMESTAMP(6),
    "Note" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_EquipmentWiringHistory" PRIMARY KEY ("EquipmentWiringHistory_ID"),
    CONSTRAINT "CK_EquipmentWiringHistory_ValidRange" CHECK ("ValidTo" IS NULL OR "ValidTo" > "ValidFrom")
);

CREATE TABLE "dbo"."Event" (
    "Event_ID" SERIAL NOT NULL,
    "Channel_ID" INTEGER,
    "Equipment_ID" INTEGER,
    "SignalInterface_ID" INTEGER,
    "DataAcquisitionSystem_ID" INTEGER,
    "SamplingPoint_ID" INTEGER,
    "ProcessUnit_ID" INTEGER,
    "Site_ID" INTEGER,
    "Campaign_ID" INTEGER,
    "EventKind_ID" INTEGER NOT NULL,
    "EventDateTimeStart" TIMESTAMP(6) NOT NULL,
    "IsInstantaneous" BOOLEAN NOT NULL DEFAULT FALSE,
    "EventDateTimeEnd" TIMESTAMP(6),
    "PerformedByPerson_ID" INTEGER,
    "RecordedByPerson_ID" INTEGER,
    "Notes" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_Event" PRIMARY KEY ("Event_ID"),
    CONSTRAINT "UQ_Event_Org" UNIQUE ("OrgId", "Event_ID"),
    CONSTRAINT "CK_Event_ExclusiveArc" CHECK ((CASE WHEN "Channel_ID" IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN "Equipment_ID" IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN "SignalInterface_ID" IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN "DataAcquisitionSystem_ID" IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN "SamplingPoint_ID" IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN "ProcessUnit_ID" IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN "Site_ID" IS NOT NULL THEN 1 ELSE 0 END +
 CASE WHEN "Campaign_ID" IS NOT NULL THEN 1 ELSE 0 END) = 1),
    CONSTRAINT "CK_Event_TimeRange" CHECK ("EventDateTimeEnd" IS NULL OR "EventDateTimeEnd" >= "EventDateTimeStart"),
    CONSTRAINT "CK_Event_InstantaneousNoEnd" CHECK ("IsInstantaneous" = FALSE OR "EventDateTimeEnd" IS NULL)
);

CREATE TABLE "dbo"."HydrologicalCharacteristics" (
    "Watershed_ID" INTEGER NOT NULL,
    "UrbanArea" REAL,
    "Forest" REAL,
    "Wetlands" REAL,
    "Cropland" REAL,
    "Meadow" REAL,
    "Grassland" REAL,
    CONSTRAINT "PK_HydrologicalCharacteristics" PRIMARY KEY ("Watershed_ID")
);

CREATE TABLE "dbo"."ImportRecipe" (
    "ImportRecipe_ID" SERIAL NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "Description" VARCHAR(2000),
    "TargetKind" VARCHAR(30) NOT NULL,
    "Visibility" VARCHAR(30) NOT NULL DEFAULT 'org',
    "SchemaVersion" VARCHAR(20) NOT NULL DEFAULT '1.0',
    "RecipeJson" TEXT NOT NULL,
    "CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "UpdatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ImportRecipe" PRIMARY KEY ("ImportRecipe_ID"),
    CONSTRAINT "UQ_ImportRecipe_Org" UNIQUE ("OrgId", "ImportRecipe_ID"),
    CONSTRAINT "CK_ImportRecipe_TargetKind" CHECK ("TargetKind" IN ('lab', 'sensor', 'event', 'calibration')),
    CONSTRAINT "CK_ImportRecipe_Visibility" CHECK ("Visibility" IN ('private', 'org', 'shared_orgs', 'public_template'))
);

CREATE TABLE "dbo"."ImportRecipeShare" (
    "ImportRecipeShare_ID" SERIAL NOT NULL,
    "ImportRecipe_ID" INTEGER NOT NULL,
    "Organization_ID" INTEGER NOT NULL,
    "CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ImportRecipeShare" PRIMARY KEY ("ImportRecipeShare_ID"),
    CONSTRAINT "UQ_ImportRecipeShare_Recipe_Org" UNIQUE ("ImportRecipe_ID", "Organization_ID")
);

CREATE TABLE "dbo"."Invite" (
    "Invite_ID" SERIAL NOT NULL,
    "Organization_ID" INTEGER NOT NULL,
    "Role" VARCHAR(10) NOT NULL,
    "Campaign_ID" INTEGER,
    "CampaignRole" VARCHAR(10),
    "TokenHash" VARCHAR(64) NOT NULL,
    "ExpiresAt" TIMESTAMP(6) NOT NULL,
    "CreatedByAccount_ID" INTEGER NOT NULL,
    "CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "AcceptedByAccount_ID" INTEGER,
    "AcceptedAt" TIMESTAMP(6),
    CONSTRAINT "PK_Invite" PRIMARY KEY ("Invite_ID"),
    CONSTRAINT "UQ_Invite_TokenHash" UNIQUE ("TokenHash"),
    CONSTRAINT "CK_Invite_Role" CHECK ("Role" IN ('admin', 'member', 'guest')),
    CONSTRAINT "CK_Invite_CampaignRole" CHECK ("CampaignRole" IS NULL OR "CampaignRole" IN ('admin', 'editor', 'viewer'))
);

CREATE TABLE "dbo"."LabAnalysis" (
    "LabAnalysis_ID" SERIAL NOT NULL,
    "LabExperiment_ID" INTEGER NOT NULL,
    "AnalysisSeries_ID" INTEGER NOT NULL,
    "Sample_ID" INTEGER NOT NULL,
    "Replicate" INTEGER NOT NULL DEFAULT 1,
    "QualityCode_ID" INTEGER,
    "ReviewStatus_ID" INTEGER NOT NULL DEFAULT 1,
    "ReviewedByPerson_ID" INTEGER,
    "ReviewDateTime" TIMESTAMP(6),
    "Laboratory_ID" INTEGER,
    "Equipment_ID" INTEGER,
    "AnalystPerson_ID" INTEGER,
    "Procedure_ID" INTEGER,
    "AnalysisDateTime" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "Notes" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_LabAnalysis" PRIMARY KEY ("LabAnalysis_ID"),
    CONSTRAINT "UQ_LabAnalysis_Identity" UNIQUE ("LabExperiment_ID", "AnalysisSeries_ID", "Sample_ID", "Replicate"),
    CONSTRAINT "UQ_LabAnalysis_SeriesSample" UNIQUE ("LabAnalysis_ID", "AnalysisSeries_ID", "Sample_ID"),
    CONSTRAINT "UQ_LabAnalysis_Org" UNIQUE ("OrgId", "LabAnalysis_ID")
);

CREATE TABLE "dbo"."LabExperiment" (
    "LabExperiment_ID" SERIAL NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "Campaign_ID" INTEGER,
    "ExperimentDateTime" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "Description" TEXT,
    "CreatedByPerson_ID" INTEGER,
    "LabPanel_ID" INTEGER,
    "Event_ID" INTEGER,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_LabExperiment" PRIMARY KEY ("LabExperiment_ID"),
    CONSTRAINT "UQ_LabExperiment_Org" UNIQUE ("OrgId", "LabExperiment_ID")
);

CREATE TABLE "dbo"."LabPanel" (
    "LabPanel_ID" SERIAL NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "Description" TEXT,
    "CreatedByPerson_ID" INTEGER,
    "DefaultSampleCollectionKind_ID" INTEGER,
    "DefaultSampleKind_ID" INTEGER,
    "DefaultSampleMaterialKind_ID" INTEGER,
    "DefaultSampleEquipment_ID" INTEGER,
    "CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_LabPanel" PRIMARY KEY ("LabPanel_ID"),
    CONSTRAINT "UQ_LabPanel_Org" UNIQUE ("OrgId", "LabPanel_ID")
);

CREATE TABLE "dbo"."LabPanelSeries" (
    "LabPanel_ID" INTEGER NOT NULL,
    "AnalysisSeries_ID" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_LabPanelSeries" PRIMARY KEY ("LabPanel_ID", "AnalysisSeries_ID")
);

CREATE TABLE "dbo"."Laboratory" (
    "Laboratory_ID" SERIAL NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "Site_ID" INTEGER,
    "Description" VARCHAR(500),
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_Laboratory" PRIMARY KEY ("Laboratory_ID"),
    CONSTRAINT "UQ_Laboratory_Org" UNIQUE ("OrgId", "Laboratory_ID")
);

CREATE TABLE "dbo"."LandUse" (
    "Watershed_ID" INTEGER NOT NULL,
    "Commercial" REAL,
    "GreenSpaces" REAL,
    "Industrial" REAL,
    "Institutional" REAL,
    "Residential" REAL,
    "Agricultural" REAL,
    "Recreational" REAL,
    CONSTRAINT "PK_LandUse" PRIMARY KEY ("Watershed_ID")
);

CREATE TABLE "dbo"."Membership" (
    "Membership_ID" SERIAL NOT NULL,
    "UserAccount_ID" INTEGER NOT NULL,
    "Organization_ID" INTEGER NOT NULL,
    "Person_ID" INTEGER NOT NULL,
    "Role" VARCHAR(10) NOT NULL,
    "CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    CONSTRAINT "PK_Membership" PRIMARY KEY ("Membership_ID"),
    CONSTRAINT "UQ_Membership_User_Org" UNIQUE ("UserAccount_ID", "Organization_ID"),
    CONSTRAINT "UQ_Membership_Person" UNIQUE ("Person_ID"),
    CONSTRAINT "CK_Membership_Role" CHECK ("Role" IN ('admin', 'member', 'guest'))
);

CREATE TABLE "dbo"."Observation" (
    "Observation_ID" SERIAL NOT NULL,
    "Channel_ID" INTEGER,
    "LabAnalysis_ID" INTEGER,
    "Timestamp" TIMESTAMP(6) NOT NULL,
    "ValueKind_ID" INTEGER NOT NULL,
    "LabAnalysisKey" INTEGER GENERATED ALWAYS AS (COALESCE("LabAnalysis_ID", 0)) STORED NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_Observation" PRIMARY KEY ("Observation_ID"),
    CONSTRAINT "UQ_Observation_Obs_Kind" UNIQUE ("Observation_ID", "ValueKind_ID"),
    CONSTRAINT "UQ_Observation_LabAnalysisKey" UNIQUE ("Observation_ID", "LabAnalysisKey"),
    CONSTRAINT "UQ_Observation_Org" UNIQUE ("OrgId", "Observation_ID"),
    CONSTRAINT "CK_Observation_Source" CHECK (("Channel_ID" IS NOT NULL AND "LabAnalysis_ID" IS NULL) OR ("Channel_ID" IS NULL AND "LabAnalysis_ID" IS NOT NULL))
);

CREATE TABLE "dbo"."Parameter" (
    "Parameter_ID" SERIAL NOT NULL,
    "Parameter" VARCHAR(100),
    "Description" TEXT,
    "Ontology_IRI" VARCHAR(256),
    "ValueKind_ID" INTEGER NOT NULL DEFAULT 1,
    "QUDT_QuantityKind_IRI" VARCHAR(256),
    CONSTRAINT "PK_Parameter" PRIMARY KEY ("Parameter_ID")
);

CREATE TABLE "dbo"."ParameterHasUnit" (
    "Parameter_ID" INTEGER NOT NULL,
    "Unit_ID" INTEGER NOT NULL,
    CONSTRAINT "PK_ParameterHasUnit" PRIMARY KEY ("Parameter_ID", "Unit_ID")
);

CREATE TABLE "dbo"."Person" (
    "Person_ID" SERIAL NOT NULL,
    "LastName" VARCHAR(100),
    "FirstName" VARCHAR(255),
    "Company" TEXT,
    "PersonRole_ID" INTEGER,
    "AssignedFunctions" TEXT,
    "Email" VARCHAR(255),
    "Phone" VARCHAR(100),
    "Linkedin" VARCHAR(100),
    "Website" VARCHAR(60),
    "IsActive" BOOLEAN NOT NULL DEFAULT TRUE,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_Person" PRIMARY KEY ("Person_ID"),
    CONSTRAINT "UQ_Person_Person_Org" UNIQUE ("Person_ID", "OrgId")
);

CREATE TABLE "dbo"."Procedures" (
    "Procedure_ID" SERIAL NOT NULL,
    "ProcedureName" VARCHAR(100) NOT NULL,
    "ProcedureKind_ID" INTEGER,
    "Description" TEXT,
    "ProcedureLocation" VARCHAR(100),
    "OrgId" INTEGER DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_Procedures" PRIMARY KEY ("Procedure_ID")
);

CREATE TABLE "dbo"."ProcessUnit" (
    "ProcessUnit_ID" SERIAL NOT NULL,
    "Site_ID" INTEGER NOT NULL,
    "Tag" VARCHAR(100) NOT NULL,
    "Name" VARCHAR(255) NOT NULL,
    "Description" TEXT,
    "ProcessUnitKind_ID" INTEGER,
    "TreatmentStage_ID" INTEGER,
    "Parent_ID" INTEGER,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ProcessUnit" PRIMARY KEY ("ProcessUnit_ID"),
    CONSTRAINT "UQ_ProcessUnit_Org" UNIQUE ("OrgId", "ProcessUnit_ID"),
    CONSTRAINT "UQ_ProcessUnit_SiteTag" UNIQUE ("Site_ID", "Tag"),
    CONSTRAINT "UQ_ProcessUnit_Site" UNIQUE ("ProcessUnit_ID", "Site_ID")
);

CREATE TABLE "dbo"."ProcessingLineage" (
    "ProcessingLineage_ID" SERIAL NOT NULL,
    "ProcessingStep_ID" INTEGER NOT NULL,
    "Stream_ID" INTEGER NOT NULL,
    "StartTime" TIMESTAMP(6),
    "EndTime" TIMESTAMP(6),
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ProcessingLineage" PRIMARY KEY ("ProcessingLineage_ID"),
    CONSTRAINT "UQ_ProcessingLineage_StepStream" UNIQUE ("ProcessingStep_ID", "Stream_ID"),
    CONSTRAINT "CK_ProcessingLineage_TimeRange" CHECK ("StartTime" IS NULL OR "EndTime" IS NULL OR "EndTime" >= "StartTime")
);

CREATE TABLE "dbo"."ProcessingStep" (
    "ProcessingStep_ID" SERIAL NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "Description" TEXT,
    "MethodName" VARCHAR(200),
    "MethodVersion" VARCHAR(100),
    "OperationKind_ID" INTEGER,
    "MethodParameters" TEXT,
    "MethodParametersHash" BYTEA GENERATED ALWAYS AS ("dbo"."utf8_sha256"("MethodParameters")) STORED,
    "ExecutedDateTime" TIMESTAMP(6) NOT NULL,
    "ExecutedByPerson_ID" INTEGER,
    "Dataset_ID" INTEGER,
    "MethodAuthor" VARCHAR(200),
    "MethodReference" VARCHAR(500),
    "RequiresCalibration" BOOLEAN,
    "OutputSuffix" VARCHAR(50),
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_ProcessingStep" PRIMARY KEY ("ProcessingStep_ID"),
    CONSTRAINT "UQ_ProcessingStep_Org" UNIQUE ("OrgId", "ProcessingStep_ID"),
    CONSTRAINT "CK_ProcessingStep_ReconstructionRecipe" CHECK ("OperationKind_ID" <> 8 OR ("MethodName" IS NOT NULL AND "MethodParameters" IS NOT NULL))
);

CREATE TABLE "dbo"."Sample" (
    "Sample_ID" SERIAL NOT NULL,
    "ParentSample_ID" INTEGER,
    "SampleKind_ID" INTEGER,
    "SampleMaterialKind_ID" INTEGER,
    "SamplingPoint_ID" INTEGER,
    "Identifier" VARCHAR(100),
    "SampledByPerson_ID" INTEGER,
    "Campaign_ID" INTEGER,
    "SampleDateTimeStart" TIMESTAMP(6) NOT NULL,
    "SampleDateTimeEnd" TIMESTAMP(6),
    "SampleCollectionKind_ID" INTEGER,
    "SampleEquipment_ID" INTEGER,
    "Replicate" INTEGER NOT NULL DEFAULT 1,
    "Description" VARCHAR(500),
    "HasSamplingPoint" BOOLEAN GENERATED ALWAYS AS (CASE WHEN "SamplingPoint_ID" IS NULL THEN FALSE ELSE TRUE END) STORED NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_Sample" PRIMARY KEY ("Sample_ID"),
    CONSTRAINT "UQ_Sample_Identity" UNIQUE NULLS NOT DISTINCT ("OrgId", "SamplingPoint_ID", "SampleDateTimeStart", "SampleKind_ID", "Replicate", "ParentSample_ID", "Identifier"),
    CONSTRAINT "UQ_Sample_Org" UNIQUE ("OrgId", "Sample_ID"),
    CONSTRAINT "CK_Sample_KindOrSamplingPoint" CHECK ("SamplingPoint_ID" IS NOT NULL OR "SampleKind_ID" IS NOT NULL),
    CONSTRAINT "CK_Sample_TimeRange" CHECK ("SampleDateTimeEnd" IS NULL OR "SampleDateTimeEnd" >= "SampleDateTimeStart")
);

CREATE TABLE "dbo"."SampleKindSamplingPoint" (
    "SampleKind_ID" INTEGER NOT NULL,
    "HasSamplingPoint" BOOLEAN NOT NULL,
    CONSTRAINT "PK_SampleKindSamplingPoint" PRIMARY KEY ("SampleKind_ID", "HasSamplingPoint")
);

CREATE TABLE "dbo"."SamplingPoint" (
    "SamplingPoint_ID" SERIAL NOT NULL,
    "Site_ID" INTEGER NOT NULL,
    "SamplingPoint" VARCHAR(100) NOT NULL,
    "LatitudeWGS84" DOUBLE PRECISION,
    "LongitudeWGS84" DOUBLE PRECISION,
    "Description" TEXT,
    "PicturePath" VARCHAR(500),
    "ValidFrom" TIMESTAMP(6),
    "ValidTo" TIMESTAMP(6),
    "ProcessUnit_ID" INTEGER,
    "CreatedByCampaign_ID" INTEGER,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_SamplingPoint" PRIMARY KEY ("SamplingPoint_ID"),
    CONSTRAINT "UQ_SamplingPoint_Org" UNIQUE ("OrgId", "SamplingPoint_ID"),
    CONSTRAINT "CK_SamplingPoint_ValidRange" CHECK ("ValidFrom" IS NULL OR "ValidTo" IS NULL OR "ValidTo" >= "ValidFrom")
);

CREATE TABLE "dbo"."ServiceToken" (
    "ServiceToken_ID" SERIAL NOT NULL,
    "Organization_ID" INTEGER NOT NULL,
    "Label" VARCHAR(100) NOT NULL,
    "TokenHash" VARCHAR(64) NOT NULL,
    "CreatedByAccount_ID" INTEGER,
    "CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
    "RevokedAt" TIMESTAMP(6),
    CONSTRAINT "PK_ServiceToken" PRIMARY KEY ("ServiceToken_ID"),
    CONSTRAINT "UQ_ServiceToken_TokenHash" UNIQUE ("TokenHash")
);

CREATE TABLE "dbo"."SignalInterface" (
    "SignalInterface_ID" SERIAL NOT NULL,
    "DataAcquisitionSystem_ID" INTEGER NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "Manufacturer" VARCHAR(100),
    "Model" VARCHAR(100),
    "SerialNumber" VARCHAR(100),
    "Description" TEXT,
    "IsActive" BOOLEAN NOT NULL DEFAULT TRUE,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_SignalInterface" PRIMARY KEY ("SignalInterface_ID"),
    CONSTRAINT "UQ_SignalInterface_Org" UNIQUE ("OrgId", "SignalInterface_ID")
);

CREATE TABLE "dbo"."SignalInterfacePort" (
    "SignalInterfacePort_ID" SERIAL NOT NULL,
    "SignalInterface_ID" INTEGER NOT NULL,
    "PortIdentifier" VARCHAR(100) NOT NULL,
    "Description" TEXT,
    "IsActive" BOOLEAN NOT NULL DEFAULT TRUE,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_SignalInterfacePort" PRIMARY KEY ("SignalInterfacePort_ID"),
    CONSTRAINT "UQ_SignalInterfacePort_Org" UNIQUE ("OrgId", "SignalInterfacePort_ID")
);

CREATE TABLE "dbo"."Site" (
    "Site_ID" SERIAL NOT NULL,
    "Watershed_ID" INTEGER,
    "Name" VARCHAR(100) NOT NULL,
    "SiteKind_ID" INTEGER,
    "Description" TEXT,
    "LatitudeWGS84" DOUBLE PRECISION,
    "LongitudeWGS84" DOUBLE PRECISION,
    "StreetNumber" VARCHAR(100),
    "StreetName" VARCHAR(100),
    "City" VARCHAR(255),
    "PostCode" VARCHAR(100),
    "Province" VARCHAR(255),
    "Country" VARCHAR(255),
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_Site" PRIMARY KEY ("Site_ID"),
    CONSTRAINT "UQ_Site_Org" UNIQUE ("OrgId", "Site_ID")
);

CREATE TABLE "dbo"."Stream" (
    "Stream_ID" SERIAL NOT NULL,
    "StreamKind_ID" INTEGER NOT NULL,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    CONSTRAINT "PK_Stream" PRIMARY KEY ("Stream_ID"),
    CONSTRAINT "UQ_Stream_Stream_Kind" UNIQUE ("Stream_ID", "StreamKind_ID"),
    CONSTRAINT "UQ_Stream_Org" UNIQUE ("OrgId", "Stream_ID")
);

CREATE TABLE "dbo"."Value" (
    "Observation_ID" INTEGER NOT NULL,
    "Value" DOUBLE PRECISION,
    "QualityCode" INTEGER,
    "ValueKind_ID" INTEGER GENERATED ALWAYS AS (1) STORED NOT NULL,
    CONSTRAINT "PK_Value" PRIMARY KEY ("Observation_ID")
);

CREATE TABLE "dbo"."ValueBin" (
    "ValueBin_ID" SERIAL NOT NULL,
    "ValueBinningAxis_ID" INTEGER NOT NULL,
    "BinIndex" INTEGER NOT NULL,
    "LowerBound" DOUBLE PRECISION,
    "UpperBound" DOUBLE PRECISION,
    "NominalValue" DOUBLE PRECISION,
    CONSTRAINT "PK_ValueBin" PRIMARY KEY ("ValueBin_ID"),
    CONSTRAINT "UQ_ValueBin_AxisIndex" UNIQUE ("ValueBinningAxis_ID", "BinIndex"),
    CONSTRAINT "CK_ValueBin_BinValues" CHECK ((("LowerBound" IS NULL AND "UpperBound" IS NULL) OR ("LowerBound" IS NOT NULL AND "UpperBound" IS NOT NULL)) AND ("LowerBound" IS NULL OR "UpperBound" > "LowerBound") AND ("NominalValue" IS NOT NULL OR "LowerBound" IS NOT NULL)
)
);

CREATE TABLE "dbo"."ValueBinningAxis" (
    "ValueBinningAxis_ID" SERIAL NOT NULL,
    "Name" VARCHAR(200) NOT NULL,
    "Description" VARCHAR(500),
    "NumberOfBins" INTEGER NOT NULL,
    "Unit_ID" INTEGER NOT NULL,
    "BinKind_ID" INTEGER NOT NULL DEFAULT 1,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_ValueBinningAxis" PRIMARY KEY ("ValueBinningAxis_ID"),
    CONSTRAINT "UQ_ValueBinningAxis_Org" UNIQUE ("OrgId", "ValueBinningAxis_ID")
);

CREATE TABLE "dbo"."ValueImage" (
    "Observation_ID" INTEGER NOT NULL,
    "ImageWidth" INTEGER NOT NULL,
    "ImageHeight" INTEGER NOT NULL,
    "NumberOfChannels" INTEGER NOT NULL DEFAULT 3,
    "ImageFormat" VARCHAR(20) NOT NULL,
    "FileSizeBytes" BIGINT,
    "StorageBackend" VARCHAR(50) NOT NULL DEFAULT 'FileSystem',
    "StoragePath" VARCHAR(1000) NOT NULL,
    "Thumbnail" BYTEA,
    "QualityCode" INTEGER,
    "ImageSha256" BYTEA,
    "LabAnalysis_ID" INTEGER,
    "AnalysisSeries_ID" INTEGER,
    "Sample_ID" INTEGER,
    "LabAnalysisKey" INTEGER GENERATED ALWAYS AS (COALESCE("LabAnalysis_ID", 0)) STORED NOT NULL,
    "ValueKind_ID" INTEGER GENERATED ALWAYS AS (4) STORED NOT NULL,
    CONSTRAINT "PK_ValueImage" PRIMARY KEY ("Observation_ID"),
    CONSTRAINT "CK_ValueImage_LabIdentity" CHECK (("LabAnalysis_ID" IS NULL AND "AnalysisSeries_ID" IS NULL AND "Sample_ID" IS NULL) OR ("LabAnalysis_ID" IS NOT NULL AND "AnalysisSeries_ID" IS NOT NULL AND "Sample_ID" IS NOT NULL)),
    CONSTRAINT "CK_ValueImage_Sha256Length" CHECK (octet_length("ImageSha256") = 32)
);

CREATE TABLE "dbo"."ValueMatrix" (
    "Observation_ID" INTEGER NOT NULL,
    "RowValueBin_ID" INTEGER NOT NULL,
    "ColValueBin_ID" INTEGER NOT NULL,
    "Value" DOUBLE PRECISION,
    "QualityCode" INTEGER,
    "ValueKind_ID" INTEGER GENERATED ALWAYS AS (3) STORED NOT NULL,
    CONSTRAINT "PK_ValueMatrix" PRIMARY KEY ("Observation_ID", "RowValueBin_ID", "ColValueBin_ID")
);

CREATE TABLE "dbo"."ValueVector" (
    "Observation_ID" INTEGER NOT NULL,
    "ValueBin_ID" INTEGER NOT NULL,
    "Value" DOUBLE PRECISION,
    "QualityCode" INTEGER,
    "ValueKind_ID" INTEGER GENERATED ALWAYS AS (2) STORED NOT NULL,
    CONSTRAINT "PK_ValueVector" PRIMARY KEY ("Observation_ID", "ValueBin_ID")
);

CREATE TABLE "dbo"."Watershed" (
    "Watershed_ID" SERIAL NOT NULL,
    "Name" VARCHAR(100) NOT NULL,
    "Description" TEXT,
    "SurfaceArea" REAL,
    "ConcentrationTime" INTEGER,
    "ImperviousSurface" REAL,
    "ParentWatershed_ID" INTEGER,
    "GeometryGeoJSON" TEXT,
    "OrgId" INTEGER NOT NULL DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer,
    "OwnerAccount_ID" INTEGER DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer,
    CONSTRAINT "PK_Watershed" PRIMARY KEY ("Watershed_ID"),
    CONSTRAINT "UQ_Watershed_Org" UNIQUE ("OrgId", "Watershed_ID")
);


























CREATE INDEX "IX_UserAccount_Email" ON "dbo"."UserAccount" ("Email");


CREATE INDEX "IX_AnalysisSeries_OrgId" ON "dbo"."AnalysisSeries" ("OrgId");

CREATE INDEX "IX_AnalysisSeriesAxis_OrgId" ON "dbo"."AnalysisSeriesAxis" ("OrgId");

CREATE UNIQUE INDEX "UQ_Annotation_Identity" ON "dbo"."Annotation" ("Stream_ID", "AnnotationKind_ID", "StartTime");
CREATE INDEX "IX_Annotation_Stream_Time" ON "dbo"."Annotation" ("Stream_ID", "StartTime", "EndTime");
CREATE INDEX "IX_Annotation_Author" ON "dbo"."Annotation" ("AuthorPerson_ID", "CreatedDateTime");
CREATE INDEX "IX_Annotation_OrgId" ON "dbo"."Annotation" ("OrgId");

CREATE INDEX "IX_AuditLog_OrgId" ON "dbo"."AuditLog" ("OrgId");
CREATE INDEX "IX_AuditLog_UserAccount_ID" ON "dbo"."AuditLog" ("UserAccount_ID");
CREATE INDEX "IX_AuditLog_Timestamp" ON "dbo"."AuditLog" ("Timestamp");
CREATE INDEX "IX_AuditLog_ResourceType" ON "dbo"."AuditLog" ("ResourceType");

CREATE INDEX "IX_CalibrationCurve_Channel" ON "dbo"."CalibrationCurve" ("Channel_ID", "Event_ID");
CREATE INDEX "IX_CalibrationCurve_OrgId" ON "dbo"."CalibrationCurve" ("OrgId");

CREATE INDEX "IX_CalibrationCurveCoefficient_OrgId" ON "dbo"."CalibrationCurveCoefficient" ("OrgId");

CREATE INDEX "IX_CalibrationReading_Event" ON "dbo"."CalibrationReading" ("Event_ID");
CREATE INDEX "IX_CalibrationReading_Channel" ON "dbo"."CalibrationReading" ("Channel_ID", "Event_ID");
CREATE INDEX "IX_CalibrationReading_OrgId" ON "dbo"."CalibrationReading" ("OrgId");

CREATE UNIQUE INDEX "UQ_Campaign_Name" ON "dbo"."Campaign" ("OrgId", "Name");
CREATE INDEX "IX_Campaign_OrgId" ON "dbo"."Campaign" ("OrgId");

CREATE INDEX "IX_CampaignChannel_OrgId" ON "dbo"."CampaignChannel" ("OrgId");

CREATE INDEX "IX_CampaignEquipment_OrgId" ON "dbo"."CampaignEquipment" ("OrgId");

CREATE INDEX "IX_CampaignMembership_OrgId" ON "dbo"."CampaignMembership" ("OrgId");
CREATE INDEX "IX_CampaignMembership_User" ON "dbo"."CampaignMembership" ("UserAccount_ID");

CREATE INDEX "IX_CampaignSamplingLocation_OrgId" ON "dbo"."CampaignSamplingLocation" ("OrgId");

CREATE UNIQUE INDEX "UQ_CampaignWorkbook_Campaign_Name" ON "dbo"."CampaignWorkbook" ("Campaign_ID", "Name");
CREATE INDEX "IX_CampaignWorkbook_OrgId" ON "dbo"."CampaignWorkbook" ("OrgId");
CREATE INDEX "IX_CampaignWorkbook_Campaign_ID" ON "dbo"."CampaignWorkbook" ("Campaign_ID");
CREATE INDEX "IX_CampaignWorkbook_ImportRecipe_ID" ON "dbo"."CampaignWorkbook" ("ImportRecipe_ID");

CREATE UNIQUE INDEX "UQ_Channel_SignalStream" ON "dbo"."Channel" ("OrgId", "SignalInterface_ID", "TagName", "Parameter_ID", "DataProvenanceKind_ID") WHERE "ProducedByStep_ID" IS NULL;
CREATE UNIQUE INDEX "UQ_Channel_StepOutput" ON "dbo"."Channel" ("ProducedByStep_ID", "Parameter_ID", "ChannelKind_ID") WHERE "ProducedByStep_ID" IS NOT NULL;
CREATE INDEX "IX_Channel_ParentChannel" ON "dbo"."Channel" ("ParentChannel_ID");
CREATE INDEX "IX_Channel_OrgId" ON "dbo"."Channel" ("OrgId");

CREATE INDEX "IX_ChannelAxis_OrgId" ON "dbo"."ChannelAxis" ("OrgId");

CREATE UNIQUE INDEX "UQ_ChannelPortHistory_Start" ON "dbo"."ChannelPortHistory" ("Channel_ID", "ValidFrom");
CREATE UNIQUE INDEX "UQ_ChannelPortHistory_ActiveRow" ON "dbo"."ChannelPortHistory" ("Channel_ID") WHERE "ValidTo" IS NULL;
CREATE INDEX "IX_ChannelPortHistory_Port" ON "dbo"."ChannelPortHistory" ("SignalInterfacePort_ID", "ValidFrom");
CREATE INDEX "IX_ChannelPortHistory_OrgId" ON "dbo"."ChannelPortHistory" ("OrgId");

CREATE INDEX "IX_ChannelTrait_Stream" ON "dbo"."ChannelTrait" ("Stream_ID");
CREATE INDEX "IX_ChannelTrait_OrgId" ON "dbo"."ChannelTrait" ("OrgId");

CREATE INDEX "IX_ControlLoop_OrgId" ON "dbo"."ControlLoop" ("OrgId");

CREATE UNIQUE INDEX "UQ_ControlLoopApplication_ActiveRow" ON "dbo"."ControlLoopApplication" ("ControlLoop_ID") WHERE "EndTime" IS NULL;
CREATE INDEX "IX_ControlLoopApplication_OrgId" ON "dbo"."ControlLoopApplication" ("OrgId");

CREATE UNIQUE INDEX "UQ_ControlLoopPort_LoopStream" ON "dbo"."ControlLoopPort" ("ControlLoop_ID", "Stream_ID");
CREATE INDEX "IX_ControlLoopPort_OrgId" ON "dbo"."ControlLoopPort" ("OrgId");

CREATE UNIQUE INDEX "UQ_DASLocationHistory_Start" ON "dbo"."DASLocationHistory" ("DataAcquisitionSystem_ID", "ValidFrom");
CREATE UNIQUE INDEX "UQ_DASLocationHistory_ActivePerDAS" ON "dbo"."DASLocationHistory" ("DataAcquisitionSystem_ID") WHERE "ValidTo" IS NULL;
CREATE INDEX "IX_DASLocationHistory_Site_ValidFrom" ON "dbo"."DASLocationHistory" ("Site_ID", "ValidFrom");
CREATE INDEX "IX_DASLocationHistory_OrgId" ON "dbo"."DASLocationHistory" ("OrgId");

CREATE UNIQUE INDEX "UQ_DataAcquisitionSystem_Name" ON "dbo"."DataAcquisitionSystem" ("OrgId", "Name");
CREATE INDEX "IX_DataAcquisitionSystem_OrgId" ON "dbo"."DataAcquisitionSystem" ("OrgId");

CREATE INDEX "IX_Dataset_OrgId" ON "dbo"."Dataset" ("OrgId");

CREATE INDEX "IX_DatasetChannel_OrgId" ON "dbo"."DatasetChannel" ("OrgId");

CREATE INDEX "IX_DatasetShare_Organization_Dataset" ON "dbo"."DatasetShare" ("Organization_ID", "Dataset_ID");
CREATE INDEX "IX_DatasetShare_OrgId" ON "dbo"."DatasetShare" ("OrgId");

CREATE UNIQUE INDEX "UQ_Equipment_Identifier" ON "dbo"."Equipment" ("OrgId", "Identifier");
CREATE INDEX "IX_Equipment_OrgId" ON "dbo"."Equipment" ("OrgId");

CREATE UNIQUE INDEX "UQ_EquipmentLocationHistory_Start" ON "dbo"."EquipmentLocationHistory" ("Equipment_ID", "ValidFrom");
CREATE UNIQUE INDEX "UQ_EquipmentLocationHistory_ActiveRow" ON "dbo"."EquipmentLocationHistory" ("Equipment_ID") WHERE "ValidTo" IS NULL;
CREATE INDEX "IX_EquipmentLocationHistory_SamplingPoint" ON "dbo"."EquipmentLocationHistory" ("SamplingPoint_ID", "ValidFrom");
CREATE INDEX "IX_EquipmentLocationHistory_OrgId" ON "dbo"."EquipmentLocationHistory" ("OrgId");

CREATE UNIQUE INDEX "UQ_EquipmentModel_Name" ON "dbo"."EquipmentModel" ("Manufacturer", "EquipmentModel");



CREATE UNIQUE INDEX "UQ_EquipmentWiringHistory_Start" ON "dbo"."EquipmentWiringHistory" ("Equipment_ID", "ValidFrom");
CREATE UNIQUE INDEX "UQ_EquipmentWiringHistory_ActiveRow" ON "dbo"."EquipmentWiringHistory" ("Equipment_ID") WHERE "ValidTo" IS NULL;
CREATE INDEX "IX_EquipmentWiringHistory_Interface" ON "dbo"."EquipmentWiringHistory" ("SignalInterface_ID", "ValidFrom");
CREATE INDEX "IX_EquipmentWiringHistory_OrgId" ON "dbo"."EquipmentWiringHistory" ("OrgId");

CREATE UNIQUE INDEX "UQ_Event_Identity" ON "dbo"."Event" ("OrgId", "EventKind_ID", "Channel_ID", "Equipment_ID", "SignalInterface_ID", "DataAcquisitionSystem_ID", "SamplingPoint_ID", "ProcessUnit_ID", "Site_ID", "Campaign_ID", "EventDateTimeStart") NULLS NOT DISTINCT;
CREATE INDEX "IX_Event_Equipment_Start" ON "dbo"."Event" ("Equipment_ID", "EventDateTimeStart");
CREATE INDEX "IX_Event_Channel_Start" ON "dbo"."Event" ("Channel_ID", "EventDateTimeStart");
CREATE INDEX "IX_Event_Site_Start" ON "dbo"."Event" ("Site_ID", "EventDateTimeStart");
CREATE INDEX "IX_Event_Start" ON "dbo"."Event" ("EventDateTimeStart");
CREATE INDEX "IX_Event_OrgId" ON "dbo"."Event" ("OrgId");


CREATE UNIQUE INDEX "UQ_ImportRecipe_Name" ON "dbo"."ImportRecipe" ("OrgId", "Name");
CREATE INDEX "IX_ImportRecipe_OrgId" ON "dbo"."ImportRecipe" ("OrgId");
CREATE INDEX "IX_ImportRecipe_Visibility" ON "dbo"."ImportRecipe" ("Visibility");

CREATE INDEX "IX_ImportRecipeShare_Organization_Recipe" ON "dbo"."ImportRecipeShare" ("Organization_ID", "ImportRecipe_ID");
CREATE INDEX "IX_ImportRecipeShare_OrgId" ON "dbo"."ImportRecipeShare" ("OrgId");


CREATE INDEX "IX_LabAnalysis_OrgId" ON "dbo"."LabAnalysis" ("OrgId");

CREATE UNIQUE INDEX "UQ_LabExperiment_Session" ON "dbo"."LabExperiment" ("OrgId", "Name", "ExperimentDateTime");
CREATE UNIQUE INDEX "UQ_LabExperiment_Event" ON "dbo"."LabExperiment" ("Event_ID") WHERE "Event_ID" IS NOT NULL;
CREATE INDEX "IX_LabExperiment_OrgId" ON "dbo"."LabExperiment" ("OrgId");

CREATE UNIQUE INDEX "UQ_LabPanel_Name" ON "dbo"."LabPanel" ("OrgId", "Name");
CREATE INDEX "IX_LabPanel_OrgId" ON "dbo"."LabPanel" ("OrgId");

CREATE INDEX "IX_LabPanelSeries_OrgId" ON "dbo"."LabPanelSeries" ("OrgId");

CREATE UNIQUE INDEX "UQ_Laboratory_Name" ON "dbo"."Laboratory" ("OrgId", "Name");
CREATE INDEX "IX_Laboratory_OrgId" ON "dbo"."Laboratory" ("OrgId");



CREATE UNIQUE INDEX "UQ_Obs_Channel" ON "dbo"."Observation" ("Channel_ID", "Timestamp", "ValueKind_ID") WHERE "Channel_ID" IS NOT NULL;
CREATE UNIQUE INDEX "UQ_Obs_Lab" ON "dbo"."Observation" ("LabAnalysis_ID") WHERE "LabAnalysis_ID" IS NOT NULL;
CREATE INDEX "IX_Observation_OrgId" ON "dbo"."Observation" ("OrgId");



CREATE UNIQUE INDEX "UQ_Person_Org_Email" ON "dbo"."Person" ("OrgId", "Email") WHERE "Email" IS NOT NULL;
CREATE INDEX "IX_Person_OrgId" ON "dbo"."Person" ("OrgId");

CREATE UNIQUE INDEX "UQ_Procedures_Name" ON "dbo"."Procedures" ("OrgId", "ProcedureName") NULLS NOT DISTINCT;
CREATE INDEX "IX_Procedures_OrgId" ON "dbo"."Procedures" ("OrgId");

CREATE INDEX "IX_ProcessUnit_OrgId" ON "dbo"."ProcessUnit" ("OrgId");

CREATE INDEX "IX_ProcessingLineage_Stream" ON "dbo"."ProcessingLineage" ("Stream_ID");
CREATE INDEX "IX_Lineage_Step" ON "dbo"."ProcessingLineage" ("ProcessingStep_ID");
CREATE INDEX "IX_ProcessingLineage_OrgId" ON "dbo"."ProcessingLineage" ("OrgId");

CREATE UNIQUE INDEX "UQ_ProcessingStep_Run" ON "dbo"."ProcessingStep" ("OrgId", "MethodName", "MethodParametersHash", "ExecutedDateTime") NULLS NOT DISTINCT;
CREATE UNIQUE INDEX "UQ_ProcessingStep_Reconstruction" ON "dbo"."ProcessingStep" ("OrgId", "MethodName", "MethodParametersHash") WHERE "OperationKind_ID" = 8;
CREATE INDEX "IX_ProcessingStep_OrgId" ON "dbo"."ProcessingStep" ("OrgId");

CREATE UNIQUE INDEX "UQ_Sample_MasterStandardLot" ON "dbo"."Sample" ("OrgId", "Identifier", "SampleKind_ID") WHERE "SampleKind_ID" = 3 AND "Identifier" IS NOT NULL;
CREATE INDEX "IX_Sample_OrgId" ON "dbo"."Sample" ("OrgId");


CREATE UNIQUE INDEX "UQ_SamplingPoint_Name" ON "dbo"."SamplingPoint" ("Site_ID", "SamplingPoint");
CREATE INDEX "IX_SamplingPoint_OrgId" ON "dbo"."SamplingPoint" ("OrgId");

CREATE INDEX "IX_ServiceToken_Organization_ID" ON "dbo"."ServiceToken" ("Organization_ID");

CREATE UNIQUE INDEX "UQ_SignalInterface_DAS_Name" ON "dbo"."SignalInterface" ("DataAcquisitionSystem_ID", "Name");
CREATE INDEX "IX_SignalInterface_OrgId" ON "dbo"."SignalInterface" ("OrgId");

CREATE UNIQUE INDEX "UQ_SignalInterfacePort_Interface_PortId" ON "dbo"."SignalInterfacePort" ("SignalInterface_ID", "PortIdentifier");
CREATE INDEX "IX_SignalInterfacePort_OrgId" ON "dbo"."SignalInterfacePort" ("OrgId");

CREATE UNIQUE INDEX "UQ_Site_Name" ON "dbo"."Site" ("OrgId", "Name");
CREATE INDEX "IX_Site_OrgId" ON "dbo"."Site" ("OrgId");

CREATE INDEX "IX_Stream_OrgId" ON "dbo"."Stream" ("OrgId");



CREATE UNIQUE INDEX "UQ_ValueBinningAxis_Name" ON "dbo"."ValueBinningAxis" ("OrgId", "Name");
CREATE INDEX "IX_ValueBinningAxis_OrgId" ON "dbo"."ValueBinningAxis" ("OrgId");

CREATE UNIQUE INDEX "UQ_ValueImage_LabImage" ON "dbo"."ValueImage" ("AnalysisSeries_ID", "Sample_ID", "ImageSha256") WHERE "LabAnalysis_ID" IS NOT NULL AND "ImageSha256" IS NOT NULL;



CREATE UNIQUE INDEX "UQ_Watershed_Name" ON "dbo"."Watershed" ("OrgId", "Name");
CREATE INDEX "IX_Watershed_OrgId" ON "dbo"."Watershed" ("OrgId");

ALTER TABLE "dbo"."AnalysisSeries" ADD CONSTRAINT "FK_AnalysisSeries_Parameter_ID" FOREIGN KEY ("Parameter_ID") REFERENCES "dbo"."Parameter" ("Parameter_ID");
ALTER TABLE "dbo"."AnalysisSeries" ADD CONSTRAINT "FK_AnalysisSeries_ValueKind_ID" FOREIGN KEY ("ValueKind_ID") REFERENCES "dbo"."ValueKind" ("ValueKind_ID");
ALTER TABLE "dbo"."AnalysisSeries" ADD CONSTRAINT "FK_AnalysisSeries_Unit_ID" FOREIGN KEY ("Unit_ID") REFERENCES "dbo"."Unit" ("Unit_ID");
ALTER TABLE "dbo"."AnalysisSeries" ADD CONSTRAINT "FK_AnalysisSeries_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."AnalysisSeries" ADD CONSTRAINT "FK_AnalysisSeries_ParameterHasUnit" FOREIGN KEY ("UnitParameter_ID", "Unit_ID") REFERENCES "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID");
ALTER TABLE "dbo"."AnalysisSeries" ADD CONSTRAINT "FK_AnalysisSeries_StreamKind" FOREIGN KEY ("Stream_ID", "StreamKind_ID") REFERENCES "dbo"."Stream" ("Stream_ID", "StreamKind_ID");
ALTER TABLE "dbo"."AnalysisSeries" ADD CONSTRAINT "FK_AnalysisSeries_Stream_ID" FOREIGN KEY ("OrgId", "Stream_ID") REFERENCES "dbo"."Stream" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."AnalysisSeries" ADD CONSTRAINT "FK_AnalysisSeries_SamplingPoint_ID" FOREIGN KEY ("OrgId", "SamplingPoint_ID") REFERENCES "dbo"."SamplingPoint" ("OrgId", "SamplingPoint_ID");
ALTER TABLE "dbo"."AnalysisSeries" ADD CONSTRAINT "FK_AnalysisSeries_Laboratory_ID" FOREIGN KEY ("OrgId", "Laboratory_ID") REFERENCES "dbo"."Laboratory" ("OrgId", "Laboratory_ID");
ALTER TABLE "dbo"."AnalysisSeries" ADD CONSTRAINT "FK_AnalysisSeries_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."AnalysisSeriesAxis" ADD CONSTRAINT "FK_AnalysisSeriesAxis_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."AnalysisSeriesAxis" ADD CONSTRAINT "FK_AnalysisSeriesAxis_AnalysisSeries_ID" FOREIGN KEY ("OrgId", "AnalysisSeries_ID") REFERENCES "dbo"."AnalysisSeries" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."AnalysisSeriesAxis" ADD CONSTRAINT "FK_AnalysisSeriesAxis_ValueBinningAxis_ID" FOREIGN KEY ("OrgId", "ValueBinningAxis_ID") REFERENCES "dbo"."ValueBinningAxis" ("OrgId", "ValueBinningAxis_ID");
ALTER TABLE "dbo"."Annotation" ADD CONSTRAINT "FK_Annotation_AnnotationKind_ID" FOREIGN KEY ("AnnotationKind_ID") REFERENCES "dbo"."AnnotationKind" ("AnnotationKind_ID");
ALTER TABLE "dbo"."Annotation" ADD CONSTRAINT "FK_Annotation_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Annotation" ADD CONSTRAINT "FK_Annotation_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."Annotation" ADD CONSTRAINT "FK_Annotation_Stream_ID" FOREIGN KEY ("OrgId", "Stream_ID") REFERENCES "dbo"."Stream" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."Annotation" ADD CONSTRAINT "FK_Annotation_AuthorPerson_ID" FOREIGN KEY ("AuthorPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."Annotation" ADD CONSTRAINT "FK_Annotation_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."Annotation" ADD CONSTRAINT "FK_Annotation_Event_ID" FOREIGN KEY ("OrgId", "Event_ID") REFERENCES "dbo"."Event" ("OrgId", "Event_ID");
ALTER TABLE "dbo"."Annotation" ADD CONSTRAINT "FK_Annotation_Observation_ID" FOREIGN KEY ("OrgId", "Observation_ID") REFERENCES "dbo"."Observation" ("OrgId", "Observation_ID");
ALTER TABLE "dbo"."AuditLog" ADD CONSTRAINT "FK_AuditLog_UserAccount_ID" FOREIGN KEY ("UserAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."AuditLog" ADD CONSTRAINT "FK_AuditLog_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."CalibrationCurve" ADD CONSTRAINT "FK_CalibrationCurve_InputUnit_ID" FOREIGN KEY ("InputUnit_ID") REFERENCES "dbo"."Unit" ("Unit_ID");
ALTER TABLE "dbo"."CalibrationCurve" ADD CONSTRAINT "FK_CalibrationCurve_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."CalibrationCurve" ADD CONSTRAINT "FK_CalibrationCurve_Event_ID" FOREIGN KEY ("OrgId", "Event_ID") REFERENCES "dbo"."Event" ("OrgId", "Event_ID");
ALTER TABLE "dbo"."CalibrationCurve" ADD CONSTRAINT "FK_CalibrationCurve_Channel_ID" FOREIGN KEY ("OrgId", "Channel_ID") REFERENCES "dbo"."Channel" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."CalibrationCurveCoefficient" ADD CONSTRAINT "FK_CalibrationCurveCoefficient_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."CalibrationCurveCoefficient" ADD CONSTRAINT "FK_CalibrationCurveCoefficient_CalibrationCurve_ID" FOREIGN KEY ("OrgId", "CalibrationCurve_ID") REFERENCES "dbo"."CalibrationCurve" ("OrgId", "CalibrationCurve_ID");
ALTER TABLE "dbo"."CalibrationReading" ADD CONSTRAINT "FK_CalibrationReading_RawSignalUnit_ID" FOREIGN KEY ("RawSignalUnit_ID") REFERENCES "dbo"."Unit" ("Unit_ID");
ALTER TABLE "dbo"."CalibrationReading" ADD CONSTRAINT "FK_CalibrationReading_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."CalibrationReading" ADD CONSTRAINT "FK_CalibrationReading_Event_ID" FOREIGN KEY ("OrgId", "Event_ID") REFERENCES "dbo"."Event" ("OrgId", "Event_ID");
ALTER TABLE "dbo"."CalibrationReading" ADD CONSTRAINT "FK_CalibrationReading_Channel_ID" FOREIGN KEY ("OrgId", "Channel_ID") REFERENCES "dbo"."Channel" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."CalibrationReading" ADD CONSTRAINT "FK_CalibrationReading_ReferenceObservation_ID" FOREIGN KEY ("OrgId", "ReferenceObservation_ID") REFERENCES "dbo"."Observation" ("OrgId", "Observation_ID");
ALTER TABLE "dbo"."Campaign" ADD CONSTRAINT "FK_Campaign_CampaignKind_ID" FOREIGN KEY ("CampaignKind_ID") REFERENCES "dbo"."CampaignKind" ("CampaignKind_ID");
ALTER TABLE "dbo"."Campaign" ADD CONSTRAINT "FK_Campaign_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Campaign" ADD CONSTRAINT "FK_Campaign_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."Campaign" ADD CONSTRAINT "FK_Campaign_ResponsiblePerson_ID" FOREIGN KEY ("ResponsiblePerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."CampaignChannel" ADD CONSTRAINT "FK_CampaignChannel_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."CampaignChannel" ADD CONSTRAINT "FK_CampaignChannel_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."CampaignChannel" ADD CONSTRAINT "FK_CampaignChannel_Channel_ID" FOREIGN KEY ("OrgId", "Channel_ID") REFERENCES "dbo"."Channel" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."CampaignEquipment" ADD CONSTRAINT "FK_CampaignEquipment_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."CampaignEquipment" ADD CONSTRAINT "FK_CampaignEquipment_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."CampaignEquipment" ADD CONSTRAINT "FK_CampaignEquipment_Equipment_ID" FOREIGN KEY ("OrgId", "Equipment_ID") REFERENCES "dbo"."Equipment" ("OrgId", "Equipment_ID");
ALTER TABLE "dbo"."CampaignMembership" ADD CONSTRAINT "FK_CampaignMembership_UserAccount_ID" FOREIGN KEY ("UserAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."CampaignMembership" ADD CONSTRAINT "FK_CampaignMembership_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."CampaignMembership" ADD CONSTRAINT "FK_CampaignMembership_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."CampaignSamplingLocation" ADD CONSTRAINT "FK_CampaignSamplingLocation_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."CampaignSamplingLocation" ADD CONSTRAINT "FK_CampaignSamplingLocation_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."CampaignSamplingLocation" ADD CONSTRAINT "FK_CampaignSamplingLocation_SamplingPoint_ID" FOREIGN KEY ("OrgId", "SamplingPoint_ID") REFERENCES "dbo"."SamplingPoint" ("OrgId", "SamplingPoint_ID");
ALTER TABLE "dbo"."CampaignWorkbook" ADD CONSTRAINT "FK_CampaignWorkbook_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."CampaignWorkbook" ADD CONSTRAINT "FK_CampaignWorkbook_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."CampaignWorkbook" ADD CONSTRAINT "FK_CampaignWorkbook_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_ChannelKind_ID" FOREIGN KEY ("ChannelKind_ID") REFERENCES "dbo"."ChannelKind" ("ChannelKind_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_Parameter_ID" FOREIGN KEY ("Parameter_ID") REFERENCES "dbo"."Parameter" ("Parameter_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_DataProvenanceKind_ID" FOREIGN KEY ("DataProvenanceKind_ID") REFERENCES "dbo"."DataProvenanceKind" ("DataProvenanceKind_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_ValueKind_ID" FOREIGN KEY ("ValueKind_ID") REFERENCES "dbo"."ValueKind" ("ValueKind_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_Unit_ID" FOREIGN KEY ("Unit_ID") REFERENCES "dbo"."Unit" ("Unit_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_ParentChannel" FOREIGN KEY ("ParentChannel_ID", "SignalInterface_ID", "ParentChannelKind_ID") REFERENCES "dbo"."Channel" ("Stream_ID", "SignalInterface_ID", "ChannelKind_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_ParameterHasUnit" FOREIGN KEY ("UnitParameter_ID", "Unit_ID") REFERENCES "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_StreamKind" FOREIGN KEY ("Stream_ID", "StreamKind_ID") REFERENCES "dbo"."Stream" ("Stream_ID", "StreamKind_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_Stream_ID" FOREIGN KEY ("OrgId", "Stream_ID") REFERENCES "dbo"."Stream" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_SignalInterface_ID" FOREIGN KEY ("OrgId", "SignalInterface_ID") REFERENCES "dbo"."SignalInterface" ("OrgId", "SignalInterface_ID");
ALTER TABLE "dbo"."Channel" ADD CONSTRAINT "FK_Channel_ProducedByStep_ID" FOREIGN KEY ("OrgId", "ProducedByStep_ID") REFERENCES "dbo"."ProcessingStep" ("OrgId", "ProcessingStep_ID");
ALTER TABLE "dbo"."ChannelAxis" ADD CONSTRAINT "FK_ChannelAxis_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ChannelAxis" ADD CONSTRAINT "FK_ChannelAxis_Channel_ID" FOREIGN KEY ("OrgId", "Channel_ID") REFERENCES "dbo"."Channel" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."ChannelAxis" ADD CONSTRAINT "FK_ChannelAxis_ValueBinningAxis_ID" FOREIGN KEY ("OrgId", "ValueBinningAxis_ID") REFERENCES "dbo"."ValueBinningAxis" ("OrgId", "ValueBinningAxis_ID");
ALTER TABLE "dbo"."ChannelPortHistory" ADD CONSTRAINT "FK_ChannelPortHistory_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ChannelPortHistory" ADD CONSTRAINT "FK_ChannelPortHistory_Channel_ID" FOREIGN KEY ("OrgId", "Channel_ID") REFERENCES "dbo"."Channel" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."ChannelPortHistory" ADD CONSTRAINT "FK_ChannelPortHistory_SignalInterfacePort_ID" FOREIGN KEY ("OrgId", "SignalInterfacePort_ID") REFERENCES "dbo"."SignalInterfacePort" ("OrgId", "SignalInterfacePort_ID");
ALTER TABLE "dbo"."ChannelTrait" ADD CONSTRAINT "FK_ChannelTrait_OperationKind_ID" FOREIGN KEY ("OperationKind_ID") REFERENCES "dbo"."OperationKind" ("OperationKind_ID");
ALTER TABLE "dbo"."ChannelTrait" ADD CONSTRAINT "FK_ChannelTrait_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ChannelTrait" ADD CONSTRAINT "FK_ChannelTrait_Stream_ID" FOREIGN KEY ("OrgId", "Stream_ID") REFERENCES "dbo"."Stream" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."ControlLoop" ADD CONSTRAINT "FK_ControlLoop_ControllerKind_ID" FOREIGN KEY ("ControllerKind_ID") REFERENCES "dbo"."ControllerKind" ("ControllerKind_ID");
ALTER TABLE "dbo"."ControlLoop" ADD CONSTRAINT "FK_ControlLoop_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ControlLoop" ADD CONSTRAINT "FK_ControlLoop_FallbackControlLoop_ID" FOREIGN KEY ("OrgId", "FallbackControlLoop_ID") REFERENCES "dbo"."ControlLoop" ("OrgId", "ControlLoop_ID");
ALTER TABLE "dbo"."ControlLoopApplication" ADD CONSTRAINT "FK_ControlLoopApplication_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ControlLoopApplication" ADD CONSTRAINT "FK_ControlLoopApplication_ControlLoop_ID" FOREIGN KEY ("OrgId", "ControlLoop_ID") REFERENCES "dbo"."ControlLoop" ("OrgId", "ControlLoop_ID");
ALTER TABLE "dbo"."ControlLoopApplication" ADD CONSTRAINT "FK_ControlLoopApplication_AppliedByPerson_ID" FOREIGN KEY ("AppliedByPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."ControlLoopPort" ADD CONSTRAINT "FK_ControlLoopPort_ControlLoopPortKind_ID" FOREIGN KEY ("ControlLoopPortKind_ID") REFERENCES "dbo"."ControlLoopPortKind" ("ControlLoopPortKind_ID");
ALTER TABLE "dbo"."ControlLoopPort" ADD CONSTRAINT "FK_ControlLoopPort_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ControlLoopPort" ADD CONSTRAINT "FK_ControlLoopPort_ControlLoop_ID" FOREIGN KEY ("OrgId", "ControlLoop_ID") REFERENCES "dbo"."ControlLoop" ("OrgId", "ControlLoop_ID");
ALTER TABLE "dbo"."ControlLoopPort" ADD CONSTRAINT "FK_ControlLoopPort_Stream_ID" FOREIGN KEY ("OrgId", "Stream_ID") REFERENCES "dbo"."Stream" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."DASLocationHistory" ADD CONSTRAINT "FK_DASLocationHistory_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."DASLocationHistory" ADD CONSTRAINT "FK_DASLocationHistory_DataAcquisitionSystem_ID" FOREIGN KEY ("OrgId", "DataAcquisitionSystem_ID") REFERENCES "dbo"."DataAcquisitionSystem" ("OrgId", "DataAcquisitionSystem_ID");
ALTER TABLE "dbo"."DASLocationHistory" ADD CONSTRAINT "FK_DASLocationHistory_Site_ID" FOREIGN KEY ("OrgId", "Site_ID") REFERENCES "dbo"."Site" ("OrgId", "Site_ID");
ALTER TABLE "dbo"."DASLocationHistory" ADD CONSTRAINT "FK_DASLocationHistory_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."DataAcquisitionSystem" ADD CONSTRAINT "FK_DataAcquisitionSystem_DataAcquisitionSystemKind_ID" FOREIGN KEY ("DataAcquisitionSystemKind_ID") REFERENCES "dbo"."DataAcquisitionSystemKind" ("DataAcquisitionSystemKind_ID");
ALTER TABLE "dbo"."DataAcquisitionSystem" ADD CONSTRAINT "FK_DataAcquisitionSystem_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."DataAcquisitionSystem" ADD CONSTRAINT "FK_DataAcquisitionSystem_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."DataAcquisitionSystem" ADD CONSTRAINT "FK_DataAcquisitionSystem_ParentSystem_ID" FOREIGN KEY ("OrgId", "ParentSystem_ID") REFERENCES "dbo"."DataAcquisitionSystem" ("OrgId", "DataAcquisitionSystem_ID");
ALTER TABLE "dbo"."Dataset" ADD CONSTRAINT "FK_Dataset_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."Dataset" ADD CONSTRAINT "FK_Dataset_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Dataset" ADD CONSTRAINT "FK_Dataset_CreatedByPerson_ID" FOREIGN KEY ("CreatedByPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."DatasetChannel" ADD CONSTRAINT "FK_DatasetChannel_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."DatasetChannel" ADD CONSTRAINT "FK_DatasetChannel_Dataset_ID" FOREIGN KEY ("OrgId", "Dataset_ID") REFERENCES "dbo"."Dataset" ("OrgId", "Dataset_ID");
ALTER TABLE "dbo"."DatasetChannel" ADD CONSTRAINT "FK_DatasetChannel_Channel_ID" FOREIGN KEY ("OrgId", "Channel_ID") REFERENCES "dbo"."Channel" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."DatasetShare" ADD CONSTRAINT "FK_DatasetShare_Organization_ID" FOREIGN KEY ("Organization_ID") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."DatasetShare" ADD CONSTRAINT "FK_DatasetShare_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."DatasetShare" ADD CONSTRAINT "FK_DatasetShare_Dataset_ID" FOREIGN KEY ("OrgId", "Dataset_ID") REFERENCES "dbo"."Dataset" ("OrgId", "Dataset_ID");
ALTER TABLE "dbo"."Equipment" ADD CONSTRAINT "FK_Equipment_EquipmentModel_ID" FOREIGN KEY ("EquipmentModel_ID") REFERENCES "dbo"."EquipmentModel" ("EquipmentModel_ID");
ALTER TABLE "dbo"."Equipment" ADD CONSTRAINT "FK_Equipment_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Equipment" ADD CONSTRAINT "FK_Equipment_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."EquipmentLocationHistory" ADD CONSTRAINT "FK_EquipmentLocationHistory_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."EquipmentLocationHistory" ADD CONSTRAINT "FK_EquipmentLocationHistory_Equipment_ID" FOREIGN KEY ("OrgId", "Equipment_ID") REFERENCES "dbo"."Equipment" ("OrgId", "Equipment_ID");
ALTER TABLE "dbo"."EquipmentLocationHistory" ADD CONSTRAINT "FK_EquipmentLocationHistory_SamplingPoint_ID" FOREIGN KEY ("OrgId", "SamplingPoint_ID") REFERENCES "dbo"."SamplingPoint" ("OrgId", "SamplingPoint_ID");
ALTER TABLE "dbo"."EquipmentLocationHistory" ADD CONSTRAINT "FK_EquipmentLocationHistory_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."EquipmentModel" ADD CONSTRAINT "FK_EquipmentModel_EquipmentKind_ID" FOREIGN KEY ("EquipmentKind_ID") REFERENCES "dbo"."EquipmentKind" ("EquipmentKind_ID");
ALTER TABLE "dbo"."EquipmentModelHasParameter" ADD CONSTRAINT "FK_EquipmentModelHasParameter_EquipmentModel_ID" FOREIGN KEY ("EquipmentModel_ID") REFERENCES "dbo"."EquipmentModel" ("EquipmentModel_ID");
ALTER TABLE "dbo"."EquipmentModelHasParameter" ADD CONSTRAINT "FK_EquipmentModelHasParameter_Parameter_ID" FOREIGN KEY ("Parameter_ID") REFERENCES "dbo"."Parameter" ("Parameter_ID");
ALTER TABLE "dbo"."EquipmentModelHasProcedures" ADD CONSTRAINT "FK_EquipmentModelHasProcedures_EquipmentModel_ID" FOREIGN KEY ("EquipmentModel_ID") REFERENCES "dbo"."EquipmentModel" ("EquipmentModel_ID");
ALTER TABLE "dbo"."EquipmentModelHasProcedures" ADD CONSTRAINT "FK_EquipmentModelHasProcedures_Procedure_ID" FOREIGN KEY ("Procedure_ID") REFERENCES "dbo"."Procedures" ("Procedure_ID");
ALTER TABLE "dbo"."EquipmentModelHasProcedures" ADD CONSTRAINT "FK_EquipmentModelHasProcedures_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."EquipmentWiringHistory" ADD CONSTRAINT "FK_EquipmentWiringHistory_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."EquipmentWiringHistory" ADD CONSTRAINT "FK_EquipmentWiringHistory_Equipment_ID" FOREIGN KEY ("OrgId", "Equipment_ID") REFERENCES "dbo"."Equipment" ("OrgId", "Equipment_ID");
ALTER TABLE "dbo"."EquipmentWiringHistory" ADD CONSTRAINT "FK_EquipmentWiringHistory_SignalInterface_ID" FOREIGN KEY ("OrgId", "SignalInterface_ID") REFERENCES "dbo"."SignalInterface" ("OrgId", "SignalInterface_ID");
ALTER TABLE "dbo"."EquipmentWiringHistory" ADD CONSTRAINT "FK_EquipmentWiringHistory_SignalInterfacePort_ID" FOREIGN KEY ("OrgId", "SignalInterfacePort_ID") REFERENCES "dbo"."SignalInterfacePort" ("OrgId", "SignalInterfacePort_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_EventKind_ID" FOREIGN KEY ("EventKind_ID") REFERENCES "dbo"."EventKind" ("EventKind_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_Channel_ID" FOREIGN KEY ("OrgId", "Channel_ID") REFERENCES "dbo"."Channel" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_Equipment_ID" FOREIGN KEY ("OrgId", "Equipment_ID") REFERENCES "dbo"."Equipment" ("OrgId", "Equipment_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_SignalInterface_ID" FOREIGN KEY ("OrgId", "SignalInterface_ID") REFERENCES "dbo"."SignalInterface" ("OrgId", "SignalInterface_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_DataAcquisitionSystem_ID" FOREIGN KEY ("OrgId", "DataAcquisitionSystem_ID") REFERENCES "dbo"."DataAcquisitionSystem" ("OrgId", "DataAcquisitionSystem_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_SamplingPoint_ID" FOREIGN KEY ("OrgId", "SamplingPoint_ID") REFERENCES "dbo"."SamplingPoint" ("OrgId", "SamplingPoint_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_ProcessUnit_ID" FOREIGN KEY ("OrgId", "ProcessUnit_ID") REFERENCES "dbo"."ProcessUnit" ("OrgId", "ProcessUnit_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_Site_ID" FOREIGN KEY ("OrgId", "Site_ID") REFERENCES "dbo"."Site" ("OrgId", "Site_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_PerformedByPerson_ID" FOREIGN KEY ("PerformedByPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."Event" ADD CONSTRAINT "FK_Event_RecordedByPerson_ID" FOREIGN KEY ("RecordedByPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."HydrologicalCharacteristics" ADD CONSTRAINT "FK_HydrologicalCharacteristics_Watershed_ID" FOREIGN KEY ("Watershed_ID") REFERENCES "dbo"."Watershed" ("Watershed_ID");
ALTER TABLE "dbo"."ImportRecipe" ADD CONSTRAINT "FK_ImportRecipe_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."ImportRecipe" ADD CONSTRAINT "FK_ImportRecipe_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ImportRecipeShare" ADD CONSTRAINT "FK_ImportRecipeShare_Organization_ID" FOREIGN KEY ("Organization_ID") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ImportRecipeShare" ADD CONSTRAINT "FK_ImportRecipeShare_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ImportRecipeShare" ADD CONSTRAINT "FK_ImportRecipeShare_ImportRecipe_ID" FOREIGN KEY ("OrgId", "ImportRecipe_ID") REFERENCES "dbo"."ImportRecipe" ("OrgId", "ImportRecipe_ID");
ALTER TABLE "dbo"."Invite" ADD CONSTRAINT "FK_Invite_Organization_ID" FOREIGN KEY ("Organization_ID") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Invite" ADD CONSTRAINT "FK_Invite_Campaign_ID" FOREIGN KEY ("Campaign_ID") REFERENCES "dbo"."Campaign" ("Campaign_ID");
ALTER TABLE "dbo"."Invite" ADD CONSTRAINT "FK_Invite_CreatedByAccount_ID" FOREIGN KEY ("CreatedByAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."Invite" ADD CONSTRAINT "FK_Invite_AcceptedByAccount_ID" FOREIGN KEY ("AcceptedByAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_QualityCode_ID" FOREIGN KEY ("QualityCode_ID") REFERENCES "dbo"."QualityCode" ("QualityCode_ID");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_ReviewStatus_ID" FOREIGN KEY ("ReviewStatus_ID") REFERENCES "dbo"."ReviewStatus" ("ReviewStatus_ID");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_Procedure_ID" FOREIGN KEY ("Procedure_ID") REFERENCES "dbo"."Procedures" ("Procedure_ID");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_LabExperiment_ID" FOREIGN KEY ("OrgId", "LabExperiment_ID") REFERENCES "dbo"."LabExperiment" ("OrgId", "LabExperiment_ID");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_AnalysisSeries_ID" FOREIGN KEY ("OrgId", "AnalysisSeries_ID") REFERENCES "dbo"."AnalysisSeries" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_Sample_ID" FOREIGN KEY ("OrgId", "Sample_ID") REFERENCES "dbo"."Sample" ("OrgId", "Sample_ID");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_ReviewedByPerson_ID" FOREIGN KEY ("ReviewedByPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_Laboratory_ID" FOREIGN KEY ("OrgId", "Laboratory_ID") REFERENCES "dbo"."Laboratory" ("OrgId", "Laboratory_ID");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_Equipment_ID" FOREIGN KEY ("OrgId", "Equipment_ID") REFERENCES "dbo"."Equipment" ("OrgId", "Equipment_ID");
ALTER TABLE "dbo"."LabAnalysis" ADD CONSTRAINT "FK_LabAnalysis_AnalystPerson_ID" FOREIGN KEY ("AnalystPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."LabExperiment" ADD CONSTRAINT "FK_LabExperiment_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."LabExperiment" ADD CONSTRAINT "FK_LabExperiment_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."LabExperiment" ADD CONSTRAINT "FK_LabExperiment_CreatedByPerson_ID" FOREIGN KEY ("CreatedByPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."LabExperiment" ADD CONSTRAINT "FK_LabExperiment_LabPanel_ID" FOREIGN KEY ("OrgId", "LabPanel_ID") REFERENCES "dbo"."LabPanel" ("OrgId", "LabPanel_ID");
ALTER TABLE "dbo"."LabExperiment" ADD CONSTRAINT "FK_LabExperiment_Event_ID" FOREIGN KEY ("OrgId", "Event_ID") REFERENCES "dbo"."Event" ("OrgId", "Event_ID");
ALTER TABLE "dbo"."LabPanel" ADD CONSTRAINT "FK_LabPanel_DefaultSampleCollectionKind_ID" FOREIGN KEY ("DefaultSampleCollectionKind_ID") REFERENCES "dbo"."SampleCollectionKind" ("SampleCollectionKind_ID");
ALTER TABLE "dbo"."LabPanel" ADD CONSTRAINT "FK_LabPanel_DefaultSampleKind_ID" FOREIGN KEY ("DefaultSampleKind_ID") REFERENCES "dbo"."SampleKind" ("SampleKind_ID");
ALTER TABLE "dbo"."LabPanel" ADD CONSTRAINT "FK_LabPanel_DefaultSampleMaterialKind_ID" FOREIGN KEY ("DefaultSampleMaterialKind_ID") REFERENCES "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID");
ALTER TABLE "dbo"."LabPanel" ADD CONSTRAINT "FK_LabPanel_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."LabPanel" ADD CONSTRAINT "FK_LabPanel_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."LabPanel" ADD CONSTRAINT "FK_LabPanel_CreatedByPerson_ID" FOREIGN KEY ("CreatedByPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."LabPanel" ADD CONSTRAINT "FK_LabPanel_DefaultSampleEquipment_ID" FOREIGN KEY ("OrgId", "DefaultSampleEquipment_ID") REFERENCES "dbo"."Equipment" ("OrgId", "Equipment_ID");
ALTER TABLE "dbo"."LabPanelSeries" ADD CONSTRAINT "FK_LabPanelSeries_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."LabPanelSeries" ADD CONSTRAINT "FK_LabPanelSeries_LabPanel_ID" FOREIGN KEY ("OrgId", "LabPanel_ID") REFERENCES "dbo"."LabPanel" ("OrgId", "LabPanel_ID");
ALTER TABLE "dbo"."LabPanelSeries" ADD CONSTRAINT "FK_LabPanelSeries_AnalysisSeries_ID" FOREIGN KEY ("OrgId", "AnalysisSeries_ID") REFERENCES "dbo"."AnalysisSeries" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."Laboratory" ADD CONSTRAINT "FK_Laboratory_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Laboratory" ADD CONSTRAINT "FK_Laboratory_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."Laboratory" ADD CONSTRAINT "FK_Laboratory_Site_ID" FOREIGN KEY ("OrgId", "Site_ID") REFERENCES "dbo"."Site" ("OrgId", "Site_ID");
ALTER TABLE "dbo"."LandUse" ADD CONSTRAINT "FK_LandUse_Watershed_ID" FOREIGN KEY ("Watershed_ID") REFERENCES "dbo"."Watershed" ("Watershed_ID");
ALTER TABLE "dbo"."Membership" ADD CONSTRAINT "FK_Membership_UserAccount_ID" FOREIGN KEY ("UserAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."Membership" ADD CONSTRAINT "FK_Membership_Organization_ID" FOREIGN KEY ("Organization_ID") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Membership" ADD CONSTRAINT "FK_Membership_Person_Org" FOREIGN KEY ("Person_ID", "Organization_ID") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."Observation" ADD CONSTRAINT "FK_Observation_ValueKind_ID" FOREIGN KEY ("ValueKind_ID") REFERENCES "dbo"."ValueKind" ("ValueKind_ID");
ALTER TABLE "dbo"."Observation" ADD CONSTRAINT "FK_Observation_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Observation" ADD CONSTRAINT "FK_Observation_Channel_ID" FOREIGN KEY ("OrgId", "Channel_ID") REFERENCES "dbo"."Channel" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."Observation" ADD CONSTRAINT "FK_Observation_LabAnalysis_ID" FOREIGN KEY ("OrgId", "LabAnalysis_ID") REFERENCES "dbo"."LabAnalysis" ("OrgId", "LabAnalysis_ID");
ALTER TABLE "dbo"."Parameter" ADD CONSTRAINT "FK_Parameter_ValueKind_ID" FOREIGN KEY ("ValueKind_ID") REFERENCES "dbo"."ValueKind" ("ValueKind_ID");
ALTER TABLE "dbo"."ParameterHasUnit" ADD CONSTRAINT "FK_ParameterHasUnit_Parameter_ID" FOREIGN KEY ("Parameter_ID") REFERENCES "dbo"."Parameter" ("Parameter_ID");
ALTER TABLE "dbo"."ParameterHasUnit" ADD CONSTRAINT "FK_ParameterHasUnit_Unit_ID" FOREIGN KEY ("Unit_ID") REFERENCES "dbo"."Unit" ("Unit_ID");
ALTER TABLE "dbo"."Person" ADD CONSTRAINT "FK_Person_PersonRole_ID" FOREIGN KEY ("PersonRole_ID") REFERENCES "dbo"."PersonRole" ("PersonRole_ID");
ALTER TABLE "dbo"."Person" ADD CONSTRAINT "FK_Person_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Procedures" ADD CONSTRAINT "FK_Procedures_ProcedureKind_ID" FOREIGN KEY ("ProcedureKind_ID") REFERENCES "dbo"."ProcedureKind" ("ProcedureKind_ID");
ALTER TABLE "dbo"."Procedures" ADD CONSTRAINT "FK_Procedures_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Procedures" ADD CONSTRAINT "FK_Procedures_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."ProcessUnit" ADD CONSTRAINT "FK_ProcessUnit_ProcessUnitKind_ID" FOREIGN KEY ("ProcessUnitKind_ID") REFERENCES "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID");
ALTER TABLE "dbo"."ProcessUnit" ADD CONSTRAINT "FK_ProcessUnit_TreatmentStage_ID" FOREIGN KEY ("TreatmentStage_ID") REFERENCES "dbo"."TreatmentStage" ("TreatmentStage_ID");
ALTER TABLE "dbo"."ProcessUnit" ADD CONSTRAINT "FK_ProcessUnit_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ProcessUnit" ADD CONSTRAINT "FK_ProcessUnit_ParentSite" FOREIGN KEY ("Parent_ID", "Site_ID") REFERENCES "dbo"."ProcessUnit" ("ProcessUnit_ID", "Site_ID");
ALTER TABLE "dbo"."ProcessUnit" ADD CONSTRAINT "FK_ProcessUnit_Site_ID" FOREIGN KEY ("OrgId", "Site_ID") REFERENCES "dbo"."Site" ("OrgId", "Site_ID");
ALTER TABLE "dbo"."ProcessUnit" ADD CONSTRAINT "FK_ProcessUnit_Parent_ID" FOREIGN KEY ("OrgId", "Parent_ID") REFERENCES "dbo"."ProcessUnit" ("OrgId", "ProcessUnit_ID");
ALTER TABLE "dbo"."ProcessingLineage" ADD CONSTRAINT "FK_ProcessingLineage_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ProcessingLineage" ADD CONSTRAINT "FK_ProcessingLineage_ProcessingStep_ID" FOREIGN KEY ("OrgId", "ProcessingStep_ID") REFERENCES "dbo"."ProcessingStep" ("OrgId", "ProcessingStep_ID");
ALTER TABLE "dbo"."ProcessingLineage" ADD CONSTRAINT "FK_ProcessingLineage_Stream_ID" FOREIGN KEY ("OrgId", "Stream_ID") REFERENCES "dbo"."Stream" ("OrgId", "Stream_ID");
ALTER TABLE "dbo"."ProcessingStep" ADD CONSTRAINT "FK_ProcessingStep_OperationKind_ID" FOREIGN KEY ("OperationKind_ID") REFERENCES "dbo"."OperationKind" ("OperationKind_ID");
ALTER TABLE "dbo"."ProcessingStep" ADD CONSTRAINT "FK_ProcessingStep_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ProcessingStep" ADD CONSTRAINT "FK_ProcessingStep_ExecutedByPerson_ID" FOREIGN KEY ("ExecutedByPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."ProcessingStep" ADD CONSTRAINT "FK_ProcessingStep_Dataset_ID" FOREIGN KEY ("OrgId", "Dataset_ID") REFERENCES "dbo"."Dataset" ("OrgId", "Dataset_ID");
ALTER TABLE "dbo"."Sample" ADD CONSTRAINT "FK_Sample_SampleKind_ID" FOREIGN KEY ("SampleKind_ID") REFERENCES "dbo"."SampleKind" ("SampleKind_ID");
ALTER TABLE "dbo"."Sample" ADD CONSTRAINT "FK_Sample_SampleMaterialKind_ID" FOREIGN KEY ("SampleMaterialKind_ID") REFERENCES "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID");
ALTER TABLE "dbo"."Sample" ADD CONSTRAINT "FK_Sample_SampleCollectionKind_ID" FOREIGN KEY ("SampleCollectionKind_ID") REFERENCES "dbo"."SampleCollectionKind" ("SampleCollectionKind_ID");
ALTER TABLE "dbo"."Sample" ADD CONSTRAINT "FK_Sample_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Sample" ADD CONSTRAINT "FK_Sample_SampleKindSamplingPoint" FOREIGN KEY ("SampleKind_ID", "HasSamplingPoint") REFERENCES "dbo"."SampleKindSamplingPoint" ("SampleKind_ID", "HasSamplingPoint");
ALTER TABLE "dbo"."Sample" ADD CONSTRAINT "FK_Sample_ParentSample_ID" FOREIGN KEY ("OrgId", "ParentSample_ID") REFERENCES "dbo"."Sample" ("OrgId", "Sample_ID");
ALTER TABLE "dbo"."Sample" ADD CONSTRAINT "FK_Sample_SamplingPoint_ID" FOREIGN KEY ("OrgId", "SamplingPoint_ID") REFERENCES "dbo"."SamplingPoint" ("OrgId", "SamplingPoint_ID");
ALTER TABLE "dbo"."Sample" ADD CONSTRAINT "FK_Sample_SampledByPerson_ID" FOREIGN KEY ("SampledByPerson_ID", "OrgId") REFERENCES "dbo"."Person" ("Person_ID", "OrgId");
ALTER TABLE "dbo"."Sample" ADD CONSTRAINT "FK_Sample_Campaign_ID" FOREIGN KEY ("OrgId", "Campaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."Sample" ADD CONSTRAINT "FK_Sample_SampleEquipment_ID" FOREIGN KEY ("OrgId", "SampleEquipment_ID") REFERENCES "dbo"."Equipment" ("OrgId", "Equipment_ID");
ALTER TABLE "dbo"."SampleKindSamplingPoint" ADD CONSTRAINT "FK_SampleKindSamplingPoint_SampleKind_ID" FOREIGN KEY ("SampleKind_ID") REFERENCES "dbo"."SampleKind" ("SampleKind_ID");
ALTER TABLE "dbo"."SamplingPoint" ADD CONSTRAINT "FK_SamplingPoint_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."SamplingPoint" ADD CONSTRAINT "FK_SamplingPoint_ProcessUnitSite" FOREIGN KEY ("ProcessUnit_ID", "Site_ID") REFERENCES "dbo"."ProcessUnit" ("ProcessUnit_ID", "Site_ID");
ALTER TABLE "dbo"."SamplingPoint" ADD CONSTRAINT "FK_SamplingPoint_Site_ID" FOREIGN KEY ("OrgId", "Site_ID") REFERENCES "dbo"."Site" ("OrgId", "Site_ID");
ALTER TABLE "dbo"."SamplingPoint" ADD CONSTRAINT "FK_SamplingPoint_ProcessUnit_ID" FOREIGN KEY ("OrgId", "ProcessUnit_ID") REFERENCES "dbo"."ProcessUnit" ("OrgId", "ProcessUnit_ID");
ALTER TABLE "dbo"."SamplingPoint" ADD CONSTRAINT "FK_SamplingPoint_CreatedByCampaign_ID" FOREIGN KEY ("OrgId", "CreatedByCampaign_ID") REFERENCES "dbo"."Campaign" ("OrgId", "Campaign_ID");
ALTER TABLE "dbo"."ServiceToken" ADD CONSTRAINT "FK_ServiceToken_Organization_ID" FOREIGN KEY ("Organization_ID") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ServiceToken" ADD CONSTRAINT "FK_ServiceToken_CreatedByAccount_ID" FOREIGN KEY ("CreatedByAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."SignalInterface" ADD CONSTRAINT "FK_SignalInterface_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."SignalInterface" ADD CONSTRAINT "FK_SignalInterface_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."SignalInterface" ADD CONSTRAINT "FK_SignalInterface_DataAcquisitionSystem_ID" FOREIGN KEY ("OrgId", "DataAcquisitionSystem_ID") REFERENCES "dbo"."DataAcquisitionSystem" ("OrgId", "DataAcquisitionSystem_ID");
ALTER TABLE "dbo"."SignalInterfacePort" ADD CONSTRAINT "FK_SignalInterfacePort_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."SignalInterfacePort" ADD CONSTRAINT "FK_SignalInterfacePort_SignalInterface_ID" FOREIGN KEY ("OrgId", "SignalInterface_ID") REFERENCES "dbo"."SignalInterface" ("OrgId", "SignalInterface_ID");
ALTER TABLE "dbo"."Site" ADD CONSTRAINT "FK_Site_SiteKind_ID" FOREIGN KEY ("SiteKind_ID") REFERENCES "dbo"."SiteKind" ("SiteKind_ID");
ALTER TABLE "dbo"."Site" ADD CONSTRAINT "FK_Site_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Site" ADD CONSTRAINT "FK_Site_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."Site" ADD CONSTRAINT "FK_Site_Watershed_ID" FOREIGN KEY ("OrgId", "Watershed_ID") REFERENCES "dbo"."Watershed" ("OrgId", "Watershed_ID");
ALTER TABLE "dbo"."Stream" ADD CONSTRAINT "FK_Stream_StreamKind_ID" FOREIGN KEY ("StreamKind_ID") REFERENCES "dbo"."StreamKind" ("StreamKind_ID");
ALTER TABLE "dbo"."Stream" ADD CONSTRAINT "FK_Stream_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Value" ADD CONSTRAINT "FK_Value_Observation_ID" FOREIGN KEY ("Observation_ID") REFERENCES "dbo"."Observation" ("Observation_ID");
ALTER TABLE "dbo"."Value" ADD CONSTRAINT "FK_Value_QualityCode" FOREIGN KEY ("QualityCode") REFERENCES "dbo"."QualityCode" ("QualityCode_ID");
ALTER TABLE "dbo"."Value" ADD CONSTRAINT "FK_Value_ObservationKind" FOREIGN KEY ("Observation_ID", "ValueKind_ID") REFERENCES "dbo"."Observation" ("Observation_ID", "ValueKind_ID");
ALTER TABLE "dbo"."ValueBin" ADD CONSTRAINT "FK_ValueBin_ValueBinningAxis_ID" FOREIGN KEY ("ValueBinningAxis_ID") REFERENCES "dbo"."ValueBinningAxis" ("ValueBinningAxis_ID");
ALTER TABLE "dbo"."ValueBinningAxis" ADD CONSTRAINT "FK_ValueBinningAxis_Unit_ID" FOREIGN KEY ("Unit_ID") REFERENCES "dbo"."Unit" ("Unit_ID");
ALTER TABLE "dbo"."ValueBinningAxis" ADD CONSTRAINT "FK_ValueBinningAxis_BinKind_ID" FOREIGN KEY ("BinKind_ID") REFERENCES "dbo"."BinKind" ("BinKind_ID");
ALTER TABLE "dbo"."ValueBinningAxis" ADD CONSTRAINT "FK_ValueBinningAxis_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."ValueBinningAxis" ADD CONSTRAINT "FK_ValueBinningAxis_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."ValueImage" ADD CONSTRAINT "FK_ValueImage_Observation_ID" FOREIGN KEY ("Observation_ID") REFERENCES "dbo"."Observation" ("Observation_ID");
ALTER TABLE "dbo"."ValueImage" ADD CONSTRAINT "FK_ValueImage_QualityCode" FOREIGN KEY ("QualityCode") REFERENCES "dbo"."QualityCode" ("QualityCode_ID");
ALTER TABLE "dbo"."ValueImage" ADD CONSTRAINT "FK_ValueImage_ObservationKind" FOREIGN KEY ("Observation_ID", "ValueKind_ID") REFERENCES "dbo"."Observation" ("Observation_ID", "ValueKind_ID");
ALTER TABLE "dbo"."ValueImage" ADD CONSTRAINT "FK_ValueImage_ObservationSource" FOREIGN KEY ("Observation_ID", "LabAnalysisKey") REFERENCES "dbo"."Observation" ("Observation_ID", "LabAnalysisKey");
ALTER TABLE "dbo"."ValueImage" ADD CONSTRAINT "FK_ValueImage_LabAnalysis" FOREIGN KEY ("LabAnalysis_ID", "AnalysisSeries_ID", "Sample_ID") REFERENCES "dbo"."LabAnalysis" ("LabAnalysis_ID", "AnalysisSeries_ID", "Sample_ID");
ALTER TABLE "dbo"."ValueMatrix" ADD CONSTRAINT "FK_ValueMatrix_Observation_ID" FOREIGN KEY ("Observation_ID") REFERENCES "dbo"."Observation" ("Observation_ID");
ALTER TABLE "dbo"."ValueMatrix" ADD CONSTRAINT "FK_ValueMatrix_RowValueBin" FOREIGN KEY ("RowValueBin_ID") REFERENCES "dbo"."ValueBin" ("ValueBin_ID");
ALTER TABLE "dbo"."ValueMatrix" ADD CONSTRAINT "FK_ValueMatrix_ColValueBin" FOREIGN KEY ("ColValueBin_ID") REFERENCES "dbo"."ValueBin" ("ValueBin_ID");
ALTER TABLE "dbo"."ValueMatrix" ADD CONSTRAINT "FK_ValueMatrix_QualityCode" FOREIGN KEY ("QualityCode") REFERENCES "dbo"."QualityCode" ("QualityCode_ID");
ALTER TABLE "dbo"."ValueMatrix" ADD CONSTRAINT "FK_ValueMatrix_ObservationKind" FOREIGN KEY ("Observation_ID", "ValueKind_ID") REFERENCES "dbo"."Observation" ("Observation_ID", "ValueKind_ID");
ALTER TABLE "dbo"."ValueVector" ADD CONSTRAINT "FK_ValueVector_Observation_ID" FOREIGN KEY ("Observation_ID") REFERENCES "dbo"."Observation" ("Observation_ID");
ALTER TABLE "dbo"."ValueVector" ADD CONSTRAINT "FK_ValueVector_ValueBin_ID" FOREIGN KEY ("ValueBin_ID") REFERENCES "dbo"."ValueBin" ("ValueBin_ID");
ALTER TABLE "dbo"."ValueVector" ADD CONSTRAINT "FK_ValueVector_QualityCode" FOREIGN KEY ("QualityCode") REFERENCES "dbo"."QualityCode" ("QualityCode_ID");
ALTER TABLE "dbo"."ValueVector" ADD CONSTRAINT "FK_ValueVector_ObservationKind" FOREIGN KEY ("Observation_ID", "ValueKind_ID") REFERENCES "dbo"."Observation" ("Observation_ID", "ValueKind_ID");
ALTER TABLE "dbo"."Watershed" ADD CONSTRAINT "FK_Watershed_OrgId" FOREIGN KEY ("OrgId") REFERENCES "dbo"."Organization" ("Organization_ID");
ALTER TABLE "dbo"."Watershed" ADD CONSTRAINT "FK_Watershed_OwnerAccount_ID" FOREIGN KEY ("OwnerAccount_ID") REFERENCES "dbo"."UserAccount" ("UserAccount_ID");
ALTER TABLE "dbo"."Watershed" ADD CONSTRAINT "FK_Watershed_ParentWatershed_ID" FOREIGN KEY ("OrgId", "ParentWatershed_ID") REFERENCES "dbo"."Watershed" ("OrgId", "Watershed_ID");

-- Periods that must not overlap
ALTER TABLE "dbo"."ChannelPortHistory" ADD CONSTRAINT "EX_ChannelPortHistory_NoOverlap" EXCLUDE USING gist ("Channel_ID" WITH =, tsrange("ValidFrom", "ValidTo") WITH &&);
ALTER TABLE "dbo"."DASLocationHistory" ADD CONSTRAINT "EX_DASLocationHistory_NoOverlap" EXCLUDE USING gist ("DataAcquisitionSystem_ID" WITH =, tsrange("ValidFrom", "ValidTo") WITH &&);
ALTER TABLE "dbo"."EquipmentLocationHistory" ADD CONSTRAINT "EX_EquipmentLocationHistory_NoOverlap" EXCLUDE USING gist ("Equipment_ID" WITH =, tsrange("ValidFrom", "ValidTo") WITH &&);
ALTER TABLE "dbo"."EquipmentWiringHistory" ADD CONSTRAINT "EX_EquipmentWiringHistory_NoOverlap" EXCLUDE USING gist ("Equipment_ID" WITH =, tsrange("ValidFrom", "ValidTo") WITH &&);

-- Views
CREATE OR REPLACE VIEW "dbo"."vw_BinnedValuesOffAxis" AS
SELECT
    b."Observation_ID",
    b."AxisRole",
    b."ValueBin_ID",
    vb."ValueBinningAxis_ID" AS "BinAxis_ID",
    COALESCE(ca."ValueBinningAxis_ID", sa."ValueBinningAxis_ID") AS "DeclaredAxis_ID",
    o."Channel_ID",
    o."LabAnalysis_ID",
    la."AnalysisSeries_ID"
FROM (
    SELECT "Observation_ID", 0 AS "AxisRole", "ValueBin_ID" FROM "dbo"."ValueVector"
    UNION ALL
    SELECT "Observation_ID", 0, "RowValueBin_ID" FROM "dbo"."ValueMatrix"
    UNION ALL
    SELECT "Observation_ID", 1, "ColValueBin_ID" FROM "dbo"."ValueMatrix"
) AS b
JOIN "dbo"."Observation" o ON o."Observation_ID" = b."Observation_ID"
LEFT JOIN "dbo"."ValueBin" vb ON vb."ValueBin_ID" = b."ValueBin_ID"
LEFT JOIN "dbo"."ChannelAxis" ca ON ca."Channel_ID" = o."Channel_ID" AND ca."AxisRole" = b."AxisRole"
LEFT JOIN "dbo"."LabAnalysis" la ON la."LabAnalysis_ID" = o."LabAnalysis_ID"
LEFT JOIN "dbo"."AnalysisSeriesAxis" sa ON sa."AnalysisSeries_ID" = la."AnalysisSeries_ID" AND sa."AxisRole" = b."AxisRole"
WHERE vb."ValueBinningAxis_ID" IS NULL
   OR COALESCE(ca."ValueBinningAxis_ID", sa."ValueBinningAxis_ID") IS NULL
   OR vb."ValueBinningAxis_ID" <> COALESCE(ca."ValueBinningAxis_ID", sa."ValueBinningAxis_ID");

CREATE OR REPLACE VIEW "dbo"."vw_ChannelEquipmentAtTime" AS
WITH channel_wiring AS (
    SELECT
        o."Observation_ID" AS "ObservationID",
        c."Stream_ID"      AS "ChannelID",
        o."Timestamp"      AS "Timestamp",
        c."SignalInterface_ID",
        cph."SignalInterfacePort_ID",
        ewh."Equipment_ID" AS "EquipmentID",
        ROW_NUMBER() OVER (
            PARTITION BY o."Observation_ID"
            ORDER BY
                CASE WHEN ewh."SignalInterfacePort_ID" IS NOT NULL THEN 0 ELSE 1 END,
                ewh."ValidFrom" DESC
        ) AS rn,
        COUNT(ewh."EquipmentWiringHistory_ID") OVER (PARTITION BY o."Observation_ID") AS match_count
    FROM "dbo"."Observation" o
    JOIN "dbo"."Channel" c                      ON c."Stream_ID"             = o."Channel_ID"
    LEFT JOIN "dbo"."ChannelPortHistory" cph    ON cph."Channel_ID"          = c."Stream_ID"
                                                AND cph."ValidFrom"          <= o."Timestamp"
                                                AND (cph."ValidTo" IS NULL OR cph."ValidTo" > o."Timestamp")
    LEFT JOIN "dbo"."EquipmentWiringHistory" ewh ON ewh."SignalInterface_ID" = c."SignalInterface_ID"
                                                AND (
                                                     ewh."SignalInterfacePort_ID" = cph."SignalInterfacePort_ID"
                                                     OR (ewh."SignalInterfacePort_ID" IS NULL AND cph."SignalInterfacePort_ID" IS NULL)
                                                     OR cph."SignalInterfacePort_ID" IS NULL
                                                    )
                                                AND ewh."ValidFrom" <= o."Timestamp"
                                                AND (ewh."ValidTo" IS NULL OR ewh."ValidTo" > o."Timestamp")
)
SELECT
    cw."ObservationID",
    cw."ChannelID",
    cw."Timestamp",
    CASE WHEN cw.match_count > 1 AND cw."SignalInterfacePort_ID" IS NULL THEN NULL ELSE cw."EquipmentID" END AS "EquipmentID",
    CASE WHEN cw.match_count > 1 AND cw."SignalInterfacePort_ID" IS NULL THEN NULL ELSE e."Identifier" END AS "EquipmentName",
    CASE
        WHEN cw."EquipmentID" IS NULL AND cw.match_count = 0 THEN 'unlinked'
        WHEN cw.match_count > 1 AND cw."SignalInterfacePort_ID" IS NULL THEN 'ambiguous'
        ELSE 'resolved'
    END AS "Resolution"
FROM channel_wiring cw
LEFT JOIN "dbo"."Equipment" e ON e."Equipment_ID" = cw."EquipmentID"
WHERE cw.rn = 1;

CREATE OR REPLACE VIEW "dbo"."vw_ChannelResolved" AS
SELECT
    c."Stream_ID",
    c."SignalInterface_ID",
    c."TagName",
    cph."SignalInterfacePort_ID",
    c."ParentChannel_ID",
    c."ChannelKind_ID",
    c."Parameter_ID",
    c."DataProvenanceKind_ID",
    c."ProducedByStep_ID",
    c."ValueKind_ID",
    c."Unit_ID"
FROM "dbo"."Channel" c
LEFT JOIN "dbo"."ChannelPortHistory" cph
    ON cph."Channel_ID" = c."Stream_ID"
    AND cph."ValidTo" IS NULL;

CREATE OR REPLACE VIEW "dbo"."vw_ChannelStatus" AS
WITH status_wiring AS (
    SELECT
        statusC."Stream_ID"         AS "StatusChannelID",
        valueC."Stream_ID"          AS "MeasurementChannelID",
        p."Parameter"               AS "MeasurementParameter",
        o."Timestamp"               AS "Timestamp",
        CAST(v."Value" AS INTEGER)  AS "StatusCodeID",
        cph."SignalInterfacePort_ID",
        ewh."Equipment_ID"          AS "EquipmentID",
        ROW_NUMBER() OVER (
            PARTITION BY o."Observation_ID"
            ORDER BY
                CASE WHEN ewh."SignalInterfacePort_ID" IS NOT NULL THEN 0 ELSE 1 END,
                ewh."ValidFrom" DESC
        ) AS rn,
        COUNT(ewh."EquipmentWiringHistory_ID") OVER (PARTITION BY o."Observation_ID") AS match_count
    FROM "dbo"."Value" v
    JOIN "dbo"."Observation"   o       ON o."Observation_ID"   = v."Observation_ID"
    JOIN "dbo"."Channel"       statusC ON statusC."Stream_ID"  = o."Channel_ID"
    JOIN "dbo"."ChannelKind"   role    ON role."ChannelKind_ID" = statusC."ChannelKind_ID"
    JOIN "dbo"."Channel"       valueC  ON valueC."Stream_ID"   = statusC."ParentChannel_ID"
    JOIN "dbo"."Parameter"     p       ON p."Parameter_ID"     = valueC."Parameter_ID"
    LEFT JOIN "dbo"."ChannelPortHistory" cph
           ON cph."Channel_ID" = valueC."Stream_ID"
          AND cph."ValidFrom" <= o."Timestamp"
          AND (cph."ValidTo" IS NULL OR cph."ValidTo" > o."Timestamp")
    LEFT JOIN "dbo"."EquipmentWiringHistory" ewh
           ON ewh."SignalInterface_ID" = valueC."SignalInterface_ID"
          AND (
               ewh."SignalInterfacePort_ID" = cph."SignalInterfacePort_ID"
               OR (ewh."SignalInterfacePort_ID" IS NULL AND cph."SignalInterfacePort_ID" IS NULL)
               OR cph."SignalInterfacePort_ID" IS NULL
              )
          AND ewh."ValidFrom" <= o."Timestamp"
          AND (ewh."ValidTo" IS NULL OR ewh."ValidTo" > o."Timestamp")
    WHERE role."Name" = 'Status'
      AND statusC."ParentChannel_ID" IS NOT NULL
)
SELECT
    sw."StatusChannelID",
    sw."MeasurementChannelID",
    CASE WHEN sw.match_count > 1 AND sw."SignalInterfacePort_ID" IS NULL THEN NULL ELSE sw."EquipmentID" END AS "EquipmentID",
    CASE WHEN sw.match_count > 1 AND sw."SignalInterfacePort_ID" IS NULL THEN NULL ELSE e."Identifier" END AS "EquipmentName",
    sw."MeasurementParameter",
    sw."Timestamp",
    sw."StatusCodeID"
FROM status_wiring sw
LEFT JOIN "dbo"."Equipment" e ON e."Equipment_ID" = sw."EquipmentID"
WHERE sw.rn = 1;

CREATE OR REPLACE VIEW "dbo"."vw_DeploymentCoherence" AS
SELECT
    dlh."DataAcquisitionSystem_ID"      AS "DAS_ID",
    das."Name"                          AS "DASName",
    dlh."Site_ID"                       AS "DASSite_ID",
    dsite."Name"                        AS "DASSiteName",
    e."Equipment_ID"                    AS "Equipment_ID",
    e."Identifier"                      AS "EquipmentName",
    sp."Site_ID"                        AS "EquipmentSite_ID",
    esite."Name"                        AS "EquipmentSiteName",
    sp."SamplingPoint_ID"               AS "SamplingPoint_ID",
    sp."SamplingPoint"                  AS "SamplingPointName"
FROM "dbo"."DASLocationHistory" dlh
JOIN "dbo"."DataAcquisitionSystem" das ON das."DataAcquisitionSystem_ID" = dlh."DataAcquisitionSystem_ID"
JOIN "dbo"."SignalInterface" si        ON si."DataAcquisitionSystem_ID" = dlh."DataAcquisitionSystem_ID"
JOIN "dbo"."EquipmentWiringHistory" ewh ON ewh."SignalInterface_ID" = si."SignalInterface_ID"
                                       AND ewh."ValidTo" IS NULL
JOIN "dbo"."Equipment" e               ON e."Equipment_ID" = ewh."Equipment_ID"
JOIN "dbo"."EquipmentLocationHistory" elh ON elh."Equipment_ID" = e."Equipment_ID"
                                       AND elh."ValidTo" IS NULL
JOIN "dbo"."SamplingPoint" sp          ON sp."SamplingPoint_ID" = elh."SamplingPoint_ID"
LEFT JOIN "dbo"."Site" dsite           ON dsite."Site_ID" = dlh."Site_ID"
LEFT JOIN "dbo"."Site" esite           ON esite."Site_ID" = sp."Site_ID"
WHERE dlh."ValidTo" IS NULL
  AND sp."Site_ID" <> dlh."Site_ID";

CREATE OR REPLACE VIEW "dbo"."vw_DeviceStatus" AS
WITH device_wiring AS (
    SELECT
        statusC."Stream_ID"        AS "StatusChannelID",
        o."Timestamp"              AS "Timestamp",
        CAST(v."Value" AS INTEGER) AS "StatusCodeID",
        cph."SignalInterfacePort_ID",
        ewh."Equipment_ID"         AS "EquipmentID",
        ROW_NUMBER() OVER (
            PARTITION BY o."Observation_ID"
            ORDER BY
                CASE WHEN ewh."SignalInterfacePort_ID" IS NOT NULL THEN 0 ELSE 1 END,
                ewh."ValidFrom" DESC
        ) AS rn,
        COUNT(ewh."EquipmentWiringHistory_ID") OVER (PARTITION BY o."Observation_ID") AS match_count
    FROM "dbo"."Value" v
    JOIN "dbo"."Observation"  o       ON o."Observation_ID"   = v."Observation_ID"
    JOIN "dbo"."Channel"      statusC ON statusC."Stream_ID"  = o."Channel_ID"
    JOIN "dbo"."ChannelKind"  role    ON role."ChannelKind_ID" = statusC."ChannelKind_ID"
    JOIN "dbo"."Channel"      valueC  ON valueC."Stream_ID"   = statusC."ParentChannel_ID"
    LEFT JOIN "dbo"."ChannelPortHistory" cph
           ON cph."Channel_ID" = valueC."Stream_ID"
          AND cph."ValidFrom" <= o."Timestamp"
          AND (cph."ValidTo" IS NULL OR cph."ValidTo" > o."Timestamp")
    LEFT JOIN "dbo"."EquipmentWiringHistory" ewh
           ON ewh."SignalInterface_ID" = valueC."SignalInterface_ID"
          AND (
               ewh."SignalInterfacePort_ID" = cph."SignalInterfacePort_ID"
               OR (ewh."SignalInterfacePort_ID" IS NULL AND cph."SignalInterfacePort_ID" IS NULL)
               OR cph."SignalInterfacePort_ID" IS NULL
              )
          AND ewh."ValidFrom" <= o."Timestamp"
          AND (ewh."ValidTo" IS NULL OR ewh."ValidTo" > o."Timestamp")
    WHERE role."Name" = 'Status'
)
SELECT
    dw."StatusChannelID",
    e."Equipment_ID"           AS "EquipmentID",
    e."Identifier"             AS "EquipmentName",
    dw."Timestamp",
    dw."StatusCodeID"
FROM device_wiring dw
JOIN "dbo"."Equipment" e
  ON e."Equipment_ID" = CASE
         WHEN dw.match_count > 1 AND dw."SignalInterfacePort_ID" IS NULL THEN NULL
         ELSE dw."EquipmentID"
     END
WHERE dw.rn = 1;

CREATE OR REPLACE VIEW "dbo"."vw_InactiveParentReferences" AS
SELECT
    'active-wiring->interface'      AS "ReferenceType",
    ewh."EquipmentWiringHistory_ID" AS "WiringHistoryID",
    ewh."Equipment_ID"              AS "EquipmentID",
    si."SignalInterface_ID"         AS "ParentID",
    si."Name"                       AS "ParentLabel"
FROM "dbo"."EquipmentWiringHistory" ewh
JOIN "dbo"."SignalInterface" si ON si."SignalInterface_ID" = ewh."SignalInterface_ID"
WHERE ewh."ValidTo" IS NULL
  AND si."IsActive" = FALSE
UNION ALL
SELECT
    'active-wiring->port'           AS "ReferenceType",
    ewh."EquipmentWiringHistory_ID" AS "WiringHistoryID",
    ewh."Equipment_ID"              AS "EquipmentID",
    sip."SignalInterfacePort_ID"    AS "ParentID",
    sip."PortIdentifier"            AS "ParentLabel"
FROM "dbo"."EquipmentWiringHistory" ewh
JOIN "dbo"."SignalInterfacePort" sip ON sip."SignalInterfacePort_ID" = ewh."SignalInterfacePort_ID"
WHERE ewh."ValidTo" IS NULL
  AND sip."IsActive" = FALSE;

CREATE OR REPLACE VIEW "dbo"."vw_RedundantProcedureLinks" AS
SELECT
    l."EquipmentModelHasProcedures_ID",
    l."EquipmentModel_ID",
    l."Procedure_ID",
    l."OrgId"
FROM "dbo"."EquipmentModelHasProcedures" l
JOIN "dbo"."EquipmentModelHasProcedures" c
  ON c."EquipmentModel_ID" = l."EquipmentModel_ID"
 AND c."Procedure_ID" = l."Procedure_ID"
 AND c."OrgId" IS NULL
WHERE l."OrgId" IS NOT NULL;

CREATE OR REPLACE VIEW "dbo"."vw_UnclassifiedEquipment" AS
SELECT
    e."Equipment_ID"       AS "EquipmentID",
    e."Identifier"         AS "Identifier",
    e."IsActive"           AS "IsActive",
    e."EquipmentModel_ID"  AS "EquipmentModelID",
    m."EquipmentModel"     AS "EquipmentModelName",
    CASE WHEN e."EquipmentModel_ID" IS NULL
         THEN 'no model' ELSE 'model has no kind' END AS "Reason"
FROM "dbo"."Equipment" e
LEFT JOIN "dbo"."EquipmentModel" m ON m."EquipmentModel_ID" = e."EquipmentModel_ID"
WHERE e."EquipmentModel_ID" IS NULL OR m."EquipmentKind_ID" IS NULL;

CREATE OR REPLACE VIEW "dbo"."vw_UnlinkedChannels" AS
SELECT
    c."Stream_ID"          AS "ChannelID",
    c."TagName"            AS "TagName",
    c."SignalInterface_ID" AS "SignalInterfaceID",
    si."Name"              AS "SignalInterfaceName",
    COUNT(o."Observation_ID") AS "ObservationCount",
    MIN(o."Timestamp")     AS "FirstObservation",
    MAX(o."Timestamp")     AS "LastObservation"
FROM "dbo"."Channel" c
JOIN "dbo"."Observation" o ON o."Channel_ID" = c."Stream_ID"
LEFT JOIN "dbo"."SignalInterface" si ON si."SignalInterface_ID" = c."SignalInterface_ID"
WHERE c."SignalInterface_ID" IS NOT NULL
  AND NOT EXISTS (
      SELECT 1
      FROM "dbo"."EquipmentWiringHistory" ewh
      WHERE ewh."SignalInterface_ID" = c."SignalInterface_ID"
        AND ewh."ValidTo" IS NULL
  )
GROUP BY c."Stream_ID", c."TagName", c."SignalInterface_ID", si."Name";

CREATE OR REPLACE VIEW "dbo"."vw_ChannelLocationAtTime" AS
SELECT
    cea."ObservationID",
    cea."ChannelID",
    cea."Timestamp",
    cea."EquipmentID",
    cea."Resolution",
    elh."SamplingPoint_ID" AS "SamplingPointID",
    sp."SamplingPoint"     AS "SamplingPointName",
    CASE
        WHEN cea."EquipmentID" IS NULL              THEN 'no-equipment'
        WHEN elh."SamplingPoint_ID" IS NOT NULL   THEN 'resolved'
        ELSE 'no-location'
    END AS "LocationResolution"
FROM "dbo"."vw_ChannelEquipmentAtTime" cea
LEFT JOIN "dbo"."EquipmentLocationHistory" elh ON elh."Equipment_ID" = cea."EquipmentID"
                                              AND elh."ValidFrom"   <= cea."Timestamp"
                                              AND (elh."ValidTo" IS NULL OR elh."ValidTo" > cea."Timestamp")
LEFT JOIN "dbo"."SamplingPoint" sp ON sp."SamplingPoint_ID" = elh."SamplingPoint_ID";

-- Rules kept by must_stay_empty views
CREATE OR REPLACE FUNCTION "dbo"."fn_TR_ValueVector_BinnedValuesOffAxis"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'DELETE' THEN
        PERFORM 1 FROM "dbo"."ValueBin" WHERE "ValueBin_ID" IN (SELECT "ValueBin_ID" FROM inserted) FOR SHARE;
        PERFORM 1 FROM "dbo"."Observation" WHERE "Observation_ID" IN (SELECT "Observation_ID" FROM inserted) FOR SHARE;
        PERFORM 1 FROM "dbo"."ChannelAxis" WHERE "Channel_ID" IN (
            SELECT o."Channel_ID" FROM "dbo"."Observation" AS o JOIN inserted AS i ON i."Observation_ID" = o."Observation_ID"
        ) FOR SHARE;
        PERFORM 1 FROM "dbo"."LabAnalysis" WHERE "LabAnalysis_ID" IN (
            SELECT o."LabAnalysis_ID" FROM "dbo"."Observation" AS o JOIN inserted AS i ON i."Observation_ID" = o."Observation_ID"
        ) FOR SHARE;
        PERFORM 1 FROM "dbo"."AnalysisSeriesAxis" WHERE "AnalysisSeries_ID" IN (
            SELECT la."AnalysisSeries_ID" FROM "dbo"."LabAnalysis" AS la
            JOIN "dbo"."Observation" AS o ON o."LabAnalysis_ID" = la."LabAnalysis_ID"
            JOIN inserted AS i ON i."Observation_ID" = o."Observation_ID"
        ) FOR SHARE;
        IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."Observation_ID" = v."Observation_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        IF EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."Observation_ID" = v."Observation_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER "TR_ValueVector_BinnedValuesOffAxis_insert" AFTER INSERT ON "dbo"."ValueVector"
    REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_ValueVector_BinnedValuesOffAxis"();
CREATE TRIGGER "TR_ValueVector_BinnedValuesOffAxis_update" AFTER UPDATE ON "dbo"."ValueVector"
    REFERENCING OLD TABLE AS deleted NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_ValueVector_BinnedValuesOffAxis"();
CREATE OR REPLACE FUNCTION "dbo"."fn_TR_ValueMatrix_BinnedValuesOffAxis"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'DELETE' THEN
        PERFORM 1 FROM "dbo"."ValueBin" WHERE "ValueBin_ID" IN (SELECT "RowValueBin_ID" FROM inserted UNION SELECT "ColValueBin_ID" FROM inserted) FOR SHARE;
        PERFORM 1 FROM "dbo"."Observation" WHERE "Observation_ID" IN (SELECT "Observation_ID" FROM inserted) FOR SHARE;
        PERFORM 1 FROM "dbo"."ChannelAxis" WHERE "Channel_ID" IN (
            SELECT o."Channel_ID" FROM "dbo"."Observation" AS o JOIN inserted AS i ON i."Observation_ID" = o."Observation_ID"
        ) FOR SHARE;
        PERFORM 1 FROM "dbo"."LabAnalysis" WHERE "LabAnalysis_ID" IN (
            SELECT o."LabAnalysis_ID" FROM "dbo"."Observation" AS o JOIN inserted AS i ON i."Observation_ID" = o."Observation_ID"
        ) FOR SHARE;
        PERFORM 1 FROM "dbo"."AnalysisSeriesAxis" WHERE "AnalysisSeries_ID" IN (
            SELECT la."AnalysisSeries_ID" FROM "dbo"."LabAnalysis" AS la
            JOIN "dbo"."Observation" AS o ON o."LabAnalysis_ID" = la."LabAnalysis_ID"
            JOIN inserted AS i ON i."Observation_ID" = o."Observation_ID"
        ) FOR SHARE;
        IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."Observation_ID" = v."Observation_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        IF EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."Observation_ID" = v."Observation_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER "TR_ValueMatrix_BinnedValuesOffAxis_insert" AFTER INSERT ON "dbo"."ValueMatrix"
    REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_ValueMatrix_BinnedValuesOffAxis"();
CREATE TRIGGER "TR_ValueMatrix_BinnedValuesOffAxis_update" AFTER UPDATE ON "dbo"."ValueMatrix"
    REFERENCING OLD TABLE AS deleted NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_ValueMatrix_BinnedValuesOffAxis"();
CREATE OR REPLACE FUNCTION "dbo"."fn_TR_ValueBin_BinnedValuesOffAxis"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'DELETE' THEN
        IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."ValueBin_ID" = v."ValueBin_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        IF EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."ValueBin_ID" = v."ValueBin_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER "TR_ValueBin_BinnedValuesOffAxis_update" AFTER UPDATE ON "dbo"."ValueBin"
    REFERENCING OLD TABLE AS deleted NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_ValueBin_BinnedValuesOffAxis"();
CREATE OR REPLACE FUNCTION "dbo"."fn_TR_Observation_BinnedValuesOffAxis"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'DELETE' THEN
        IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."Observation_ID" = v."Observation_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        IF EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."Observation_ID" = v."Observation_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER "TR_Observation_BinnedValuesOffAxis_update" AFTER UPDATE ON "dbo"."Observation"
    REFERENCING OLD TABLE AS deleted NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_Observation_BinnedValuesOffAxis"();
CREATE OR REPLACE FUNCTION "dbo"."fn_TR_LabAnalysis_BinnedValuesOffAxis"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'DELETE' THEN
        IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."LabAnalysis_ID" = v."LabAnalysis_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        IF EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."LabAnalysis_ID" = v."LabAnalysis_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER "TR_LabAnalysis_BinnedValuesOffAxis_update" AFTER UPDATE ON "dbo"."LabAnalysis"
    REFERENCING OLD TABLE AS deleted NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_LabAnalysis_BinnedValuesOffAxis"();
CREATE OR REPLACE FUNCTION "dbo"."fn_TR_ChannelAxis_BinnedValuesOffAxis"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'DELETE' THEN
        IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."Channel_ID" = v."Channel_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        IF EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."Channel_ID" = v."Channel_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER "TR_ChannelAxis_BinnedValuesOffAxis_update" AFTER UPDATE ON "dbo"."ChannelAxis"
    REFERENCING OLD TABLE AS deleted NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_ChannelAxis_BinnedValuesOffAxis"();
CREATE TRIGGER "TR_ChannelAxis_BinnedValuesOffAxis_delete" AFTER DELETE ON "dbo"."ChannelAxis"
    REFERENCING OLD TABLE AS deleted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_ChannelAxis_BinnedValuesOffAxis"();
CREATE OR REPLACE FUNCTION "dbo"."fn_TR_AnalysisSeriesAxis_BinnedValuesOffAxis"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'DELETE' THEN
        IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."AnalysisSeries_ID" = v."AnalysisSeries_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        IF EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_BinnedValuesOffAxis" AS v WHERE c."AnalysisSeries_ID" = v."AnalysisSeries_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_BinnedValuesOffAxis', MESSAGE = 'The rule "vw_BinnedValuesOffAxis" was broken: A binned value''s bin must lie on the axis its stream declares for that role (role 0 for a vector or a matrix row, role 1 for a matrix column).';
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER "TR_AnalysisSeriesAxis_BinnedValuesOffAxis_update" AFTER UPDATE ON "dbo"."AnalysisSeriesAxis"
    REFERENCING OLD TABLE AS deleted NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_AnalysisSeriesAxis_BinnedValuesOffAxis"();
CREATE TRIGGER "TR_AnalysisSeriesAxis_BinnedValuesOffAxis_delete" AFTER DELETE ON "dbo"."AnalysisSeriesAxis"
    REFERENCING OLD TABLE AS deleted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_AnalysisSeriesAxis_BinnedValuesOffAxis"();
CREATE OR REPLACE FUNCTION "dbo"."fn_TR_EquipmentModelHasProcedures_RedundantProcedureLinks"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'DELETE' THEN
        PERFORM pg_advisory_xact_lock(k) FROM (
            SELECT DISTINCT hashtextextended('vw_RedundantProcedureLinks:' || "EquipmentModel_ID" || ':' || "Procedure_ID", 0) AS k
            FROM inserted ORDER BY k
        ) AS keys;
        IF EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_RedundantProcedureLinks" AS v WHERE c."EquipmentModel_ID" = v."EquipmentModel_ID" AND c."Procedure_ID" = v."Procedure_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_RedundantProcedureLinks', MESSAGE = 'The rule "vw_RedundantProcedureLinks" was broken: This procedure is already linked to this equipment model for every organization.';
        END IF;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        IF EXISTS (SELECT 1 FROM deleted AS c WHERE EXISTS (SELECT 1 FROM "dbo"."vw_RedundantProcedureLinks" AS v WHERE c."EquipmentModel_ID" = v."EquipmentModel_ID" AND c."Procedure_ID" = v."Procedure_ID")) THEN
            RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = 'vw_RedundantProcedureLinks', MESSAGE = 'The rule "vw_RedundantProcedureLinks" was broken: This procedure is already linked to this equipment model for every organization.';
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER "TR_EquipmentModelHasProcedures_RedundantProcedureLinks_insert" AFTER INSERT ON "dbo"."EquipmentModelHasProcedures"
    REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_EquipmentModelHasProcedures_RedundantProcedureLinks"();
CREATE TRIGGER "TR_EquipmentModelHasProcedures_RedundantProcedureLinks_update" AFTER UPDATE ON "dbo"."EquipmentModelHasProcedures"
    REFERENCING OLD TABLE AS deleted NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_EquipmentModelHasProcedures_RedundantProcedureLinks"();


-- Schema version stamp (from schema_dictionary/version.yaml)
INSERT INTO "dbo"."SchemaVersion" ("Version", "Description")
VALUES ('2.13.0', 'Add CampaignWorkbook, ImportRecipe, and ImportRecipeShare tables with row-level security for campaign workbooks and portable cross-org import recipes.');
