"""
ProtocolShield Clinical Data Standards Interoperability Exporters (P3-1).

Generates standards-aligned exports from a digitized ClinicalTrialProtocol:
- CDISC USDM v3-aligned JSON representation (Study, StudyVersion, StudyDesign,
  Encounters/Activities, EligibilityCriterion items)
- HL7 FHIR R4 Bundle JSON (ResearchStudy + Group eligibility characteristic resource)
- CDISC ODM v1.3/v2-aligned XML (Study, GlobalVariables, MetaDataVersion,
  StudyEventDef, ItemDef) using safe xml.etree.ElementTree serialization.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET  # nosec B405 - used strictly for XML generation/serialization, never parsing
from datetime import datetime, timezone
from typing import Any

from app.models.protocol import ClinicalTrialProtocol


def export_cdisc_usdm(protocol: ClinicalTrialProtocol) -> dict[str, Any]:
    """Exports protocol metadata, Schedule of Assessments, and eligibility criteria as CDISC USDM-aligned JSON."""
    now_iso = datetime.now(timezone.utc).isoformat()
    encounters = []
    activities = []

    for v in protocol.visits:
        enc_activity_ids: list[str] = []
        for idx, p in enumerate(v.procedures, start=1):
            act_id = f"{v.visit_id}-ACT-{idx:02d}"
            enc_activity_ids.append(act_id)
            activities.append(
                {
                    "id": act_id,
                    "name": p.name,
                    "instanceType": "Activity",
                    "description": f"Category={p.category.value}; Duration={p.estimated_duration_minutes}min; Fasting={p.fasting_required}",
                    "definedProcedures": [
                        {
                            "name": p.name,
                            "procedureType": p.category.value,
                            "invasivenessWeight": p.invasiveness_weight,
                            "estimatedDurationMinutes": p.estimated_duration_minutes,
                            "fastingRequired": p.fasting_required,
                            "sedationOrRecoveryRequired": p.sedation_or_recovery_required,
                        }
                    ],
                }
            )
        encounters.append(
            {
                "id": v.visit_id,
                "name": v.visit_name,
                "instanceType": "Encounter",
                "scheduledWeek": v.week_number,
                "isMandatory": v.is_mandatory,
                "inpatientStay": v.inpatient_stay,
                "activityIds": enc_activity_ids,
            }
        )

    criteria_items = []
    for c in protocol.eligibility.criteria:
        criteria_items.append(
            {
                "id": c.criterion_id,
                "instanceType": "EligibilityCriterion",
                "category": {"decode": c.criterion_type},
                "text": c.description,
                "clinicalParameter": c.clinical_parameter,
                "comparator": c.comparator,
                "threshold": c.threshold,
                "unit": c.unit,
                "reviewStatus": c.review_status,
                "sourceType": c.source_type,
            }
        )

    return {
        "usdmVersion": "3.0.0",
        "exportedAt": now_iso,
        "systemName": "ProtocolShield",
        "study": {
            "id": protocol.protocol_id,
            "name": protocol.title,
            "instanceType": "Study",
            "documentedBy": [
                {
                    "id": protocol.protocol_id,
                    "nctId": protocol.nct_id,
                    "extractionStatus": protocol.extraction_status,
                }
            ],
            "versions": [
                {
                    "id": f"{protocol.protocol_id}-V1",
                    "versionIdentifier": "1.0",
                    "instanceType": "StudyVersion",
                    "studyPhase": {"decode": protocol.phase},
                    "indication": protocol.indication,
                    "studyDurationWeeks": protocol.study_duration_weeks,
                    "studyDesigns": [
                        {
                            "id": f"{protocol.protocol_id}-DESIGN-1",
                            "instanceType": "InterventionalStudyDesign",
                            "targetEnrollment": protocol.target_enrollment,
                            "encounters": encounters,
                            "activities": activities,
                            "eligibilityCriteria": criteria_items,
                            "structuredFilters": dict(protocol.eligibility.structured_filters or {}),
                        }
                    ],
                }
            ],
        },
    }


def export_fhir_r4_bundle(protocol: ClinicalTrialProtocol) -> dict[str, Any]:
    """Exports a FHIR R4 collection Bundle containing ResearchStudy and eligibility Group resources."""
    group_id = f"{protocol.protocol_id}-eligibility"
    characteristics = []
    for k, v in (protocol.eligibility.structured_filters or {}).items():
        if v is None:
            continue
        characteristics.append(
            {
                "code": {"text": k},
                "valueCodeableConcept": {"text": str(v)},
                "exclude": k.startswith("exclude_"),
            }
        )

    return {
        "resourceType": "Bundle",
        "id": f"{protocol.protocol_id}-fhir-bundle",
        "type": "collection",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "entry": [
            {
                "fullUrl": f"urn:protocolshield:ResearchStudy:{protocol.protocol_id}",
                "resource": {
                    "resourceType": "ResearchStudy",
                    "id": protocol.protocol_id,
                    "status": "in-review",
                    "title": protocol.title,
                    "phase": {"text": protocol.phase},
                    "condition": [{"text": protocol.indication}],
                    "enrollment": [{"reference": f"Group/{group_id}"}],
                    "identifier": (
                        [{"system": "https://clinicaltrials.gov", "value": protocol.nct_id}]
                        if protocol.nct_id
                        else []
                    ),
                    "description": (
                        f"Exported from ProtocolShield (extraction_status={protocol.extraction_status}, "
                        f"visits={len(protocol.visits)}, criteria={len(protocol.eligibility.criteria)})."
                    ),
                },
            },
            {
                "fullUrl": f"urn:protocolshield:Group:{group_id}",
                "resource": {
                    "resourceType": "Group",
                    "id": group_id,
                    "type": "person",
                    "actual": False,
                    "name": f"Eligibility Cohort — {protocol.protocol_id}",
                    "characteristic": characteristics,
                },
            },
        ],
    }


def export_cdisc_odm_xml(protocol: ClinicalTrialProtocol) -> str:
    """Exports protocol structure safely as CDISC ODM-aligned XML via ElementTree (injection-safe)."""
    ns = "http://www.cdisc.org/ns/odm/v1.3"
    odm = ET.Element(
        "ODM",
        attrib={
            "xmlns": ns,
            "ODMVersion": "1.3.2",
            "FileType": "Snapshot",
            "FileOID": f"PS-{protocol.protocol_id}",
            "CreationDateTime": datetime.now(timezone.utc).isoformat(),
            "SourceSystem": "ProtocolShield",
        },
    )
    study = ET.SubElement(odm, "Study", attrib={"OID": protocol.protocol_id})
    gv = ET.SubElement(study, "GlobalVariables")
    ET.SubElement(gv, "StudyName").text = protocol.title
    ET.SubElement(gv, "StudyDescription").text = f"{protocol.phase} — {protocol.indication}"
    ET.SubElement(gv, "ProtocolName").text = protocol.protocol_id

    mdv = ET.SubElement(study, "MetaDataVersion", attrib={"OID": f"{protocol.protocol_id}-MDV1", "Name": "v1.0"})
    proto_el = ET.SubElement(mdv, "Protocol")
    for v in protocol.visits:
        ET.SubElement(
            proto_el,
            "StudyEventRef",
            attrib={"StudyEventOID": v.visit_id, "Mandatory": "Yes" if v.is_mandatory else "No"},
        )
    for v in protocol.visits:
        ev = ET.SubElement(
            mdv,
            "StudyEventDef",
            attrib={"OID": v.visit_id, "Name": v.visit_name, "Repeating": "No", "Type": "Scheduled"},
        )
        for idx, p in enumerate(v.procedures, start=1):
            ET.SubElement(ev, "FormRef", attrib={"FormOID": f"{v.visit_id}-P{idx:02d}", "Mandatory": "Yes"})
    for v in protocol.visits:
        for idx, p in enumerate(v.procedures, start=1):
            f_oid = f"{v.visit_id}-P{idx:02d}"
            f_def = ET.SubElement(mdv, "FormDef", attrib={"OID": f_oid, "Name": p.name, "Repeating": "No"})
            q_el = ET.SubElement(f_def, "Description")
            ET.SubElement(q_el, "TranslatedText").text = (
                f"Duration: {p.estimated_duration_minutes} min; Category: {p.category.value}; "
                f"Fasting: {p.fasting_required}"
            )

    ET.indent(odm, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(odm, encoding="unicode")
