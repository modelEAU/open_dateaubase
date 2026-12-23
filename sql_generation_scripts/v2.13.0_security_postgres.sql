-- Row-level security: generated from schema_dictionary/tables/*.yaml

ALTER TABLE "dbo"."AnalysisSeries" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."AnalysisSeries" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."AnalysisSeries" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."AnalysisSeriesAxis" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."AnalysisSeriesAxis" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."AnalysisSeriesAxis" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Annotation" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Annotation" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."Annotation" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."AuditLog" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."AuditLog" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."AuditLog" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."CalibrationCurve" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."CalibrationCurve" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."CalibrationCurve" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."CalibrationCurveCoefficient" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."CalibrationCurveCoefficient" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."CalibrationCurveCoefficient" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."CalibrationReading" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."CalibrationReading" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."CalibrationReading" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Campaign" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Campaign" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."Campaign" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."CampaignChannel" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."CampaignChannel" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."CampaignChannel" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."CampaignEquipment" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."CampaignEquipment" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."CampaignEquipment" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."CampaignMembership" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."CampaignMembership" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."CampaignMembership" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."CampaignSamplingLocation" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."CampaignSamplingLocation" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."CampaignSamplingLocation" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."CampaignWorkbook" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."CampaignWorkbook" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."CampaignWorkbook" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Channel" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Channel" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."Channel" FOR SELECT USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer OR EXISTS (SELECT 1 FROM "dbo"."DatasetChannel" AS dc JOIN "dbo"."DatasetShare" AS s ON s."Dataset_ID" = dc."Dataset_ID" WHERE dc."Channel_ID" = "Channel"."Stream_ID" AND dc."OrgId" = "Channel"."OrgId" AND s."OrgId" = "Channel"."OrgId" AND s."Organization_ID" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_insert ON "dbo"."Channel" FOR INSERT WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_update ON "dbo"."Channel" FOR UPDATE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_delete ON "dbo"."Channel" FOR DELETE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ChannelAxis" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ChannelAxis" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ChannelAxis" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ChannelPortHistory" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ChannelPortHistory" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ChannelPortHistory" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ChannelTrait" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ChannelTrait" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ChannelTrait" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ControlLoop" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ControlLoop" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ControlLoop" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ControlLoopApplication" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ControlLoopApplication" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ControlLoopApplication" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ControlLoopPort" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ControlLoopPort" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ControlLoopPort" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."DASLocationHistory" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."DASLocationHistory" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."DASLocationHistory" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."DataAcquisitionSystem" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."DataAcquisitionSystem" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."DataAcquisitionSystem" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Dataset" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Dataset" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."Dataset" FOR SELECT USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer OR EXISTS (SELECT 1 FROM "dbo"."DatasetShare" AS s WHERE s."Dataset_ID" = "Dataset"."Dataset_ID" AND s."OrgId" = "Dataset"."OrgId" AND s."Organization_ID" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_insert ON "dbo"."Dataset" FOR INSERT WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_update ON "dbo"."Dataset" FOR UPDATE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_delete ON "dbo"."Dataset" FOR DELETE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."DatasetChannel" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."DatasetChannel" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."DatasetChannel" FOR SELECT USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer OR EXISTS (SELECT 1 FROM "dbo"."DatasetShare" AS s WHERE s."Dataset_ID" = "DatasetChannel"."Dataset_ID" AND s."OrgId" = "DatasetChannel"."OrgId" AND s."Organization_ID" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_insert ON "dbo"."DatasetChannel" FOR INSERT WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_update ON "dbo"."DatasetChannel" FOR UPDATE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_delete ON "dbo"."DatasetChannel" FOR DELETE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."DatasetShare" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."DatasetShare" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."DatasetShare" FOR SELECT USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer OR EXISTS (SELECT 1 WHERE "DatasetShare"."Organization_ID" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_insert ON "dbo"."DatasetShare" FOR INSERT WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_update ON "dbo"."DatasetShare" FOR UPDATE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_delete ON "dbo"."DatasetShare" FOR DELETE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Equipment" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Equipment" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."Equipment" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."EquipmentLocationHistory" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."EquipmentLocationHistory" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."EquipmentLocationHistory" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."EquipmentModelHasProcedures" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."EquipmentModelHasProcedures" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."EquipmentModelHasProcedures" FOR SELECT USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer OR "OrgId" IS NULL);
CREATE POLICY org_insert ON "dbo"."EquipmentModelHasProcedures" FOR INSERT WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer AND ("Procedure_ID" IS NULL OR EXISTS (SELECT 1 FROM "dbo"."Procedures" AS r WHERE r."Procedure_ID" = "EquipmentModelHasProcedures"."Procedure_ID" AND (r."OrgId" IS NULL OR r."OrgId" = "EquipmentModelHasProcedures"."OrgId"))));
CREATE POLICY org_update ON "dbo"."EquipmentModelHasProcedures" FOR UPDATE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer AND ("Procedure_ID" IS NULL OR EXISTS (SELECT 1 FROM "dbo"."Procedures" AS r WHERE r."Procedure_ID" = "EquipmentModelHasProcedures"."Procedure_ID" AND (r."OrgId" IS NULL OR r."OrgId" = "EquipmentModelHasProcedures"."OrgId"))));
CREATE POLICY org_delete ON "dbo"."EquipmentModelHasProcedures" FOR DELETE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."EquipmentWiringHistory" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."EquipmentWiringHistory" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."EquipmentWiringHistory" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Event" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Event" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."Event" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ImportRecipe" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ImportRecipe" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."ImportRecipe" FOR SELECT USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer OR EXISTS (SELECT 1 WHERE "ImportRecipe"."Visibility" = 'public_template' AND NULLIF(current_setting('app.org_id', true), '')::integer IS NOT NULL UNION ALL SELECT 1 FROM "dbo"."ImportRecipeShare" AS s WHERE "ImportRecipe"."Visibility" = 'shared_orgs' AND s."ImportRecipe_ID" = "ImportRecipe"."ImportRecipe_ID" AND s."OrgId" = "ImportRecipe"."OrgId" AND s."Organization_ID" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_insert ON "dbo"."ImportRecipe" FOR INSERT WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_update ON "dbo"."ImportRecipe" FOR UPDATE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_delete ON "dbo"."ImportRecipe" FOR DELETE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ImportRecipeShare" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ImportRecipeShare" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."ImportRecipeShare" FOR SELECT USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer OR EXISTS (SELECT 1 WHERE "ImportRecipeShare"."Organization_ID" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_insert ON "dbo"."ImportRecipeShare" FOR INSERT WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_update ON "dbo"."ImportRecipeShare" FOR UPDATE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_delete ON "dbo"."ImportRecipeShare" FOR DELETE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."LabAnalysis" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."LabAnalysis" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."LabAnalysis" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer AND ("Procedure_ID" IS NULL OR EXISTS (SELECT 1 FROM "dbo"."Procedures" AS r WHERE r."Procedure_ID" = "LabAnalysis"."Procedure_ID" AND (r."OrgId" IS NULL OR r."OrgId" = "LabAnalysis"."OrgId"))));

ALTER TABLE "dbo"."LabExperiment" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."LabExperiment" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."LabExperiment" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."LabPanel" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."LabPanel" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."LabPanel" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."LabPanelSeries" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."LabPanelSeries" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."LabPanelSeries" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Laboratory" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Laboratory" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."Laboratory" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Observation" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Observation" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."Observation" FOR SELECT USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer OR EXISTS (SELECT 1 FROM "dbo"."DatasetChannel" AS dc JOIN "dbo"."DatasetShare" AS s ON s."Dataset_ID" = dc."Dataset_ID" JOIN "dbo"."Dataset" AS d ON d."Dataset_ID" = dc."Dataset_ID" WHERE dc."Channel_ID" = "Observation"."Channel_ID" AND dc."OrgId" = "Observation"."OrgId" AND s."OrgId" = "Observation"."OrgId" AND d."OrgId" = "Observation"."OrgId" AND s."Organization_ID" = NULLIF(current_setting('app.org_id', true), '')::integer AND "Observation"."Timestamp" >= d."StartDateTime" AND "Observation"."Timestamp" <= d."EndDateTime"));
CREATE POLICY org_insert ON "dbo"."Observation" FOR INSERT WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_update ON "dbo"."Observation" FOR UPDATE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_delete ON "dbo"."Observation" FOR DELETE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Person" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Person" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."Person" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Procedures" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Procedures" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."Procedures" FOR SELECT USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer OR "OrgId" IS NULL);
CREATE POLICY org_insert ON "dbo"."Procedures" FOR INSERT WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_update ON "dbo"."Procedures" FOR UPDATE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_delete ON "dbo"."Procedures" FOR DELETE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ProcessUnit" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ProcessUnit" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ProcessUnit" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ProcessingLineage" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ProcessingLineage" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ProcessingLineage" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ProcessingStep" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ProcessingStep" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ProcessingStep" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Sample" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Sample" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."Sample" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."SamplingPoint" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."SamplingPoint" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."SamplingPoint" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."SignalInterface" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."SignalInterface" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."SignalInterface" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."SignalInterfacePort" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."SignalInterfacePort" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."SignalInterfacePort" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Site" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Site" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."Site" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Stream" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Stream" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."Stream" FOR SELECT USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer OR EXISTS (SELECT 1 FROM "dbo"."DatasetChannel" AS dc JOIN "dbo"."DatasetShare" AS s ON s."Dataset_ID" = dc."Dataset_ID" WHERE dc."Channel_ID" = "Stream"."Stream_ID" AND dc."OrgId" = "Stream"."OrgId" AND s."OrgId" = "Stream"."OrgId" AND s."Organization_ID" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_insert ON "dbo"."Stream" FOR INSERT WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_update ON "dbo"."Stream" FOR UPDATE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);
CREATE POLICY org_delete ON "dbo"."Stream" FOR DELETE USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."ValueBinningAxis" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ValueBinningAxis" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ValueBinningAxis" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."Watershed" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Watershed" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."Watershed" FOR ALL USING ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer) WITH CHECK ("OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer);

ALTER TABLE "dbo"."HydrologicalCharacteristics" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."HydrologicalCharacteristics" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."HydrologicalCharacteristics" FOR ALL USING (EXISTS (SELECT 1 FROM "dbo"."Watershed" AS p WHERE p."Watershed_ID" = "HydrologicalCharacteristics"."Watershed_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer)) WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Watershed" AS p WHERE p."Watershed_ID" = "HydrologicalCharacteristics"."Watershed_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));

ALTER TABLE "dbo"."LandUse" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."LandUse" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."LandUse" FOR ALL USING (EXISTS (SELECT 1 FROM "dbo"."Watershed" AS p WHERE p."Watershed_ID" = "LandUse"."Watershed_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer)) WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Watershed" AS p WHERE p."Watershed_ID" = "LandUse"."Watershed_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));

ALTER TABLE "dbo"."Value" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."Value" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."Value" FOR SELECT USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "Value"."Observation_ID"));
CREATE POLICY org_insert ON "dbo"."Value" FOR INSERT WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "Value"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_update ON "dbo"."Value" FOR UPDATE USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "Value"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer)) WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "Value"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_delete ON "dbo"."Value" FOR DELETE USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "Value"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));

ALTER TABLE "dbo"."ValueBin" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ValueBin" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON "dbo"."ValueBin" FOR ALL USING (EXISTS (SELECT 1 FROM "dbo"."ValueBinningAxis" AS p WHERE p."ValueBinningAxis_ID" = "ValueBin"."ValueBinningAxis_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer)) WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."ValueBinningAxis" AS p WHERE p."ValueBinningAxis_ID" = "ValueBin"."ValueBinningAxis_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));

ALTER TABLE "dbo"."ValueImage" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ValueImage" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."ValueImage" FOR SELECT USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueImage"."Observation_ID"));
CREATE POLICY org_insert ON "dbo"."ValueImage" FOR INSERT WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueImage"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_update ON "dbo"."ValueImage" FOR UPDATE USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueImage"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer)) WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueImage"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_delete ON "dbo"."ValueImage" FOR DELETE USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueImage"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));

ALTER TABLE "dbo"."ValueMatrix" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ValueMatrix" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."ValueMatrix" FOR SELECT USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueMatrix"."Observation_ID"));
CREATE POLICY org_insert ON "dbo"."ValueMatrix" FOR INSERT WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueMatrix"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_update ON "dbo"."ValueMatrix" FOR UPDATE USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueMatrix"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer)) WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueMatrix"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_delete ON "dbo"."ValueMatrix" FOR DELETE USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueMatrix"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));

ALTER TABLE "dbo"."ValueVector" ENABLE ROW LEVEL SECURITY;
ALTER TABLE "dbo"."ValueVector" FORCE ROW LEVEL SECURITY;
CREATE POLICY org_read ON "dbo"."ValueVector" FOR SELECT USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueVector"."Observation_ID"));
CREATE POLICY org_insert ON "dbo"."ValueVector" FOR INSERT WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueVector"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_update ON "dbo"."ValueVector" FOR UPDATE USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueVector"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer)) WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueVector"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));
CREATE POLICY org_delete ON "dbo"."ValueVector" FOR DELETE USING (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "ValueVector"."Observation_ID" AND p."OrgId" = NULLIF(current_setting('app.org_id', true), '')::integer));

-- The application connects as a login granted this role. The role neither
-- owns the tables nor bypasses row-level security.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dateaubase_app') THEN
        CREATE ROLE dateaubase_app NOLOGIN NOSUPERUSER NOBYPASSRLS;
    END IF;
END
$$;
GRANT USAGE ON SCHEMA "dbo" TO dateaubase_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "dbo" TO dateaubase_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA "dbo" TO dateaubase_app;
