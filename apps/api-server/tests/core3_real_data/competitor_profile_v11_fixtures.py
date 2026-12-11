"""Synthetic records for competitor profile V1.1 integration tests."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from app.services.core3_real_data.analyst import competitor_profile_v1_1_schemas as s
from app.services.core3_real_data.analyst.competitor_profile_schemas import (
    GateResult,
    RelationAssessment as LegacyRelationAssessment,
)
from app.services.core3_real_data.analyst.competitor_profile_v1_1_gate_evaluation import CandidateScopeClassifier
from app.services.core3_real_data.analyst.competitor_profile_v1_1_pair_analysis import pair_analysis_assembly_expected_hash
from app.services.core3_real_data.analyst.competitor_profile_v1_1_schemas import ALL_RELATION_CODES
from app.services.core3_real_data.hash_utils import stable_hash


def _scope(source, *, candidate_snapshot=None, manifest=None, token=None):
    candidate = candidate_snapshot or source.candidate_snapshot
    return CandidateScopeClassifier().classify(
        target_snapshot=source.target_snapshot,
        candidate_snapshot=candidate,
        authoritative_manifest_sku_codes=(
            manifest
            if manifest is not None
            else [
                source.target_snapshot.identity_market.sku_code,
                candidate.identity_market.sku_code,
            ]
        ),
        candidate_identity_token=token,
    )


def _rehash_assembly(assembly):
    pending = assembly.model_copy(update={"result_hash": "pending-rehash"})
    return pending.model_copy(
        update={"result_hash": pair_analysis_assembly_expected_hash(pending)}
    )


def _legacy_relations(
    assembly,
    *,
    status: str = "passed",
    gate_passed: bool | None = True,
) -> list[LegacyRelationAssessment]:
    rows = []
    for code in ALL_RELATION_CODES:
        gate = GateResult(
            gate_code=f"{code}_fixture_gate",
            required=True,
            known=gate_passed is not None,
            passed=gate_passed,
            reason_code=f"{code}_fixture_gate_result",
            evidence_refs=assembly.evidence_refs,
        )
        driving = status in {"passed", "limited"}
        rows.append(
            LegacyRelationAssessment(
                relation_code=code,
                status=status,
                confidence_level="medium" if driving else "unknown",
                gate_results=[gate],
                supporting_evidence_families=[],
                business_effect={},
                eligible_question_codes=(
                    ["key_competitor_selection"] if driving else []
                ),
                reason_codes=(
                    []
                    if driving
                    else [
                        "upstream_evidence_requires_review"
                        if status == "review_required"
                        else f"{code}_{status}"
                    ]
                ),
                evidence_refs=assembly.evidence_refs,
                limitations=(
                    ["legacy_relation_directional_only"] if status == "limited" else []
                ),
                result_hash=stable_hash(
                    {
                        "relation_code": code,
                        "status": status,
                        "gate_passed": gate_passed,
                    },
                    version="g34_legacy_relation_fixture_v1",
                ),
            )
        )
    return rows


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _conclusion(
    *,
    code: str = "supported_result",
    strength: str = "supported",
    direction: str = "target_stronger",
) -> dict:
    if strength == "unknown":
        return {
            "conclusion_code": code,
            "subject": "T1:C1",
            "direction": "unknown",
            "strength": "unknown",
            "limitations": ["missing_required_facts"],
            "audit_summary_cn": "证据不足，保留未知。",
        }
    return {
        "conclusion_code": code,
        "subject": "T1:C1",
        "direction": direction,
        "metrics": [{"metric_code": "support_level", "value": 1}],
        "supporting_fact_refs": ["fact:1"],
        "strength": strength,
        "audit_summary_cn": "由已保存事实支持。",
    }


def _dimension_score(
    weight: str = "0.10",
    raw: str = "0.50",
) -> dict:
    return {
        "configured_weight": weight,
        "raw_score": raw,
        "available_weight": weight,
        "normalized_score": raw,
        "weighted_contribution": str(Decimal(weight) * Decimal(raw)),
    }


def _dimension(code: str) -> dict:
    weight = {
        "battlefield_overlap": "0.25",
        "user_task_overlap": "0.15",
        "target_group_overlap": "0.15",
    }.get(code, "0.10")
    return {
        "dimension_code": code,
        "availability": "available",
        "score": _dimension_score(weight=weight),
        "conclusion_strength": "supported",
        "conclusion": _conclusion(code=f"{code}_supported"),
        "result_hash": f"hash:{code}",
    }


def _dimension_set() -> dict:
    return {
        "battlefield_overlap": _dimension("battlefield_overlap"),
        "user_task_overlap": _dimension("user_task_overlap"),
        "target_group_overlap": _dimension("target_group_overlap"),
        "parameter_comparison": _dimension("parameter_comparison"),
        "claim_comparison": _dimension("claim_comparison"),
        "user_realization_comparison": _dimension("user_realization_comparison"),
        "purchase_reason_comparison": _dimension("purchase_reason_comparison"),
    }


def _purchase_pressure() -> dict:
    return {
        "comparison_allowed": True,
        "target_highest_pressure_level": "medium",
        "candidate_highest_pressure_level": "low",
        "conclusion": _conclusion(code="purchase_pressure"),
        "calculator_method_version": "purchase-pressure-v1",
        "calculator_config_version": "purchase-pressure-config-v1",
        "result_hash": "hash:purchase-pressure",
    }


def _value_anchor() -> dict:
    return {
        "shared_anchors": ["画质"],
        "target_stronger_anchors": ["强光清晰"],
        "purchase_pressure_comparison": _purchase_pressure(),
        "anchor_substitutability_score": "7.5",
        "anchor_substitutability_level": "medium",
        "score": _dimension_score(weight="0.15", raw="0.50"),
        "conclusion_strength": "supported",
        "conclusion": _conclusion(code="value_anchor"),
        "calculator_method_version": "value-anchor-v1",
        "calculator_config_version": "value-anchor-config-v1",
        "result_hash": "hash:value-anchor",
    }


def _replacement_pressure() -> dict:
    return {
        "primary_pressure_type": "same_value_lower_price",
        "auxiliary_pressure_types": ["scale_pressure"],
        "replacement_pressure_score": "5",
        "replacement_pressure_level": "medium",
        "score": _dimension_score(weight="0.10", raw="0.50"),
        "conclusion_strength": "supported",
        "conclusion": _conclusion(
            code="replacement_pressure",
            direction="positive_pressure",
        ),
        "calculator_method_version": "replacement-pressure-v1",
        "calculator_config_version": "replacement-pressure-config-v1",
        "result_hash": "hash:replacement-pressure",
    }


def _market_validation() -> dict:
    return {
        "sales_overlap_snapshot": {
            "method": "weekly_average",
            "window": "2026-01/2026-06",
            "overlap_weeks": ["2026-W01"],
            "target_overall_weekly_volume": "10",
            "candidate_overall_weekly_volume": "12",
            "target_overlap_weekly_volume": "10",
            "candidate_overlap_weekly_volume": "12",
            "volume_gap": "2",
            "volume_ratio": "1.2",
        },
        "target_weighted_price": "100",
        "candidate_weighted_price": "110",
        "price_gap": "10",
        "price_ratio": "1.1",
        "market_validation_strength": "supported",
        "conclusion": _conclusion(code="market_validation"),
        "result_hash": "hash:market-validation",
    }


def _purchase_pool() -> dict:
    return {
        "level": "P1",
        "gate_facts": [
            {
                "gate_code": "category_form",
                "known": True,
                "passed": True,
                "reason_code": "same_category_form",
            }
        ],
        "score": _dimension_score(weight="0.20", raw="0.50"),
        "conclusion": _conclusion(code="purchase_pool"),
        "result_hash": "hash:purchase-pool",
    }


def _score_breakdown(*, sparse: bool = False) -> dict:
    components = []
    for code in s.PRIMARY_SCORE_DIMENSIONS:
        weight = s.PRIMARY_DIMENSION_WEIGHTS[code]
        available = not sparse or code == "purchase_pool"
        components.append(
            {
                "dimension_code": code,
                "availability": "available" if available else "unknown",
                "weight": str(weight),
                "raw_score": "0.5" if available else None,
                "weighted_contribution": str(weight * Decimal("0.5"))
                if available
                else "0",
            }
        )
    available_weight = Decimal("0.20") if sparse else Decimal("1")
    raw_total = Decimal("0.10") if sparse else Decimal("0.50")
    return {
        "components": components,
        "raw_total": str(raw_total),
        "available_weight": str(available_weight),
        "normalized_total": "0.5",
        "coverage": str(available_weight),
        "ranking_score": "0.5",
        "ranking_tiebreakers": [
            "market_validation_strength",
            "available_weight",
            "recall_rank",
            "candidate_sku_code",
        ],
    }


def _pair() -> dict:
    return {
        "project_id": "project-1",
        "category_code": "TV",
        "competitor_profile_version_id": "version-1",
        "release_scope_key": "project-1:TV",
        "target_sku_code": "T1",
        "candidate_sku_code": "C1",
        "target_snapshot_ref": "snapshot:T1",
        "candidate_snapshot_ref": "snapshot:C1",
        "scope_status": "analyzable",
        "recall_sources": ["market_universe"],
        "recall_rank": 1,
        "purchase_pool": _purchase_pool(),
        "dimensions": _dimension_set(),
        "value_anchor_analysis": _value_anchor(),
        "replacement_pressure_analysis": _replacement_pressure(),
        "purchase_pressure_comparison": _purchase_pressure(),
        "market_validation": _market_validation(),
        "comparison_roles": ["direct_competitor"],
        "primary_role": "direct_competitor",
        "score_breakdown": _score_breakdown(),
        "relation_assessments": _relation_assessments(),
        "business_questions": _business_questions(),
        "overall_conclusion_strength": "supported",
        "overall_conclusion": _conclusion(code="overall"),
        "source_lineage": {
            "source_module_versions": {"M12D": "published-v1"},
            "source_result_hashes": {"M12D": "hash:m12d"},
        },
        "audit_summary": {"summary_cn": "竞品对分析完成。"},
        "input_fingerprint": "fingerprint:pair",
        "result_hash": "hash:pair",
    }


def _evidence_ref() -> dict:
    return {
        "module_code": "M12D",
        "profile_version": "published-v1",
        "rule_version": "m12d-rule-v1",
        "taxonomy_version": "taxonomy-v1",
        "record_type": "purchase_reason_anchor",
        "record_id": "record-1",
        "result_hash": "hash:evidence-1",
    }


def _saved_source_fact(*, entity_key: str = "T1") -> dict:
    raw_occurrences = [
        {
            "occurrence_key": "saved.support.fact",
            "raw_value": True,
        }
    ]
    typed_value = {
        "presence": "known",
        "value": True,
        "source_path": "saved.support.fact",
        "evidence_refs": [_evidence_ref()],
    }
    return {
        "fact_id": "fact:1",
        "code": "saved_support_fact",
        "values": [typed_value],
        "evidence_refs": [_evidence_ref()],
        "entity_key": entity_key,
        "source_atom": "M12D",
        "source_path": "saved.support.fact",
        "normalized_target_path": "source_facts[saved.support.fact]",
        "source_occurrences": [
            {
                "occurrence_key": "saved.support.fact",
                "ordinal": 0,
                "raw_value": True,
                "typed_value": typed_value,
            }
        ],
        "occurrence_count": 1,
        "source_value_hash": hashlib.sha256(
            _canonical_bytes(raw_occurrences)
        ).hexdigest(),
    }


def _snapshot(*, sku_code: str = "T1", model_name: str = "65E7Q") -> dict:
    return {
        "competitor_profile_version_id": "version-1",
        "project_id": "project-1",
        "category_code": "TV",
        "release_scope_key": "project-1:TV",
        "snapshot_ref": f"snapshot:{sku_code}",
        "identity_market": {
            "sku_code": sku_code,
            "brand_name": "海信",
            "model_name": model_name,
            "product_category": "TV",
            "screen_size_inch": "65",
        },
        "product_form_facts": {
            "product_category": "TV",
            "screen_size_inch": "65",
        },
        "market_snapshot": {
            "market_window": "2026-01/2026-06",
            "weighted_price": "100",
            "avg_weekly_sales_volume": "10",
        },
        "fact_sections": {},
        "source_facts": [_saved_source_fact(entity_key=sku_code)]
        if sku_code == "T1"
        else [],
        "module_availability": [],
        "input_fingerprint": "fingerprint:snapshot",
        "result_hash": "hash:snapshot",
    }


def _score_policy() -> dict:
    return {
        "components": [
            {"dimension_code": code, "weight": str(weight)}
            for code, weight in s.PRIMARY_DIMENSION_WEIGHTS.items()
        ]
    }


def _relation_assessments() -> list[dict]:
    return [
        {
            "relation_code": relation_code,
            "status": "passed",
            "required_dimensions": list(s.RELATION_REQUIRED_DIMENSIONS[relation_code]),
            "conclusion_strength": "supported",
            "conclusion": _conclusion(code=f"relation_{relation_code}"),
            "input_fingerprint": f"fingerprint:relation:{relation_code}",
            "result_hash": f"hash:relation:{relation_code}",
        }
        for relation_code in s.ALL_RELATION_CODES
    ]


def _business_questions() -> list[dict]:
    return [
        {
            "question_code": question_code,
            "answerable": True,
            "conclusion_strength": "supported",
            "conclusion": _conclusion(code=f"question_{question_code}"),
            "required_dimensions": list(s.QUESTION_REQUIRED_DIMENSIONS[question_code]),
            "alternative_evidence_groups": [
                {
                    "group_code": group_code,
                    "any_of_dimensions": list(dimensions),
                    "satisfied_dimensions": list(dimensions),
                }
                for group_code, dimensions in sorted(
                    s.QUESTION_ALTERNATIVE_EVIDENCE_GROUPS.get(
                        question_code,
                        {},
                    ).items()
                )
            ],
            "result_hash": f"hash:question:{question_code}",
        }
        for question_code in s.ALL_QUESTION_CODES
    ]


def _budget() -> dict:
    return {
        "categories": [
            {
                "category_code": "TV",
                "maximum_candidate_count": 377,
                "maximum_generation_p95_ms": 60_000,
                "maximum_peak_memory_mib": 1_200,
                "maximum_serialized_draft_bytes": 536_870_912,
            },
            {
                "category_code": "AC",
                "maximum_candidate_count": 155,
                "maximum_generation_p95_ms": 30_000,
                "maximum_peak_memory_mib": 600,
                "maximum_serialized_draft_bytes": 268_435_456,
            },
        ]
    }


def _selection() -> dict:
    return {
        "target_sku_code": "T1",
        "candidate_sku_code": "C1",
        "selection_rank": 1,
        "pair_result_hash": "hash:pair",
        "primary_role": "direct_competitor",
        "role_codes": ["direct_competitor"],
        "selection_score": "0.5",
        "selection_available_weight": "1",
        "selection_conclusion_strength": "supported",
        "selection_reason_code": "strongest_saved_pair",
        "selection_reason_cn": "在已保存竞品对中综合关系最强。",
        "result_hash": "hash:selection",
    }


def _summary() -> dict:
    return {
        "target_sku_code": "T1",
        "analysis_candidate_count": 1,
        "legacy_candidate_count": 1,
        "dimension_availability_counts": {"available": 7},
        "conclusion_strength_counts": {"supported": 1},
        "priority_competitors": [_selection()],
        "role_buckets": {"direct_competitor": ["C1"]},
        "input_fingerprint": "fingerprint:summary",
        "result_hash": "hash:summary",
    }


def _dto_payload() -> dict:
    pair = _pair()
    return {
        "profile_version": {
            "competitor_profile_version_id": "version-1",
            "project_id": "project-1",
            "category_code": "TV",
            "product_category": "TV",
            "release_scope_key": "project-1:TV",
            "source_batch_ids": ["batch-1"],
            "market_window": "2026-01/2026-06",
            "analysis_population": "online_market",
            "score_policy": _score_policy(),
            "performance_storage_budget": _budget(),
        },
        "generation_receipt": {
            "source_status": "ready",
            "input_fingerprint": "fingerprint:generation",
            "result_hash": "hash:generation",
        },
        "target_snapshot": _snapshot(),
        "candidate_snapshots": [_snapshot(sku_code="C1", model_name="竞品C1")],
        "sku_summary": _summary(),
        "priority_selections": [_selection()],
        "full_pair_index": [
            {
                "candidate_sku_code": "C1",
                "scope_status": "analyzable",
                "recall_rank": 1,
                "primary_role": "direct_competitor",
                "conclusion_strength": "supported",
                "selected_rank": 1,
                "pair_result_hash": "hash:pair",
            }
        ],
        "pair_analyses": [pair],
        "fact_index": {
            "fact:1": {
                "fact_id": "fact:1",
                "fact_code": "saved_support_fact",
                "evidence_keys": ["evidence:1"],
                "source_path": "saved.support.fact",
            }
        },
        "evidence_index": {"evidence:1": _evidence_ref()},
        "profile_result_hash": "hash:profile",
    }
