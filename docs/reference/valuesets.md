# Value Sets

Controlled vocabularies and seeded lookup tables defined in `schema_dictionary/tables/*.yaml`.


<span id="annotationkind"></span>

## AnnotationKind

Controlled vocabulary of verdicts that can be passed on time series data. An annotation says what is wrong with the data, never why — the why lives on the Event it optionally cites via Event_ID (see ADR-0007). Cause-named kinds belong in EventKind. Each kind has a display color for UI rendering.


| AnnotationKind_ID | Name | Description | Color |
|-------|-------|-------|-------|
| 4 | Anomaly | Unexplained behaviour — something happened here that no known event accounts for | #FF69B4 |
| 7 | Data Quality | Suspect data quality (drift, fouling); cite the Event that caused it if known | #AA44FF |
| 8 | Note | General commentary | #888888 |
| 9 | Exclusion | Data should be excluded from analysis | #CC0000 |
| 10 | Confirmed | Data has been reviewed and accepted as valid | #00AA00 |

<span id="binkind"></span>

## BinKind

Controlled vocabulary defining how bins on a ValueBinningAxis are specified. Each axis declares exactly one kind, and all bins on that axis must conform to it.


| BinKind_ID | Name | Description |
|-------|-------|-------|
| 1 | interval | Bins defined by lower and upper bounds only |
| 2 | interval_with_nominal | Bins defined by bounds plus a nominal center value (e.g., comes from a table with columns showing the mean settling velocity, but the bin in fact collects data between a min and max value (not a point value)). |
| 3 | nominal | Bins defined by a single nominal (exact) value only (e.g., absorbance at exactly 200 nm). |

<span id="campaignkind"></span>

## CampaignKind

Controlled vocabulary classifying the nature of a Campaign (Experiment, Operations, Commissioning)


| CampaignKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Experiment | Planned scientific investigation under controlled or semi-controlled conditions |
| 2 | Regular operation | Routine monitoring or operational run of the monitored process |
| 3 | Commissioning | Initial setup, calibration, and qualification of equipment or a process |

<span id="channelkind"></span>

## ChannelKind

Controlled vocabulary describing what kind of information a Channel carries (Value / Status / Alarm / Uncertainty). Sub-signals (Status, Alarm, Uncertainty) attach to their parent value Channel via Channel.ParentChannel_ID; a Value channel never has a parent.


| ChannelKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Value | Primary measurement or output value |
| 2 | Status | Device or measurement status flag |
| 3 | Alarm | Alarm or alert indicator |
| 4 | Uncertainty | Measurement uncertainty estimate |

<span id="controlloopportkind"></span>

## ControlLoopPortKind

Controlled vocabulary for the functional kind of a Channel within a ControlLoop. 'Other' is an explicit escape hatch for novel control schemes; its use should be accompanied by a description in ControlLoop.Description.


| ControlLoopPortKind_ID | Name | Description |
|-------|-------|-------|
| 1 | MeasuredVariable | The controlled or observed process variable |
| 2 | ManipulatedVariable | The actuator or output adjusted by the controller |
| 3 | SetPoint | Target value supplied to the controller |
| 4 | Disturbance | Measured input that affects the process; not manipulated |
| 5 | PredictedOutput | Model-predicted value of the controlled variable |
| 6 | Other | Escape hatch for novel kinds; describe in ControlLoop.Description |

<span id="controllerkind"></span>

## ControllerKind

Controlled vocabulary for control loop algorithm classes


| ControllerKind_ID | Name | Description |
|-------|-------|-------|
| 1 | PID | Proportional-Integral-Derivative controller |
| 2 | Feedforward | Open-loop controller that acts on predicted disturbances |
| 3 | MPC | Model Predictive Controller using an internal process model |
| 4 | On-Off | Bang-bang (on/off) controller with fixed setpoint |
| 5 | Manual | Operator-driven manual control with no automated loop |
| 6 | Other | Controller type not covered by the other categories |

<span id="dataacquisitionsystemkind"></span>

## DataAcquisitionSystemKind

Controlled vocabulary for categories of Data Acquisition Systems


| DataAcquisitionSystemKind_ID | Name | Description |
|-------|-------|-------|
| 1 | SCADA | Supervisory Control and Data Acquisition system. |
| 2 | PLC | Programmable Logic Controller. |
| 3 | Field monitoring station | Deployable measurement station capable of hosting multiple devices and recording their data streams. |
| 4 | IoT Gateway | Internet-of-Things gateway aggregating sensor streams. |
| 5 | Manual entry | Data entered manually by an operator (spreadsheet, form). |
| 6 | Other | System type not covered by the other categories. |

<span id="dataprovenancekind"></span>

## DataProvenanceKind

Controlled vocabulary describing how a measurement was produced (Sensor, Laboratory, Manual Entry, Model Output, External Source, Forecast)


| DataProvenanceKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Sensor | Value acquired directly from an instrument or sensor in the field |
| 2 | Laboratory | Value determined by laboratory chemical or physical analysis |
| 3 | Controller Output | Value generated by a control algorithm. |
| 4 | Model Output | Value generated by a simulation, model, or prediction algorithm not involved in control. |
| 5 | External Source | Value imported from an external dataset or third-party system |
| 6 | Forecast | Future-dated value produced by a forecasting model |
| 7 | Derived | Value produced by applying a data-processing algorithm to one or more existing channels. |

<span id="equipmentkind"></span>

## EquipmentKind

Controlled vocabulary for categories of equipment models


| EquipmentKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Online sensor | Device measuring in place and emitting a continuous signal. |
| 2 | Offline analyzer | Instrument analyzing samples brought to it, in the field or in a laboratory. |
| 3 | Sampler | Device collecting physical samples for later analysis. |
| 4 | Other | Equipment type not covered by the other categories. |

<span id="eventkind"></span>

## EventKind

Controlled vocabulary classifying the kind of operational event (Calibration, Cleaning, PowerOutage, ControllerCrash, …). Generalises the former EquipmentEventKind to cover all targets in the exclusive-arc Event table.


| EventKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Calibration | Adjustment of sensor output to match a known reference standard |
| 2 | Cleaning | Physical cleaning or flushing of a sensor or sampling point to restore signal quality |
| 3 | Repair | Corrective action performed following a recorded failure |
| 4 | PartReplacement | Replacement of a sub-component (membrane, electrode, probe tip) without swapping the full unit |
| 5 | Replacement | Full swap of a sensor or equipment unit |
| 6 | SoftwareUpdate | Update to embedded firmware, driver, or control software of a device |
| 7 | Validation | Comparison of a sensor's output against a reference value (a standard, a grab sample or a reference meter), with or without recorded acceptance criteria; nothing is adjusted |
| 8 | Verification | Functional check of an instrument under controlled conditions (bench test, simulated or injected signal) against its specification, not against a process reference |
| 9 | VisualInspection | Non-destructive observation of equipment condition without intervention |
| 10 | Commissioning | Formal activation of equipment or a system node into operational service |
| 11 | Decommissioning | Formal retirement of equipment or a system node from operational service |
| 12 | OutOfService | Planned or unplanned removal from service (shutdown, isolation) without full decommissioning |
| 13 | PowerOutage | Loss of electrical power affecting a device, interface, or site |
| 14 | ControllerCrash | Unplanned software or hardware fault causing a controller or DAS to stop functioning |
| 15 | OperationalChange | Any deliberate change in operational configuration, set-point, or procedure not covered by a more specific kind |
| 16 | WeatherEvent | Rainfall, snowmelt or other weather affecting the plant's inflow or operation |
| 17 | Failure | Unplanned loss of function of a device, interface or system node |

<span id="operationkind"></span>

## OperationKind

Controlled vocabulary of data-transformation operations. It serves two roles: (1) it classifies a ProcessingStep — each step performs exactly one OperationKind; and (2) the accumulated set of OperationKinds applied across a Channel's full lineage forms that Channel's ChannelTrait set. Replaces the retired processing-kind lookup (ADR 0005). IDs are stable and referenced by application code.


| OperationKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Unprocessed | No operations applied — used for the raw channel trait only |
| 2 | OutlierRemoval | Spikes and statistical outliers removed or flagged |
| 3 | DriftCorrection | Sensor drift or baseline shift corrected |
| 4 | FaultRemoval | Instrument faults and implausible values removed |
| 5 | Smoothing | Noise reduced by a smoothing or averaging algorithm |
| 6 | Interpolation | Missing values filled from observations bracketing the gap on both sides |
| 7 | Reconstruction | Values generated where no bracketing observation existed — from a model, a correlated channel or a seasonal profile |
| 8 | AdjustmentReversal | Adjustments made at calibration undone, restoring the signal as it would have read without them |

<span id="parameter"></span>

## Parameter

Stores the different water quality or quantity parameters that are measured (e.g., pH, TSS, N-components)


| Parameter_ID | Parameter | Description | ENVO_IRI | ValueKind_ID | QUDT_QuantityKind_IRI |
|-------|-------|-------|-------|-------|-------|
| 1 | TSS concentration | Total suspended solids | http://purl.obolibrary.org/obo/ENVO_01001502 | 1 | http://qudt.org/vocab/quantitykind/MassConcentration |
| 2 | COD concentration | Chemical oxygen demand | http://purl.obolibrary.org/obo/ENVO_01000632 | 1 | http://qudt.org/vocab/quantitykind/MassConcentration |
| 3 | pH | Hydrogen ion concentration | http://purl.obolibrary.org/obo/ENVO_09200019 | 1 | http://qudt.org/vocab/quantitykind/PH |
| 4 | Temperature | Water temperature | http://purl.obolibrary.org/obo/ENVO_01001501 | 1 | http://qudt.org/vocab/quantitykind/Temperature |
| 5 | Conductivity | Electrical conductivity | http://purl.obolibrary.org/obo/ENVO_09200010 | 1 | http://qudt.org/vocab/quantitykind/ElectricConductivity |
| 6 | Sensor Status | Per-channel operational status code | - | 1 | - |
| 7 | Device Status | Overall equipment health status code | - | 1 | - |
| 8 | Dissolved oxygen concentration | Dissolved oxygen concentration in water | http://purl.obolibrary.org/obo/ENVO_01001111 | 1 | http://qudt.org/vocab/quantitykind/MassConcentration |
| 9 | Turbidity | Water turbidity measured by nephelometry | http://purl.obolibrary.org/obo/ENVO_01001573 | 1 | http://qudt.org/vocab/quantitykind/Turbidity |
| 10 | Absorbance spectrum | UV-Vis spectral absorbance (per-wavelength vector, unit AU) | - | 2 | - |
| 11 | Ammonium-N concentration | Ammonium nitrogen concentration (NH4-N) | http://purl.obolibrary.org/obo/CHEBI_49786 | 1 | http://qudt.org/vocab/quantitykind/MassConcentration |
| 12 | Nitrate-N concentration | Nitrate nitrogen concentration as NO3-N equivalent | http://purl.obolibrary.org/obo/CHEBI_17632 | 1 | http://qudt.org/vocab/quantitykind/MassConcentration |
| 13 | COD filtered concentration | Filtered COD (CODf) — soluble fraction of chemical oxygen demand | - | 1 | http://qudt.org/vocab/quantitykind/MassConcentration |
| 14 | Flow | Volumetric flow rate | http://purl.obolibrary.org/obo/ENVO_01001020 | 1 | http://qudt.org/vocab/quantitykind/VolumeFlowRate |
| 15 | Level | Water level / depth | - | 1 | http://qudt.org/vocab/quantitykind/Length |
| 16 | floc_morphology | Activated sludge floc morphology image from inline microscope | - | 4 | - |
| 17 | Potassium concentration | Potassium concentration (K) | - | 1 | http://qudt.org/vocab/quantitykind/MassConcentration |
| 18 | Light Absorbance | Scalar light absorbance measurement | - | 1 | http://qudt.org/vocab/quantitykind/Absorbance |
| 19 | Nitrite-N concentration | Nitrite nitrogen concentration (NO2-N) | - | 1 | http://qudt.org/vocab/quantitykind/MassConcentration |
| 20 | NOx-N concentration | Total oxidized nitrogen (NO3-N + NO2-N) | - | 1 | http://qudt.org/vocab/quantitykind/MassConcentration |
| 21 | Air flow | Volumetric air/gas flow rate | - | 1 | http://qudt.org/vocab/quantitykind/VolumeFlowRate |
| 22 | Valve position | Control valve analog output position (0-100%) | - | 1 | - |
| 23 | TSS mass fraction | Fraction of total suspended-solids mass in a settling-velocity class (ViCAs distribution, vector over m/h axis) | - | 2 | http://qudt.org/vocab/quantitykind/DimensionlessRatio |
| 24 | Fluorescence | Fluorescence excitation-emission matrix (EEM) intensity, matrix over excitation-nm x emission-nm axes | - | 3 | - |

<span id="personrole"></span>

## PersonRole

Controlled vocabulary of person roles within an organization or project (MSc, Postdoc, Intern, PhD, Professor, Research Professional, Technician, Administrator, Guest).


| PersonRole_ID | Name | Description |
|-------|-------|-------|
| 1 | MSc | Master of Science student |
| 2 | Postdoc | Postdoctoral researcher |
| 3 | Intern | Student or visiting intern |
| 4 | PhD | Doctoral student or PhD candidate |
| 5 | Professor | Faculty professor or principal investigator |
| 6 | Research Professional | Research associate or research professional |
| 7 | Technician | Laboratory or field technician |
| 8 | Administrator | Administrative or facility staff member |
| 9 | Guest | External guest or visiting collaborator |

<span id="procedurekind"></span>

## ProcedureKind

Controlled vocabulary classifying the type of a Procedure (Calibration Protocol, SOP, etc.)


| ProcedureKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Maintenance and Cleaning Protocol | Procedures for routine maintenance, cleaning, and upkeep of equipment |
| 2 | Calibration Protocol | Step-by-step instructions for calibrating instruments or sensors |
| 3 | Validation Protocol | Procedures for validating measurements, methods, or models |
| 4 | Laboratory Method Protocol | Standardised laboratory analytical methods (e.g. ISO, ASTM, APHA) |
| 5 | Software Manual | User or operational manuals for software tools used in data acquisition or processing |
| 6 | Reference value certification | How the value of a reference standard was established, as stated on its certificate of analysis |

<span id="procedures"></span>

## Procedures

Stores details for different measurement procedures (e.g., calibration, validation, standard operating procedures, ISO methods)


| Procedure_ID | ProcedureName | ProcedureKind_ID | Description | ProcedureLocation |
|-------|-------|-------|-------|-------|
| 1 | Grab sampling | - | Manual grab sample collected at water surface | /procedures/grab_sampling.pdf |
| 2 | 24h composite | - | Time-weighted 24-hour composite sample via autosampler | /procedures/composite_24h.pdf |
| 3 | Online continuous | - | Continuous in-situ measurement with data logging | /procedures/online_continuous.pdf |
| 4 | Manufacturer certificate | 6 | Value certified by the manufacturer of a reference standard, as printed on its certificate of analysis | - |

<span id="processunitkind"></span>

## ProcessUnitKind

Controlled vocabulary naming what a process unit is. Terms record design intent — the configuration a unit was built and is normally run in — not its state on any given day. A tank designed to be aerated stays an aerated activated sludge reactor on the days its blowers are off; the aeration that was actually happening is answered by the dissolved-oxygen channel in the tank, or by an Event of kind OperationalChange. Category groups the terms by what a node is for: Structural nodes organise the site hierarchy, Treatment nodes act on a stream, Conveyance nodes move or regulate flow. Generic and specific terms therefore coexist without competing — a Basin is a vessel, a Clarifier is a device, and they answer different questions about the same object.


| ProcessUnitKind_ID | Name | Category | Description |
|-------|-------|-------|-------|
| 1 | Area | Structural | Broad spatial zone grouping other units (e.g. biological treatment area) |
| 2 | Zone | Structural | Defined functional sub-zone within a process area |
| 3 | Tank | Structural | Generic enclosed vessel — prefer a Treatment term where one describes what the tank is for |
| 9 | Basin | Structural | Generic open or partially open containment structure — prefer a Treatment term where one applies |
| 12 | Train | Structural | One parallel process line through a plant, grouping the units that treat a shared share of the flow |
| 13 | Storage tank | Structural | Vessel holding liquid for later use or discharge, with no treatment intended |
| 14 | Equalization basin | Structural | Basin buffering flow or load variation so downstream units see a steadier feed |
| 4 | Reactor | Treatment | Generic vessel for controlled biological or chemical reaction — prefer a specific reactor term where one applies |
| 8 | Clarifier | Treatment | Gravity settling vessel separating solids from liquid. Whether it is primary or secondary is recorded as the unit's treatment stage, not as its kind |
| 15 | Aerated activated sludge reactor | Treatment | Activated sludge reactor designed to be aerated, holding a suspended culture in contact with oxygen. Design intent — the oxygen actually present is a measurement |
| 16 | Anoxic activated sludge reactor | Treatment | Activated sludge reactor designed to run without aeration on nitrate as electron acceptor, typically for denitrification |
| 17 | Anaerobic activated sludge reactor | Treatment | Activated sludge reactor designed to run free of both oxygen and nitrate, typically for biological phosphorus release |
| 18 | Sequencing batch reactor | Treatment | Single vessel cycling fill, react, settle and decant in time rather than separating them in space |
| 19 | Membrane bioreactor | Treatment | Activated sludge reactor whose biomass is retained by a membrane instead of by a settling stage |
| 20 | Digester | Treatment | Vessel stabilising sludge by microbial degradation of its biodegradable organic content, anaerobically producing biogas or aerobically consuming oxygen |
| 21 | Thermal hydrolysis unit | Treatment | Unit conditioning sludge under heat and pressure to improve its digestibility and dewaterability (e.g. a Cambi installation) |
| 22 | Screen | Treatment | Bar rack or perforated surface retaining solids too large to pass, cleared by raking or brushing |
| 23 | Grit chamber | Treatment | Chamber settling dense inorganic particles at a controlled velocity that keeps lighter organic solids in suspension |
| 24 | Dissolved-air flotation unit | Treatment | Unit separating solids by attaching fine air bubbles so they rise and are skimmed off |
| 25 | Membrane module | Treatment | Unit separating a feed into permeate and retentate across a semi-permeable barrier |
| 26 | UV reactor | Treatment | Unit inactivating pathogens by exposing a stream to ultraviolet irradiation at a design dose |
| 27 | Contact basin | Treatment | Basin holding a stream in contact with a dosed disinfectant for a design detention time |
| 28 | Thickener | Treatment | Unit concentrating sludge solids ahead of digestion or dewatering |
| 29 | Dewatering unit | Treatment | Unit removing water from sludge mechanically (centrifuge, belt or filter press, screw press) |
| 5 | Pipe | Conveyance | Conduit transporting liquid between process units |
| 6 | Pump | Conveyance | Mechanical device for moving liquid |
| 7 | Valve | Conveyance | Flow control device regulating liquid passage |
| 10 | Blower | Conveyance | Mechanical device for supplying air or gas |
| 30 | Weir | Conveyance | Overflow structure setting a level or measuring a flow |
| 31 | Splitter box | Conveyance | Structure dividing one flow between two or more downstream units |
| 11 | Other | - | Process unit kind not covered by the standard vocabulary |

<span id="qualitycode"></span>

## QualityCode

Controlled dictionary of quality flags for measurements. IsUsable indicates whether the value should be included in downstream analysis.


| QualityCode_ID | Name | Description | IsUsable |
|-------|-------|-------|-------|
| 1 | Accepted | Measurement meets quality criteria and is fit for use | True |
| 2 | Suspect | Measurement may be unreliable; flagged for manual review | True |
| 3 | Rejected | Measurement is invalid and must not be used | False |
| 4 | BelowLoD | Result is below the method's limit of detection | False |
| 5 | AboveLoQ | Result exceeds the limit of quantification (instrument saturated) | False |
| 6 | Outlier | Statistical outlier; not automatically invalid but requires review | True |

<span id="reviewstatus"></span>

## ReviewStatus

Controlled dictionary of the institutional review/approval state of a single lab measurement. Point-level, parallel to QualityCode: it records whether a designated reviewer has approved or rejected an individual LabAnalysis point, not a series-level property. The lab workflow is single-round, single-reviewer; corrections are recorded as a new replicate, and AuditLog captures amendment history.


| ReviewStatus_ID | Name | Description |
|-------|-------|-------|
| 1 | Pending | Measurement recorded but not yet reviewed/approved |
| 2 | Approved | Measurement reviewed and approved by a designated reviewer |
| 3 | Rejected | Measurement reviewed and rejected |

<span id="samplecollectionkind"></span>

## SampleCollectionKind

Controlled vocabulary describing how a sample was collected. Referenced by Sample.SampleCollectionKind_ID.


| SampleCollectionKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Grab | Single instantaneous sample collected at one point in time |
| 2 | Composite24h | Flow- or time-proportional composite over a 24-hour period |
| 3 | Composite8h | Flow- or time-proportional composite over an 8-hour period |
| 4 | Passive | Passive sampler deployed over an extended exposure period |
| 5 | Other | Collection kind not covered by the standard vocabulary |
| 6 | In situ | Measured in place by an instrument at the sampling point; the measured medium is not taken away |

<span id="samplekind"></span>

## SampleKind

Controlled vocabulary describing the nature of a physical sample. Referenced by Sample.SampleKind_ID.


| SampleKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Field | Sample collected from a real-world site or process |
| 2 | Synthetic | Laboratory-prepared sample with known composition |
| 3 | Master Standard | Reference standard used to prepare derived standards |
| 4 | Derived Standard | Dilution or aliquot derived from a master standard |
| 5 | Blank | Blank sample used to detect contamination or baseline |

<span id="samplekindsamplingpoint"></span>

## SampleKindSamplingPoint

Which kinds of sample may have a sampling point and which may not. A row allows a sample of that kind to have (HasSamplingPoint 1) or not have (HasSamplingPoint 0) a sampling point; Sample is checked against it through a composite foreign key. A kind with a single row of 1 needs a sampling point (Field). A kind with only 0 never has one. A kind with both rows may or may not. Adding a kind of sample only needs rows here.


| SampleKind_ID | HasSamplingPoint |
|-------|-------|
| 1 | 1 |
| 2 | 0 |
| 3 | 0 |
| 4 | 0 |
| 5 | 0 |
| 5 | 1 |

<span id="samplematerialkind"></span>

## SampleMaterialKind

Controlled vocabulary describing the physical matrix (material) of a sample, independent of its analytical role (see SampleKind). Referenced by Sample.SampleMaterialKind_ID. Seeded with common wastewater-treatment-plant matrices; extend via the CRUD UI as needed.


| SampleMaterialKind_ID | Name | Description |
|-------|-------|-------|
| 1 | grit | Sand, gravel, and heavy inert solids removed at the headworks |
| 2 | domestic wastewater | Sanitary sewage of primarily domestic origin |
| 3 | combined wastewater | Mixed sanitary and stormwater flow from a combined sewer |
| 4 | stormwater | Runoff collected from rainfall or snowmelt |
| 5 | preliminary effluent | Flow after preliminary treatment (screening, grit removal) |
| 6 | primary effluent | Clarified flow leaving primary settling |
| 7 | secondary effluent | Clarified flow leaving secondary (biological) treatment |
| 8 | tertiary effluent | Flow leaving tertiary/advanced treatment or final polishing |
| 9 | mixed liquor | Aerated mixture of wastewater and activated sludge in the bioreactor |
| 10 | settled activated sludge | Settled biomass returned or wasted from clarifiers (RAS/WAS) |
| 11 | floating activated sludge | Poorly-settling (bulking) flocs floating at the surface of basins or clarifiers |
| 12 | sludge blanket | Settled sludge layer at the bottom of a clarifier or thickener |
| 13 | scum/foam | Floating scum or biological foam skimmed from tank surfaces |
| 14 | digester sludge | Sludge inside an anaerobic or aerobic digester |
| 15 | digestate | Combined liquid/solid output of a digestion process |
| 16 | digested sludge | Stabilised sludge withdrawn after digestion |
| 17 | dewatered sludge | Sludge cake after mechanical dewatering |
| 18 | dried sludge | Thermally or air-dried sludge solids |
| 19 | concentrate | Reject/retentate stream from a membrane process |
| 20 | permeate | Filtered stream passing through a membrane |
| 21 | tap water | Potable water from the distribution network |
| 22 | demineralized water | Water with dissolved minerals removed |
| 23 | deionized water | Water with ions removed by ion exchange |
| 24 | nanofiltered water | Water treated by nanofiltration |
| 25 | ultrafiltered water | Water treated by ultrafiltration |

<span id="sitekind"></span>

## SiteKind

Controlled vocabulary of site kinds (e.g. Wastewater Treatment Plant, River, Pilot Plant)


| SiteKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Municipal Wastewater Treatment Plant | Municipal or industrial facility treating wastewater before discharge |
| 2 | Combined Sewer Overflow | Point where combined sewer system discharges during high-flow events |
| 3 | River / Stream | Natural flowing surface water body |
| 4 | Lake / Reservoir | Natural or artificial standing body of water |
| 5 | Groundwater / Well | Subsurface water source accessed via a well or borehole |
| 6 | Drinking Water Distribution Network Access Point | Monitoring point within a potable water distribution network |
| 7 | Canal | Artificial waterway for water transport or drainage |
| 8 | Wastewater Pumping Station | Facility that pumps wastewater through the collection network |
| 9 | Combined Drainage Network Access Point | Monitoring point within a combined stormwater and wastewater network |
| 10 | Rainwater Drainage Network Access Point | Monitoring point within a stormwater-only drainage network |
| 11 | Wastewater Drainage Network Access Point | Monitoring point within a sanitary sewer network |
| 12 | Experimental Wastewater Treatment Plant | Small-scale experimental treatment or process facility |
| 13 | Other | Site kind not covered by the standard vocabulary |

<span id="streamkind"></span>

## StreamKind

Controlled vocabulary discriminating the subtype of a Stream: a sensor measurement stream (Channel) or a laboratory measurement stream (AnalysisSeries). Used as the StreamKind_ID discriminator on Stream to enable fast "sensor vs lab" filtering without joining the subtype tables.


| StreamKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Sensor | A sensor measurement stream (Channel subtype of Stream) |
| 2 | Lab | A laboratory measurement stream (AnalysisSeries subtype of Stream) |

<span id="treatmentstage"></span>

## TreatmentStage

Controlled vocabulary naming where in a treatment train a process unit sits. A stage is a role the unit holds relative to one plant's sequence, not a property of the equipment: the same clarifier is primary in one plant and secondary in another, which is why "primary clarifier" is recorded as the Clarifier kind plus a Primary stage rather than as two separate kinds.


| TreatmentStage_ID | Name | SortOrder | Description |
|-------|-------|-------|-------|
| 1 | Preliminary | 1 | Removes the gross solids, rags and grit that would damage or foul the units downstream |
| 2 | Primary | 2 | Removes settleable and floatable material from a raw stream by physical means, ahead of any biological step |
| 3 | Secondary | 3 | Removes dissolved and colloidal organic matter biologically, together with the separation of the biomass this produces |
| 4 | Tertiary | 4 | Polishes a secondary effluent — residual solids, nutrients, micropollutants or pathogens — beyond what the secondary stage achieves |
| 5 | Sludge line | 5 | Treats the solids drawn off the water line rather than the water itself |

<span id="unit"></span>

## Unit

Stores the SI units of measurement (or other relevant units) corresponding to the parameters (e.g., mg/L, g/L, s)


| Unit_ID | Unit | QUDT_IRI | UnitVector | SI_Multiplier | SI_Offset |
|-------|-------|-------|-------|-------|-------|
| 1 | mg/L | https://qudt.org/vocab/unit/MilliGM-PER-L | 0,1,-3,0,0,0,0 | 0.001 | - |
| 2 | NTU | https://qudt.org/vocab/unit/NTU | 0,0,0,0,0,0,0 | - | - |
| 3 | pH units | https://qudt.org/vocab/unit/PH | 0,0,0,0,0,0,0 | - | - |
| 4 | °C | https://qudt.org/vocab/unit/DEG_C | 0,0,0,0,1,0,0 | 1.0 | 273.15 |
| 5 | mS/cm | https://qudt.org/vocab/unit/MilliS-PER-CentiM | -3,-1,3,2,0,0,0 | 0.1 | - |
| 6 | nm | https://qudt.org/vocab/unit/NanoM | 1,0,0,0,0,0,0 | 1e-09 | - |
| 7 | µm | https://qudt.org/vocab/unit/MicroM | 1,0,0,0,0,0,0 | 1e-06 | - |
| 8 | m/s | https://qudt.org/vocab/unit/M-PER-SEC | 1,0,-1,0,0,0,0 | 1.0 | - |
| 9 | Status Code | - | - | - | - |
| 10 | AU | https://qudt.org/vocab/unit/ABSORBANCE_UNIT | 0,0,0,0,0,0,0 | - | - |
| 11 | - | https://qudt.org/vocab/unit/UNITLESS | 0,0,0,0,0,0,0 | 1.0 | - |
| 12 | m³/h | https://qudt.org/vocab/unit/M3-PER-HR | 3,0,-1,0,0,0,0 | 0.000277778 | - |
| 13 | m | https://qudt.org/vocab/unit/M | 1,0,0,0,0,0,0 | 1.0 | - |
| 14 | Nm³/h | - | 3,0,-1,0,0,0,0 | 0.000277778 | - |
| 15 | % | https://qudt.org/vocab/unit/PERCENT | 0,0,0,0,0,0,0 | 0.01 | - |
| 16 | m/h | https://qudt.org/vocab/unit/M-PER-HR | 1,0,-1,0,0,0,0 | 0.000277778 | - |
| 17 | RU | - | - | - | - |

<span id="valuekind"></span>

## ValueKind

Controlled vocabulary defining the shape of stored measurement values (Scalar, Vector, Matrix, Image)


| ValueKind_ID | Name | Description |
|-------|-------|-------|
| 1 | Scalar | A single numeric measurement value (e.g. temperature, concentration) |
| 2 | Vector | An ordered sequence of numeric values (e.g. particle size distribution) |
| 3 | Matrix | A two-dimensional array of values (e.g. excitation-emission matrix) |
| 4 | Image | A raster image stored as a binary file |