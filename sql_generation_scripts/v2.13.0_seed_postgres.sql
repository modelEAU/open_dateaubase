-- Seed data for schema v2.13.0
-- Platform: postgres
-- Generated: 2026-12-23 21:02:49 UTC
-- AnnotationKind
INSERT INTO "dbo"."AnnotationKind" ("AnnotationKind_ID", "Name", "Description", "Color") VALUES (4, 'Anomaly', 'Unexplained behaviour — something happened here that no known event accounts for', '#FF69B4');
INSERT INTO "dbo"."AnnotationKind" ("AnnotationKind_ID", "Name", "Description", "Color") VALUES (7, 'Data Quality', 'Suspect data quality (drift, fouling); cite the Event that caused it if known', '#AA44FF');
INSERT INTO "dbo"."AnnotationKind" ("AnnotationKind_ID", "Name", "Description", "Color") VALUES (8, 'Note', 'General commentary', '#888888');
INSERT INTO "dbo"."AnnotationKind" ("AnnotationKind_ID", "Name", "Description", "Color") VALUES (9, 'Exclusion', 'Data should be excluded from analysis', '#CC0000');
INSERT INTO "dbo"."AnnotationKind" ("AnnotationKind_ID", "Name", "Description", "Color") VALUES (10, 'Confirmed', 'Data has been reviewed and accepted as valid', '#00AA00');
-- BinKind
INSERT INTO "dbo"."BinKind" ("BinKind_ID", "Name", "Description") VALUES (1, 'interval', 'Bins defined by lower and upper bounds only');
INSERT INTO "dbo"."BinKind" ("BinKind_ID", "Name", "Description") VALUES (2, 'interval_with_nominal', 'Bins defined by bounds plus a nominal center value (e.g., comes from a table with columns showing the mean settling velocity, but the bin in fact collects data between a min and max value (not a point value)).');
INSERT INTO "dbo"."BinKind" ("BinKind_ID", "Name", "Description") VALUES (3, 'nominal', 'Bins defined by a single nominal (exact) value only (e.g., absorbance at exactly 200 nm).');
-- CampaignKind
INSERT INTO "dbo"."CampaignKind" ("CampaignKind_ID", "Name", "Description") VALUES (1, 'Experiment', 'Planned scientific investigation under controlled or semi-controlled conditions');
INSERT INTO "dbo"."CampaignKind" ("CampaignKind_ID", "Name", "Description") VALUES (2, 'Regular operation', 'Routine monitoring or operational run of the monitored process');
INSERT INTO "dbo"."CampaignKind" ("CampaignKind_ID", "Name", "Description") VALUES (3, 'Commissioning', 'Initial setup, calibration, and qualification of equipment or a process');
SELECT setval(pg_get_serial_sequence('"dbo"."CampaignKind"', 'CampaignKind_ID'), COALESCE((SELECT MAX("CampaignKind_ID") FROM "dbo"."CampaignKind"), 1));
-- ChannelKind
INSERT INTO "dbo"."ChannelKind" ("ChannelKind_ID", "Name", "Description") VALUES (1, 'Value', 'Primary measurement or output value');
INSERT INTO "dbo"."ChannelKind" ("ChannelKind_ID", "Name", "Description") VALUES (2, 'Status', 'Device or measurement status flag');
INSERT INTO "dbo"."ChannelKind" ("ChannelKind_ID", "Name", "Description") VALUES (3, 'Alarm', 'Alarm or alert indicator');
INSERT INTO "dbo"."ChannelKind" ("ChannelKind_ID", "Name", "Description") VALUES (4, 'Uncertainty', 'Measurement uncertainty estimate');
-- ControlLoopPortKind
INSERT INTO "dbo"."ControlLoopPortKind" ("ControlLoopPortKind_ID", "Name", "Description") VALUES (1, 'MeasuredVariable', 'The controlled or observed process variable');
INSERT INTO "dbo"."ControlLoopPortKind" ("ControlLoopPortKind_ID", "Name", "Description") VALUES (2, 'ManipulatedVariable', 'The actuator or output adjusted by the controller');
INSERT INTO "dbo"."ControlLoopPortKind" ("ControlLoopPortKind_ID", "Name", "Description") VALUES (3, 'SetPoint', 'Target value supplied to the controller');
INSERT INTO "dbo"."ControlLoopPortKind" ("ControlLoopPortKind_ID", "Name", "Description") VALUES (4, 'Disturbance', 'Measured input that affects the process; not manipulated');
INSERT INTO "dbo"."ControlLoopPortKind" ("ControlLoopPortKind_ID", "Name", "Description") VALUES (5, 'PredictedOutput', 'Model-predicted value of the controlled variable');
INSERT INTO "dbo"."ControlLoopPortKind" ("ControlLoopPortKind_ID", "Name", "Description") VALUES (6, 'Other', 'Escape hatch for novel kinds; describe in ControlLoop.Description');
-- ControllerKind
INSERT INTO "dbo"."ControllerKind" ("ControllerKind_ID", "Name", "Description") VALUES (1, 'PID', 'Proportional-Integral-Derivative controller');
INSERT INTO "dbo"."ControllerKind" ("ControllerKind_ID", "Name", "Description") VALUES (2, 'Feedforward', 'Open-loop controller that acts on predicted disturbances');
INSERT INTO "dbo"."ControllerKind" ("ControllerKind_ID", "Name", "Description") VALUES (3, 'MPC', 'Model Predictive Controller using an internal process model');
INSERT INTO "dbo"."ControllerKind" ("ControllerKind_ID", "Name", "Description") VALUES (4, 'On-Off', 'Bang-bang (on/off) controller with fixed setpoint');
INSERT INTO "dbo"."ControllerKind" ("ControllerKind_ID", "Name", "Description") VALUES (5, 'Manual', 'Operator-driven manual control with no automated loop');
INSERT INTO "dbo"."ControllerKind" ("ControllerKind_ID", "Name", "Description") VALUES (6, 'Other', 'Controller type not covered by the other categories');
SELECT setval(pg_get_serial_sequence('"dbo"."ControllerKind"', 'ControllerKind_ID'), COALESCE((SELECT MAX("ControllerKind_ID") FROM "dbo"."ControllerKind"), 1));
-- DataAcquisitionSystemKind
INSERT INTO "dbo"."DataAcquisitionSystemKind" ("DataAcquisitionSystemKind_ID", "Name", "Description") VALUES (1, 'SCADA', 'Supervisory Control and Data Acquisition system.');
INSERT INTO "dbo"."DataAcquisitionSystemKind" ("DataAcquisitionSystemKind_ID", "Name", "Description") VALUES (2, 'PLC', 'Programmable Logic Controller.');
INSERT INTO "dbo"."DataAcquisitionSystemKind" ("DataAcquisitionSystemKind_ID", "Name", "Description") VALUES (3, 'Field monitoring station', 'Deployable measurement station capable of hosting multiple devices and recording their data streams.');
INSERT INTO "dbo"."DataAcquisitionSystemKind" ("DataAcquisitionSystemKind_ID", "Name", "Description") VALUES (4, 'IoT Gateway', 'Internet-of-Things gateway aggregating sensor streams.');
INSERT INTO "dbo"."DataAcquisitionSystemKind" ("DataAcquisitionSystemKind_ID", "Name", "Description") VALUES (5, 'Manual entry', 'Data entered manually by an operator (spreadsheet, form).');
INSERT INTO "dbo"."DataAcquisitionSystemKind" ("DataAcquisitionSystemKind_ID", "Name", "Description") VALUES (6, 'Other', 'System type not covered by the other categories.');
SELECT setval(pg_get_serial_sequence('"dbo"."DataAcquisitionSystemKind"', 'DataAcquisitionSystemKind_ID'), COALESCE((SELECT MAX("DataAcquisitionSystemKind_ID") FROM "dbo"."DataAcquisitionSystemKind"), 1));
-- DataProvenanceKind
INSERT INTO "dbo"."DataProvenanceKind" ("DataProvenanceKind_ID", "Name", "Description") VALUES (1, 'Sensor', 'Value acquired directly from an instrument or sensor in the field');
INSERT INTO "dbo"."DataProvenanceKind" ("DataProvenanceKind_ID", "Name", "Description") VALUES (2, 'Laboratory', 'Value determined by laboratory chemical or physical analysis');
INSERT INTO "dbo"."DataProvenanceKind" ("DataProvenanceKind_ID", "Name", "Description") VALUES (3, 'Controller Output', 'Value generated by a control algorithm.');
INSERT INTO "dbo"."DataProvenanceKind" ("DataProvenanceKind_ID", "Name", "Description") VALUES (4, 'Model Output', 'Value generated by a simulation, model, or prediction algorithm not involved in control.');
INSERT INTO "dbo"."DataProvenanceKind" ("DataProvenanceKind_ID", "Name", "Description") VALUES (5, 'External Source', 'Value imported from an external dataset or third-party system');
INSERT INTO "dbo"."DataProvenanceKind" ("DataProvenanceKind_ID", "Name", "Description") VALUES (6, 'Forecast', 'Future-dated value produced by a forecasting model');
INSERT INTO "dbo"."DataProvenanceKind" ("DataProvenanceKind_ID", "Name", "Description") VALUES (7, 'Derived', 'Value produced by applying a data-processing algorithm to one or more existing channels.');
SELECT setval(pg_get_serial_sequence('"dbo"."DataProvenanceKind"', 'DataProvenanceKind_ID'), COALESCE((SELECT MAX("DataProvenanceKind_ID") FROM "dbo"."DataProvenanceKind"), 1));
-- EquipmentKind
INSERT INTO "dbo"."EquipmentKind" ("EquipmentKind_ID", "Name", "Description") VALUES (1, 'Online sensor', 'Device measuring in place and emitting a continuous signal.');
INSERT INTO "dbo"."EquipmentKind" ("EquipmentKind_ID", "Name", "Description") VALUES (2, 'Offline analyzer', 'Instrument analyzing samples brought to it, in the field or in a laboratory.');
INSERT INTO "dbo"."EquipmentKind" ("EquipmentKind_ID", "Name", "Description") VALUES (3, 'Sampler', 'Device collecting physical samples for later analysis.');
INSERT INTO "dbo"."EquipmentKind" ("EquipmentKind_ID", "Name", "Description") VALUES (4, 'Other', 'Equipment type not covered by the other categories.');
SELECT setval(pg_get_serial_sequence('"dbo"."EquipmentKind"', 'EquipmentKind_ID'), COALESCE((SELECT MAX("EquipmentKind_ID") FROM "dbo"."EquipmentKind"), 1));
-- EventKind
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (1, 'Calibration', 'Adjustment of sensor output to match a known reference standard');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (2, 'Cleaning', 'Physical cleaning or flushing of a sensor or sampling point to restore signal quality');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (3, 'Repair', 'Corrective action performed following a recorded failure');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (4, 'PartReplacement', 'Replacement of a sub-component (membrane, electrode, probe tip) without swapping the full unit');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (5, 'Replacement', 'Full swap of a sensor or equipment unit');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (6, 'SoftwareUpdate', 'Update to embedded firmware, driver, or control software of a device');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (7, 'Validation', 'Comparison of a sensor''s output against a reference value (a standard, a grab sample or a reference meter), with or without recorded acceptance criteria; nothing is adjusted');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (8, 'Verification', 'Functional check of an instrument under controlled conditions (bench test, simulated or injected signal) against its specification, not against a process reference');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (9, 'VisualInspection', 'Non-destructive observation of equipment condition without intervention');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (10, 'Commissioning', 'Formal activation of equipment or a system node into operational service');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (11, 'Decommissioning', 'Formal retirement of equipment or a system node from operational service');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (12, 'OutOfService', 'Planned or unplanned removal from service (shutdown, isolation) without full decommissioning');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (13, 'PowerOutage', 'Loss of electrical power affecting a device, interface, or site');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (14, 'ControllerCrash', 'Unplanned software or hardware fault causing a controller or DAS to stop functioning');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (15, 'OperationalChange', 'Any deliberate change in operational configuration, set-point, or procedure not covered by a more specific kind');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (16, 'WeatherEvent', 'Rainfall, snowmelt or other weather affecting the plant''s inflow or operation');
INSERT INTO "dbo"."EventKind" ("EventKind_ID", "Name", "Description") VALUES (17, 'Failure', 'Unplanned loss of function of a device, interface or system node');
SELECT setval(pg_get_serial_sequence('"dbo"."EventKind"', 'EventKind_ID'), COALESCE((SELECT MAX("EventKind_ID") FROM "dbo"."EventKind"), 1));
-- OperationKind
INSERT INTO "dbo"."OperationKind" ("OperationKind_ID", "Name", "Description") VALUES (1, 'Unprocessed', 'No operations applied — used for the raw channel trait only');
INSERT INTO "dbo"."OperationKind" ("OperationKind_ID", "Name", "Description") VALUES (2, 'OutlierRemoval', 'Spikes and statistical outliers removed or flagged');
INSERT INTO "dbo"."OperationKind" ("OperationKind_ID", "Name", "Description") VALUES (3, 'DriftCorrection', 'Sensor drift or baseline shift corrected');
INSERT INTO "dbo"."OperationKind" ("OperationKind_ID", "Name", "Description") VALUES (4, 'FaultRemoval', 'Instrument faults and implausible values removed');
INSERT INTO "dbo"."OperationKind" ("OperationKind_ID", "Name", "Description") VALUES (5, 'Smoothing', 'Noise reduced by a smoothing or averaging algorithm');
INSERT INTO "dbo"."OperationKind" ("OperationKind_ID", "Name", "Description") VALUES (6, 'Interpolation', 'Missing values filled from observations bracketing the gap on both sides');
INSERT INTO "dbo"."OperationKind" ("OperationKind_ID", "Name", "Description") VALUES (7, 'Reconstruction', 'Values generated where no bracketing observation existed — from a model, a correlated channel or a seasonal profile');
INSERT INTO "dbo"."OperationKind" ("OperationKind_ID", "Name", "Description") VALUES (8, 'AdjustmentReversal', 'Adjustments made at calibration undone, restoring the signal as it would have read without them');
-- PersonRole
INSERT INTO "dbo"."PersonRole" ("PersonRole_ID", "Name", "Description") VALUES (1, 'MSc', 'Master of Science student');
INSERT INTO "dbo"."PersonRole" ("PersonRole_ID", "Name", "Description") VALUES (2, 'Postdoc', 'Postdoctoral researcher');
INSERT INTO "dbo"."PersonRole" ("PersonRole_ID", "Name", "Description") VALUES (3, 'Intern', 'Student or visiting intern');
INSERT INTO "dbo"."PersonRole" ("PersonRole_ID", "Name", "Description") VALUES (4, 'PhD', 'Doctoral student or PhD candidate');
INSERT INTO "dbo"."PersonRole" ("PersonRole_ID", "Name", "Description") VALUES (5, 'Professor', 'Faculty professor or principal investigator');
INSERT INTO "dbo"."PersonRole" ("PersonRole_ID", "Name", "Description") VALUES (6, 'Research Professional', 'Research associate or research professional');
INSERT INTO "dbo"."PersonRole" ("PersonRole_ID", "Name", "Description") VALUES (7, 'Technician', 'Laboratory or field technician');
INSERT INTO "dbo"."PersonRole" ("PersonRole_ID", "Name", "Description") VALUES (8, 'Administrator', 'Administrative or facility staff member');
INSERT INTO "dbo"."PersonRole" ("PersonRole_ID", "Name", "Description") VALUES (9, 'Guest', 'External guest or visiting collaborator');
SELECT setval(pg_get_serial_sequence('"dbo"."PersonRole"', 'PersonRole_ID'), COALESCE((SELECT MAX("PersonRole_ID") FROM "dbo"."PersonRole"), 1));
-- ProcedureKind
INSERT INTO "dbo"."ProcedureKind" ("ProcedureKind_ID", "Name", "Description") VALUES (1, 'Maintenance and Cleaning Protocol', 'Procedures for routine maintenance, cleaning, and upkeep of equipment');
INSERT INTO "dbo"."ProcedureKind" ("ProcedureKind_ID", "Name", "Description") VALUES (2, 'Calibration Protocol', 'Step-by-step instructions for calibrating instruments or sensors');
INSERT INTO "dbo"."ProcedureKind" ("ProcedureKind_ID", "Name", "Description") VALUES (3, 'Validation Protocol', 'Procedures for validating measurements, methods, or models');
INSERT INTO "dbo"."ProcedureKind" ("ProcedureKind_ID", "Name", "Description") VALUES (4, 'Laboratory Method Protocol', 'Standardised laboratory analytical methods (e.g. ISO, ASTM, APHA)');
INSERT INTO "dbo"."ProcedureKind" ("ProcedureKind_ID", "Name", "Description") VALUES (5, 'Software Manual', 'User or operational manuals for software tools used in data acquisition or processing');
INSERT INTO "dbo"."ProcedureKind" ("ProcedureKind_ID", "Name", "Description") VALUES (6, 'Reference value certification', 'How the value of a reference standard was established, as stated on its certificate of analysis');
SELECT setval(pg_get_serial_sequence('"dbo"."ProcedureKind"', 'ProcedureKind_ID'), COALESCE((SELECT MAX("ProcedureKind_ID") FROM "dbo"."ProcedureKind"), 1));
-- ProcessUnitKind
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (1, 'Structural', 'Area', 'Broad spatial zone grouping other units (e.g. biological treatment area)');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (2, 'Structural', 'Zone', 'Defined functional sub-zone within a process area');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (3, 'Structural', 'Tank', 'Generic enclosed vessel — prefer a Treatment term where one describes what the tank is for');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (9, 'Structural', 'Basin', 'Generic open or partially open containment structure — prefer a Treatment term where one applies');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (12, 'Structural', 'Train', 'One parallel process line through a plant, grouping the units that treat a shared share of the flow');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (13, 'Structural', 'Storage tank', 'Vessel holding liquid for later use or discharge, with no treatment intended');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (14, 'Structural', 'Equalization basin', 'Basin buffering flow or load variation so downstream units see a steadier feed');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (4, 'Treatment', 'Reactor', 'Generic vessel for controlled biological or chemical reaction — prefer a specific reactor term where one applies');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (8, 'Treatment', 'Clarifier', 'Gravity settling vessel separating solids from liquid. Whether it is primary or secondary is recorded as the unit''s treatment stage, not as its kind');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (15, 'Treatment', 'Aerated activated sludge reactor', 'Activated sludge reactor designed to be aerated, holding a suspended culture in contact with oxygen. Design intent — the oxygen actually present is a measurement');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (16, 'Treatment', 'Anoxic activated sludge reactor', 'Activated sludge reactor designed to run without aeration on nitrate as electron acceptor, typically for denitrification');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (17, 'Treatment', 'Anaerobic activated sludge reactor', 'Activated sludge reactor designed to run free of both oxygen and nitrate, typically for biological phosphorus release');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (18, 'Treatment', 'Sequencing batch reactor', 'Single vessel cycling fill, react, settle and decant in time rather than separating them in space');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (19, 'Treatment', 'Membrane bioreactor', 'Activated sludge reactor whose biomass is retained by a membrane instead of by a settling stage');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (20, 'Treatment', 'Digester', 'Vessel stabilising sludge by microbial degradation of its biodegradable organic content, anaerobically producing biogas or aerobically consuming oxygen');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (21, 'Treatment', 'Thermal hydrolysis unit', 'Unit conditioning sludge under heat and pressure to improve its digestibility and dewaterability (e.g. a Cambi installation)');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (22, 'Treatment', 'Screen', 'Bar rack or perforated surface retaining solids too large to pass, cleared by raking or brushing');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (23, 'Treatment', 'Grit chamber', 'Chamber settling dense inorganic particles at a controlled velocity that keeps lighter organic solids in suspension');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (24, 'Treatment', 'Dissolved-air flotation unit', 'Unit separating solids by attaching fine air bubbles so they rise and are skimmed off');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (25, 'Treatment', 'Membrane module', 'Unit separating a feed into permeate and retentate across a semi-permeable barrier');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (26, 'Treatment', 'UV reactor', 'Unit inactivating pathogens by exposing a stream to ultraviolet irradiation at a design dose');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (27, 'Treatment', 'Contact basin', 'Basin holding a stream in contact with a dosed disinfectant for a design detention time');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (28, 'Treatment', 'Thickener', 'Unit concentrating sludge solids ahead of digestion or dewatering');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (29, 'Treatment', 'Dewatering unit', 'Unit removing water from sludge mechanically (centrifuge, belt or filter press, screw press)');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (5, 'Conveyance', 'Pipe', 'Conduit transporting liquid between process units');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (6, 'Conveyance', 'Pump', 'Mechanical device for moving liquid');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (7, 'Conveyance', 'Valve', 'Flow control device regulating liquid passage');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (10, 'Conveyance', 'Blower', 'Mechanical device for supplying air or gas');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (30, 'Conveyance', 'Weir', 'Overflow structure setting a level or measuring a flow');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (31, 'Conveyance', 'Splitter box', 'Structure dividing one flow between two or more downstream units');
INSERT INTO "dbo"."ProcessUnitKind" ("ProcessUnitKind_ID", "Category", "Name", "Description") VALUES (11, NULL, 'Other', 'Process unit kind not covered by the standard vocabulary');
SELECT setval(pg_get_serial_sequence('"dbo"."ProcessUnitKind"', 'ProcessUnitKind_ID'), COALESCE((SELECT MAX("ProcessUnitKind_ID") FROM "dbo"."ProcessUnitKind"), 1));
-- QualityCode
INSERT INTO "dbo"."QualityCode" ("QualityCode_ID", "Name", "Description", "IsUsable") VALUES (1, 'Accepted', 'Measurement meets quality criteria and is fit for use', TRUE);
INSERT INTO "dbo"."QualityCode" ("QualityCode_ID", "Name", "Description", "IsUsable") VALUES (2, 'Suspect', 'Measurement may be unreliable; flagged for manual review', TRUE);
INSERT INTO "dbo"."QualityCode" ("QualityCode_ID", "Name", "Description", "IsUsable") VALUES (3, 'Rejected', 'Measurement is invalid and must not be used', FALSE);
INSERT INTO "dbo"."QualityCode" ("QualityCode_ID", "Name", "Description", "IsUsable") VALUES (4, 'BelowLoD', 'Result is below the method''s limit of detection', FALSE);
INSERT INTO "dbo"."QualityCode" ("QualityCode_ID", "Name", "Description", "IsUsable") VALUES (5, 'AboveLoQ', 'Result exceeds the limit of quantification (instrument saturated)', FALSE);
INSERT INTO "dbo"."QualityCode" ("QualityCode_ID", "Name", "Description", "IsUsable") VALUES (6, 'Outlier', 'Statistical outlier; not automatically invalid but requires review', TRUE);
-- ReviewStatus
INSERT INTO "dbo"."ReviewStatus" ("ReviewStatus_ID", "Name", "Description") VALUES (1, 'Pending', 'Measurement recorded but not yet reviewed/approved');
INSERT INTO "dbo"."ReviewStatus" ("ReviewStatus_ID", "Name", "Description") VALUES (2, 'Approved', 'Measurement reviewed and approved by a designated reviewer');
INSERT INTO "dbo"."ReviewStatus" ("ReviewStatus_ID", "Name", "Description") VALUES (3, 'Rejected', 'Measurement reviewed and rejected');
-- SampleCollectionKind
INSERT INTO "dbo"."SampleCollectionKind" ("SampleCollectionKind_ID", "Name", "Description") VALUES (1, 'Grab', 'Single instantaneous sample collected at one point in time');
INSERT INTO "dbo"."SampleCollectionKind" ("SampleCollectionKind_ID", "Name", "Description") VALUES (2, 'Composite24h', 'Flow- or time-proportional composite over a 24-hour period');
INSERT INTO "dbo"."SampleCollectionKind" ("SampleCollectionKind_ID", "Name", "Description") VALUES (3, 'Composite8h', 'Flow- or time-proportional composite over an 8-hour period');
INSERT INTO "dbo"."SampleCollectionKind" ("SampleCollectionKind_ID", "Name", "Description") VALUES (4, 'Passive', 'Passive sampler deployed over an extended exposure period');
INSERT INTO "dbo"."SampleCollectionKind" ("SampleCollectionKind_ID", "Name", "Description") VALUES (5, 'Other', 'Collection kind not covered by the standard vocabulary');
INSERT INTO "dbo"."SampleCollectionKind" ("SampleCollectionKind_ID", "Name", "Description") VALUES (6, 'In situ', 'Measured in place by an instrument at the sampling point; the measured medium is not taken away');
SELECT setval(pg_get_serial_sequence('"dbo"."SampleCollectionKind"', 'SampleCollectionKind_ID'), COALESCE((SELECT MAX("SampleCollectionKind_ID") FROM "dbo"."SampleCollectionKind"), 1));
-- SampleKind
INSERT INTO "dbo"."SampleKind" ("SampleKind_ID", "Name", "Description") VALUES (1, 'Field', 'Sample collected from a real-world site or process');
INSERT INTO "dbo"."SampleKind" ("SampleKind_ID", "Name", "Description") VALUES (2, 'Synthetic', 'Laboratory-prepared sample with known composition');
INSERT INTO "dbo"."SampleKind" ("SampleKind_ID", "Name", "Description") VALUES (3, 'Master Standard', 'Reference standard used to prepare derived standards');
INSERT INTO "dbo"."SampleKind" ("SampleKind_ID", "Name", "Description") VALUES (4, 'Derived Standard', 'Dilution or aliquot derived from a master standard');
INSERT INTO "dbo"."SampleKind" ("SampleKind_ID", "Name", "Description") VALUES (5, 'Blank', 'Blank sample used to detect contamination or baseline');
SELECT setval(pg_get_serial_sequence('"dbo"."SampleKind"', 'SampleKind_ID'), COALESCE((SELECT MAX("SampleKind_ID") FROM "dbo"."SampleKind"), 1));
-- SampleMaterialKind
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (1, 'grit', 'Sand, gravel, and heavy inert solids removed at the headworks');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (2, 'domestic wastewater', 'Sanitary sewage of primarily domestic origin');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (3, 'combined wastewater', 'Mixed sanitary and stormwater flow from a combined sewer');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (4, 'stormwater', 'Runoff collected from rainfall or snowmelt');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (5, 'preliminary effluent', 'Flow after preliminary treatment (screening, grit removal)');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (6, 'primary effluent', 'Clarified flow leaving primary settling');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (7, 'secondary effluent', 'Clarified flow leaving secondary (biological) treatment');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (8, 'tertiary effluent', 'Flow leaving tertiary/advanced treatment or final polishing');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (9, 'mixed liquor', 'Aerated mixture of wastewater and activated sludge in the bioreactor');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (10, 'settled activated sludge', 'Settled biomass returned or wasted from clarifiers (RAS/WAS)');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (11, 'floating activated sludge', 'Poorly-settling (bulking) flocs floating at the surface of basins or clarifiers');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (12, 'sludge blanket', 'Settled sludge layer at the bottom of a clarifier or thickener');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (13, 'scum/foam', 'Floating scum or biological foam skimmed from tank surfaces');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (14, 'digester sludge', 'Sludge inside an anaerobic or aerobic digester');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (15, 'digestate', 'Combined liquid/solid output of a digestion process');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (16, 'digested sludge', 'Stabilised sludge withdrawn after digestion');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (17, 'dewatered sludge', 'Sludge cake after mechanical dewatering');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (18, 'dried sludge', 'Thermally or air-dried sludge solids');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (19, 'concentrate', 'Reject/retentate stream from a membrane process');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (20, 'permeate', 'Filtered stream passing through a membrane');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (21, 'tap water', 'Potable water from the distribution network');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (22, 'demineralized water', 'Water with dissolved minerals removed');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (23, 'deionized water', 'Water with ions removed by ion exchange');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (24, 'nanofiltered water', 'Water treated by nanofiltration');
INSERT INTO "dbo"."SampleMaterialKind" ("SampleMaterialKind_ID", "Name", "Description") VALUES (25, 'ultrafiltered water', 'Water treated by ultrafiltration');
SELECT setval(pg_get_serial_sequence('"dbo"."SampleMaterialKind"', 'SampleMaterialKind_ID'), COALESCE((SELECT MAX("SampleMaterialKind_ID") FROM "dbo"."SampleMaterialKind"), 1));
-- SiteKind
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (1, 'Municipal Wastewater Treatment Plant', 'Municipal or industrial facility treating wastewater before discharge');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (2, 'Combined Sewer Overflow', 'Point where combined sewer system discharges during high-flow events');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (3, 'River / Stream', 'Natural flowing surface water body');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (4, 'Lake / Reservoir', 'Natural or artificial standing body of water');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (5, 'Groundwater / Well', 'Subsurface water source accessed via a well or borehole');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (6, 'Drinking Water Distribution Network Access Point', 'Monitoring point within a potable water distribution network');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (7, 'Canal', 'Artificial waterway for water transport or drainage');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (8, 'Wastewater Pumping Station', 'Facility that pumps wastewater through the collection network');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (9, 'Combined Drainage Network Access Point', 'Monitoring point within a combined stormwater and wastewater network');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (10, 'Rainwater Drainage Network Access Point', 'Monitoring point within a stormwater-only drainage network');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (11, 'Wastewater Drainage Network Access Point', 'Monitoring point within a sanitary sewer network');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (12, 'Experimental Wastewater Treatment Plant', 'Small-scale experimental treatment or process facility');
INSERT INTO "dbo"."SiteKind" ("SiteKind_ID", "Name", "Description") VALUES (13, 'Other', 'Site kind not covered by the standard vocabulary');
SELECT setval(pg_get_serial_sequence('"dbo"."SiteKind"', 'SiteKind_ID'), COALESCE((SELECT MAX("SiteKind_ID") FROM "dbo"."SiteKind"), 1));
-- StreamKind
INSERT INTO "dbo"."StreamKind" ("StreamKind_ID", "Name", "Description") VALUES (1, 'Sensor', 'A sensor measurement stream (Channel subtype of Stream)');
INSERT INTO "dbo"."StreamKind" ("StreamKind_ID", "Name", "Description") VALUES (2, 'Lab', 'A laboratory measurement stream (AnalysisSeries subtype of Stream)');
-- TreatmentStage
INSERT INTO "dbo"."TreatmentStage" ("TreatmentStage_ID", "SortOrder", "Name", "Description") VALUES (1, 1, 'Preliminary', 'Removes the gross solids, rags and grit that would damage or foul the units downstream');
INSERT INTO "dbo"."TreatmentStage" ("TreatmentStage_ID", "SortOrder", "Name", "Description") VALUES (2, 2, 'Primary', 'Removes settleable and floatable material from a raw stream by physical means, ahead of any biological step');
INSERT INTO "dbo"."TreatmentStage" ("TreatmentStage_ID", "SortOrder", "Name", "Description") VALUES (3, 3, 'Secondary', 'Removes dissolved and colloidal organic matter biologically, together with the separation of the biomass this produces');
INSERT INTO "dbo"."TreatmentStage" ("TreatmentStage_ID", "SortOrder", "Name", "Description") VALUES (4, 4, 'Tertiary', 'Polishes a secondary effluent — residual solids, nutrients, micropollutants or pathogens — beyond what the secondary stage achieves');
INSERT INTO "dbo"."TreatmentStage" ("TreatmentStage_ID", "SortOrder", "Name", "Description") VALUES (5, 5, 'Sludge line', 'Treats the solids drawn off the water line rather than the water itself');
SELECT setval(pg_get_serial_sequence('"dbo"."TreatmentStage"', 'TreatmentStage_ID'), COALESCE((SELECT MAX("TreatmentStage_ID") FROM "dbo"."TreatmentStage"), 1));
-- Unit
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (1, 'mg/L', 'https://qudt.org/vocab/unit/MilliGM-PER-L', '-3,1,0,0,0,0,0', 0.001, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (2, 'NTU', 'https://qudt.org/vocab/unit/NTU', '0,0,0,0,0,0,0', NULL, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (3, 'pH units', 'https://qudt.org/vocab/unit/PH', '0,0,0,0,0,0,0', NULL, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (4, '°C', 'https://qudt.org/vocab/unit/DEG_C', '0,0,0,0,1,0,0', 1.0, 273.15);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (5, 'mS/cm', 'https://qudt.org/vocab/unit/MilliS-PER-CentiM', '-3,-1,3,2,0,0,0', 0.1, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (6, 'nm', 'https://qudt.org/vocab/unit/NanoM', '1,0,0,0,0,0,0', 1e-09, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (7, 'µm', 'https://qudt.org/vocab/unit/MicroM', '1,0,0,0,0,0,0', 1e-06, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (8, 'm/s', 'https://qudt.org/vocab/unit/M-PER-SEC', '1,0,-1,0,0,0,0', 1.0, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (9, 'Status Code', NULL, NULL, NULL, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (10, 'AU', NULL, '0,0,0,0,0,0,0', NULL, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (11, '-', 'https://qudt.org/vocab/unit/UNITLESS', '0,0,0,0,0,0,0', 1.0, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (12, 'm³/h', 'https://qudt.org/vocab/unit/M3-PER-HR', '3,0,-1,0,0,0,0', 0.0002777777777777778, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (13, 'm', 'https://qudt.org/vocab/unit/M', '1,0,0,0,0,0,0', 1.0, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (14, 'Nm³/h', NULL, NULL, NULL, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (15, '%', 'https://qudt.org/vocab/unit/PERCENT', '0,0,0,0,0,0,0', 0.01, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (16, 'm/h', 'https://qudt.org/vocab/unit/M-PER-HR', '1,0,-1,0,0,0,0', 0.0002777777777777778, NULL);
INSERT INTO "dbo"."Unit" ("Unit_ID", "Unit", "QUDT_IRI", "UnitVector", "SI_Multiplier", "SI_Offset") VALUES (17, 'RU', NULL, NULL, NULL, NULL);
SELECT setval(pg_get_serial_sequence('"dbo"."Unit"', 'Unit_ID'), COALESCE((SELECT MAX("Unit_ID") FROM "dbo"."Unit"), 1));
-- ValueKind
INSERT INTO "dbo"."ValueKind" ("ValueKind_ID", "Name", "Description") VALUES (1, 'Scalar', 'A single numeric measurement value (e.g. temperature, concentration)');
INSERT INTO "dbo"."ValueKind" ("ValueKind_ID", "Name", "Description") VALUES (2, 'Vector', 'An ordered sequence of numeric values (e.g. particle size distribution)');
INSERT INTO "dbo"."ValueKind" ("ValueKind_ID", "Name", "Description") VALUES (3, 'Matrix', 'A two-dimensional array of values (e.g. excitation-emission matrix)');
INSERT INTO "dbo"."ValueKind" ("ValueKind_ID", "Name", "Description") VALUES (4, 'Image', 'A raster image stored as a binary file');
SELECT setval(pg_get_serial_sequence('"dbo"."ValueKind"', 'ValueKind_ID'), COALESCE((SELECT MAX("ValueKind_ID") FROM "dbo"."ValueKind"), 1));
-- Parameter
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('TSS concentration', 1, 'Total suspended solids', NULL, 1, 'http://qudt.org/vocab/quantitykind/MassConcentration');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('COD concentration', 2, 'Chemical oxygen demand', NULL, 1, 'http://qudt.org/vocab/quantitykind/MassConcentration');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('pH', 3, 'Hydrogen ion concentration', 'http://purl.obolibrary.org/obo/PATO_0001842', 1, 'http://qudt.org/vocab/quantitykind/PH');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Temperature', 4, 'Water temperature', 'http://purl.obolibrary.org/obo/ENVO_09200014', 1, 'http://qudt.org/vocab/quantitykind/Temperature');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Conductivity', 5, 'Electrical conductivity', 'http://purl.obolibrary.org/obo/PATO_0001757', 1, 'http://qudt.org/vocab/quantitykind/ElectricConductivity');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Sensor Status', 6, 'Per-channel operational status code', NULL, 1, NULL);
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Device Status', 7, 'Overall equipment health status code', NULL, 1, NULL);
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Dissolved oxygen concentration', 8, 'Dissolved oxygen concentration in water', 'http://purl.obolibrary.org/obo/CHEBI_15379', 1, 'http://qudt.org/vocab/quantitykind/MassConcentration');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Turbidity', 9, 'Water turbidity measured by nephelometry', NULL, 1, 'http://qudt.org/vocab/quantitykind/Turbidity');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Absorbance spectrum', 10, 'UV-Vis spectral absorbance (per-wavelength vector, unit AU)', NULL, 2, NULL);
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Ammonium-N concentration', 11, 'Ammonium nitrogen concentration (NH4-N)', 'http://purl.obolibrary.org/obo/CHEBI_28938', 1, 'http://qudt.org/vocab/quantitykind/MassConcentration');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Nitrate-N concentration', 12, 'Nitrate nitrogen concentration as NO3-N equivalent', 'http://purl.obolibrary.org/obo/CHEBI_17632', 1, 'http://qudt.org/vocab/quantitykind/MassConcentration');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('COD filtered concentration', 13, 'Filtered COD (CODf) — soluble fraction of chemical oxygen demand', NULL, 1, 'http://qudt.org/vocab/quantitykind/MassConcentration');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Flow', 14, 'Volumetric flow rate', 'http://purl.obolibrary.org/obo/PATO_0001574', 1, 'http://qudt.org/vocab/quantitykind/VolumeFlowRate');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Level', 15, 'Water level / depth', 'http://purl.obolibrary.org/obo/PATO_0001595', 1, 'http://qudt.org/vocab/quantitykind/Length');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('floc_morphology', 16, 'Activated sludge floc morphology image from inline microscope', NULL, 4, NULL);
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Potassium concentration', 17, 'Potassium concentration (K)', 'http://purl.obolibrary.org/obo/CHEBI_29103', 1, 'http://qudt.org/vocab/quantitykind/MassConcentration');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Light Absorbance', 18, 'Scalar light absorbance measurement', NULL, 1, 'http://qudt.org/vocab/quantitykind/Absorbance');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Nitrite-N concentration', 19, 'Nitrite nitrogen concentration (NO2-N)', 'http://purl.obolibrary.org/obo/CHEBI_16301', 1, 'http://qudt.org/vocab/quantitykind/MassConcentration');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('NOx-N concentration', 20, 'Total oxidized nitrogen (NO3-N + NO2-N)', NULL, 1, 'http://qudt.org/vocab/quantitykind/MassConcentration');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Air flow', 21, 'Volumetric air/gas flow rate', 'http://purl.obolibrary.org/obo/PATO_0001574', 1, 'http://qudt.org/vocab/quantitykind/VolumeFlowRate');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Valve position', 22, 'Control valve analog output position (0-100%)', NULL, 1, NULL);
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('TSS mass fraction', 23, 'Fraction of total suspended-solids mass in a settling-velocity class (ViCAs distribution, vector over m/h axis)', NULL, 2, 'http://qudt.org/vocab/quantitykind/DimensionlessRatio');
INSERT INTO "dbo"."Parameter" ("Parameter", "Parameter_ID", "Description", "Ontology_IRI", "ValueKind_ID", "QUDT_QuantityKind_IRI") VALUES ('Fluorescence', 24, 'Fluorescence excitation-emission matrix (EEM) intensity, matrix over excitation-nm x emission-nm axes', NULL, 3, NULL);
SELECT setval(pg_get_serial_sequence('"dbo"."Parameter"', 'Parameter_ID'), COALESCE((SELECT MAX("Parameter_ID") FROM "dbo"."Parameter"), 1));
-- Procedures
INSERT INTO "dbo"."Procedures" ("Procedure_ID", "ProcedureName", "Description", "ProcedureLocation") VALUES (1, 'Grab sampling', 'Manual grab sample collected at water surface', '/procedures/grab_sampling.pdf');
INSERT INTO "dbo"."Procedures" ("Procedure_ID", "ProcedureName", "Description", "ProcedureLocation") VALUES (2, '24h composite', 'Time-weighted 24-hour composite sample via autosampler', '/procedures/composite_24h.pdf');
INSERT INTO "dbo"."Procedures" ("Procedure_ID", "ProcedureName", "Description", "ProcedureLocation") VALUES (3, 'Online continuous', 'Continuous in-situ measurement with data logging', '/procedures/online_continuous.pdf');
INSERT INTO "dbo"."Procedures" ("Procedure_ID", "ProcedureName", "ProcedureKind_ID", "Description") VALUES (4, 'Manufacturer certificate', 6, 'Value certified by the manufacturer of a reference standard, as printed on its certificate of analysis');
SELECT setval(pg_get_serial_sequence('"dbo"."Procedures"', 'Procedure_ID'), COALESCE((SELECT MAX("Procedure_ID") FROM "dbo"."Procedures"), 1));
-- SampleKindSamplingPoint
INSERT INTO "dbo"."SampleKindSamplingPoint" ("SampleKind_ID", "HasSamplingPoint") VALUES (1, TRUE);
INSERT INTO "dbo"."SampleKindSamplingPoint" ("SampleKind_ID", "HasSamplingPoint") VALUES (2, FALSE);
INSERT INTO "dbo"."SampleKindSamplingPoint" ("SampleKind_ID", "HasSamplingPoint") VALUES (3, FALSE);
INSERT INTO "dbo"."SampleKindSamplingPoint" ("SampleKind_ID", "HasSamplingPoint") VALUES (4, FALSE);
INSERT INTO "dbo"."SampleKindSamplingPoint" ("SampleKind_ID", "HasSamplingPoint") VALUES (5, FALSE);
INSERT INTO "dbo"."SampleKindSamplingPoint" ("SampleKind_ID", "HasSamplingPoint") VALUES (5, TRUE);

-- ParameterHasUnit (generated by ontology_query.py)
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (1, 1);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (2, 1);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (3, 3);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (4, 4);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (5, 5);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (8, 1);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (9, 2);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (10, 10);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (11, 1);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (12, 1);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (13, 1);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (14, 12);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (15, 6);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (15, 7);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (15, 13);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (17, 1);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (18, 10);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (18, 11);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (19, 1);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (20, 1);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (21, 12);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (21, 14);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (22, 15);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (23, 11);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (23, 15);
INSERT INTO "dbo"."ParameterHasUnit" ("Parameter_ID", "Unit_ID") VALUES (24, 17);
