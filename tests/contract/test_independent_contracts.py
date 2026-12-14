"""Six independent contract test classes + F23/F24/F25/F26/F29 regressions.

Classes separate internal consistency from source reconciliation and live observation:
1. TestStructuralSchemas (F23/F25)
2. TestSyntheticFixtureConsistency (F29 + product_photo_import audit)
3. TestSourceReconciledContracts (F23/F24/F25 + independently authored critical fixtures)
4. TestRecordedLiveObservations (F26 evidence integrity vs authenticity)
5. TestAuthorizedLiveIntegrationBoundaries (F21/F29; real live tests live in tests/integration/)
6. TestBusinessSemantics (F24 Decimal, identifiers, limits empty strings, pagination quirks)
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from smartup.catalog import load_catalog
from smartup.contracts import (
    normalize_decimal_value,
    validate_request_contract,
    validate_response_contract,
)
from smartup.evidence import (
    CanonicalEvidenceBundle,
    approve_evidence_record,
    verify_evidence_integrity,
)
from smartup.models import FieldSummary, OperationSpec
from smartup.read_verifier import OrgScopeModel, classify_org_scope_model

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"
EVIDENCE_PATH = ROOT / "catalog" / "verification_evidence.json"
COVERAGE_PATH = ROOT / "catalog" / "coverage_matrix.json"


def _find_field(fields: list[FieldSummary], name: str) -> FieldSummary | None:
    for f in fields:
        if f.name == name:
            return f
        if f.children:
            found = _find_field(f.children, name)
            if found is not None:
                return found
    return None


class TestStructuralSchemas:
    """1. Structural schema tests verifying provenance, unknowns, and tree fidelity (F23, F25)."""

    def test_official_schemas_preserve_unknown_response_presence_and_origin_badges(self) -> None:
        catalog = load_catalog(CANONICAL_CATALOG)
        by_id = {op.id: op for op in catalog.operations}
        assert len(catalog.operations) == 98

        # F23: Never flatten nested children from official docs
        order_imp = by_id["order_import"]
        order_arr = _find_field(order_imp.request_schema.fields, "order")
        assert order_arr is not None and order_arr.children
        assert _find_field(order_arr.children, "order_actions") is not None
        assert _find_field(order_imp.request_schema.fields, "margin_amount") is not None
        ignored_margin = _find_field(order_imp.request_schema.fields, "margin_amount")
        assert ignored_margin is not None and ignored_margin.ignored_by_server is True

        # F25: Do not fabricate response row fields as 'optional' when portal omits req
        order_exp = by_id["order_export"]
        order_rows = _find_field(order_exp.response_schema.fields, "order")
        assert order_rows is not None and order_rows.children
        deal_time = _find_field(order_rows.children, "deal_time")
        assert deal_time is not None
        assert deal_time.required == "unknown"
        assert deal_time.presence == "unknown"
        assert deal_time.nullable is None

        # Audited badge recorded accurately from official 21.09.2026 source
        assert by_id["product_photo_import"].official_origin_badge == "audited"


class TestSyntheticFixtureConsistency:
    """2. Synthetic fixture consistency tests + product_photo_import separate audit (F29)."""

    def test_product_photo_import_standalone_array_contract_audit_f29(self) -> None:
        catalog = load_catalog(CANONICAL_CATALOG)
        photo_op = next(op for op in catalog.operations if op.id == "product_photo_import")

        # Must carry authentic top-level array request example (not missing or dict-wrapped)
        assert isinstance(photo_op.synthetic_request_example, list)
        assert len(photo_op.synthetic_request_example) >= 1
        assert validate_request_contract(photo_op, photo_op.synthetic_request_example) == []

        # Wrapper object {"product_photo": [...]} must be rejected
        wrapped_err = validate_request_contract(
            photo_op, {"product_photo": photo_op.synthetic_request_example}
        )
        assert wrapped_err

        # Response successes/errors only include 'code' (not fabricated 'external_id')
        succ = _find_field(photo_op.response_schema.fields, "successes")
        assert succ is not None and succ.children
        assert {c.name for c in succ.children} == {"code"}


class TestSourceReconciledContracts:
    """3. Independently authored critical fixtures + F24/F25 strict validation regressions."""

    def test_independently_authored_critical_fixtures(self) -> None:
        catalog = load_catalog(CANONICAL_CATALOG)
        by_id = {op.id: op for op in catalog.operations}

        independent_responses: dict[str, dict[str, Any]] = {
            "price_type": {
                "count": "2",
                "data": [
                    {
                        "code": "007",
                        "name": "Wholesale Tier A",
                        "short_name": "WTA",
                        "with_card": "N",
                        "state": "A",
                        "price_type_kind": "S",
                        "currency_code": "860",
                    }
                ],
            },
            "v2_order_list": {
                "data": [
                    {
                        "filial_id": "00101",
                        "deal_id": "55001",
                        "deal_time": "14.12.2026 09:30:00",
                        "delivery_date": "15.12.2026",
                        "booked_date": "14.12.2026",
                        "room_id": "10",
                        "room_name": "Main",
                        "robot_id": "20",
                        "robot_name": "Van 1",
                        "sales_manager_id": "30",
                        "sales_manager_name": "Rep A",
                        "expeditor_id": "31",
                        "expeditor_name": "Exp A",
                        "driver_id": "32",
                        "driver_name": "Drv A",
                        "person_id": "40",
                        "person_name": "Retail LLC",
                        "manager_id": "33",
                        "manager_name": "Mgr A",
                        "owner_person_id": "41",
                        "owner_person_name": "Owner A",
                        "currency_id": "1",
                        "currency_code": "860",
                        "currency_name": "UZS",
                        "status": "B#W",
                    }
                ],
                "meta": {"count": "1", "next_cursor": "-1"},
            },
            "v2_reconciliation_act_export": {
                "response_id": 9001,
                "opening_debit_amount": 0,
                "opening_credit_amount": "",
                "opening_balance_amount": -50000,
                "document_list": [
                    {
                        "date": "10.12.2026",
                        "doc_type": "O",
                        "debit_amount": 50000,
                        "credit_amount": "",
                        "balance_amount": 0,
                    },
                    {
                        "date": "12.12.2026",
                        "doc_type": "P",
                        "debit_amount": "",
                        "credit_amount": 50000,
                        "balance_amount": -50000,
                    },
                ],
                "total_debit_amount": 50000,
                "total_credit_amount": 50000,
                "ending_debit_amount": 0,
                "ending_credit_amount": "",
                "ending_balance_amount": -50000,
            },
            "room": {
                "room": [{"room_id": 12, "code": "001", "name": "Zone North", "state": "A"}],
                "limits": {
                    "has_limit": "N",
                    "limit_quant": "",
                    "object_count": "",
                    "day_range_limit": "",
                    "request_quant": "",
                    "left_limit_quant": "",
                },
            },
        }
        for op_id, payload in independent_responses.items():
            rep = validate_response_contract(by_id[op_id], payload)
            assert rep.envelope_valid and rep.field_contract_valid is True, f"{op_id}: {rep.errors}"

        # Independent critical requests
        independent_requests: dict[str, dict[str, Any]] = {
            "product_price": {
                "price_type_codes": ["007"],
            },
            "balance": {
                "filial_code": "001",
                "begin_date": "14.12.2026",
                "end_date": "14.12.2026",
            },
            "logistics": {"begin_modified_on": "14.12.2026 00:00:00"},
            "cashin": {"begin_modified_on": "14.12.2026"},
        }
        for op_id, req_payload in independent_requests.items():
            assert validate_request_contract(by_id[op_id], req_payload) == []

    def test_nullability_optional_empty_string_and_nested_errors_f25(self) -> None:
        catalog = load_catalog(CANONICAL_CATALOG)
        price_op = next(op for op in catalog.operations if op.id == "price_type")

        # Build explicit test contract with independent presence vs nullability vs empty string
        strict_op: OperationSpec = price_op.model_copy(
            update={
                "request_schema": price_op.request_schema.model_copy(
                    update={
                        "root_keys": ["code", "optional_non_null", "nullable_unknown", "extra"],
                        "fields": [
                            FieldSummary(
                                name="code",
                                type="string(10)",
                                required="required",
                                nullable=False,
                                empty_string_accepted=False,
                            ),
                            FieldSummary(
                                name="optional_non_null",
                                type="string",
                                required="optional",
                                nullable=False,
                            ),
                            FieldSummary(
                                name="nullable_unknown",
                                type="string",
                                required="optional",
                                nullable=None,
                            ),
                            FieldSummary(
                                name="extra",
                                type="object",
                                required="optional",
                                nullable=False,
                                children=[
                                    FieldSummary(
                                        name="qty",
                                        type="number",
                                        required="required",
                                        nullable=False,
                                    )
                                ],
                            ),
                        ],
                    }
                )
            }
        )

        # Missing required field rejected
        assert any("missing required" in e for e in validate_request_contract(strict_op, {}))
        # Empty string rejected even when type is string(10)
        assert any("empty string" in e for e in validate_request_contract(strict_op, {"code": ""}))
        # Optional + nullable=False rejects null (do not equate optional with nullable!)
        assert any(
            "optional_non_null" in e
            for e in validate_request_contract(
                strict_op, {"code": "001", "optional_non_null": None}
            )
        )
        # Unknown nullability rejected under strict_nullability=True
        assert any(
            "nullable_unknown" in e
            for e in validate_request_contract(
                strict_op, {"code": "001", "nullable_unknown": None}, strict_nullability=True
            )
        )
        # Wrong nested type rejected
        assert any(
            "extra.qty" in e
            for e in validate_request_contract(strict_op, {"code": "001", "extra": {"qty": "bad"}})
        )

    def test_wire_type_serialization_not_blindly_generalized_f24(self) -> None:
        catalog = load_catalog(CANONICAL_CATALOG)
        by_id = {op.id: op for op in catalog.operations}

        # v3 order_export was NOT observed live returning string IDs; filial_id stays number
        v3_order = _find_field(by_id["v2_order_v3_export"].response_schema.fields, "filial_id")
        assert v3_order is not None and v3_order.wire_spec is not None
        assert v3_order.wire_spec.supported_wire_variants == ["number"]

        # v2_order_list explicitly documents numeric_string across all numeric response fields
        v2_filial = _find_field(by_id["v2_order_list"].response_schema.fields, "filial_id")
        assert v2_filial is not None and v2_filial.wire_spec is not None
        assert v2_filial.wire_spec.supported_wire_variants == ["numeric_string"]

        # price_type.count observed live as numeric_string while official doc says number
        pt_count = _find_field(by_id["price_type"].response_schema.fields, "count")
        assert pt_count is not None and pt_count.wire_spec is not None
        assert set(pt_count.wire_spec.supported_wire_variants) == {"number", "numeric_string"}

        # Check leading-zero preservation in identifier string fields
        assert by_id["v2_order_list"].synthetic_response_example is not None
        row = {"code": "0007", "name": "Leading Zero Test"}
        rep = validate_response_contract(by_id["price_type"], {"count": 1, "data": [row]})
        assert rep.field_contract_valid is True
        assert row["code"] == "0007"


class TestRecordedLiveObservations:
    """4. Recorded live observation evidence integrity, F33 binding, F36 signing, and F37 audit."""

    def test_canonical_evidence_bundle_reconciled_without_fabrication_f26(
        self, tmp_path: Path
    ) -> None:
        from smartup.catalog import compute_operation_contract_hash
        from smartup.evidence import (
            TrustedEvidenceAuthority,
            compute_schema_component_hash,
            ingest_captures_evidence,
        )

        catalog = load_catalog(CANONICAL_CATALOG)
        by_id = {op.id: op for op in catalog.operations}
        raw = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
        bundle = CanonicalEvidenceBundle.model_validate(raw)

        assert bundle.summary["total_operations"] == 98
        assert bundle.summary["artifacts_ingested"] == 54
        assert bundle.summary["artifacts_unavailable"] == 44
        # F33: Phase 0.2.1 captures lacked execution hashes -> preserved historical_unbound
        assert bundle.summary["runtime_bound"] == 0
        assert bundle.summary["historical_unbound"] == 54
        # Every catalog operation remains disabled pending org-isolation & activation review
        assert all(op.enabled is False for op in catalog.operations)

        captures_dir = ROOT / "captures"
        ev_by_op = {rec.operation_id: rec for rec in bundle.records}
        pt_ev = ev_by_op["price_type"]
        assert pt_ev.contract_binding_status == "historical_unbound"
        assert pt_ev.executed_at == "unrecorded_historical"
        assert pt_ev.operation_contract_hash is None
        assert pt_ev.revalidated_catalog_operation_hash == compute_operation_contract_hash(
            by_id["price_type"]
        )

        # F33: historical_unbound cannot verify as execution-bound activation evidence
        ok, reasons = verify_evidence_integrity(
            pt_ev,
            by_id["price_type"],
            captures_dir=captures_dir if captures_dir.exists() else None,
        )
        assert ok is False and any("historical_unbound" in r for r in reasons)

        # Integrity != authenticity: local capture pending review is NOT yet operator-approved
        assert pt_ev.review_status == "pending_operator_review"
        assert "historical_unbound" in pt_ev.authenticity_status

        authority = TrustedEvidenceAuthority.from_bootstrap_secret(
            issuer_id="trusted-evidence-qa",
            signing_key=b"evidence-signing-secret-32-bytes!",
            authorized_reviewers={"sec-1"},
        )

        # F33: historical_unbound cannot be approved even with trusted authority
        with pytest.raises(ValueError, match="execution-time contract binding"):
            approve_evidence_record(
                pt_ev,
                reviewer_id="sec-1",
                review_note="Attempt approve historical unbound",
                attestation_confirmed=True,
                authority=authority,
            )

        # Build a synthetic runtime_bound capture recording execution-time contract hashes
        pt_op = by_id["price_type"]
        cap_file = tmp_path / "runtime_bound_pt.json"
        cap_file.write_text(
            json.dumps(
                {
                    "executed_at_utc": "2026-12-14T08:00:00+00:00",
                    "api_origin": "https://app-api.smartup.online",
                    "source_doc_revision": "21.09.2026",
                    "environment": "sandbox",
                    "results": [
                        {
                            "operation_id": "price_type",
                            "path": pt_op.path,
                            "outcome": "passed",
                            "row_count": 1,
                            "auth_outcome": "authenticated",
                            "org_scope_confidence": "header_only_unverified",
                            "auth_transport_mode": "live_proxy",
                            "executed_at_utc": "2026-12-14T08:00:00+00:00",
                            "request_contract_hash": compute_schema_component_hash(
                                pt_op.request_schema
                            ),
                            "response_contract_hash": compute_schema_component_hash(
                                pt_op.response_schema
                            ),
                            "operation_contract_hash": compute_operation_contract_hash(pt_op),
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        rt_bundle = ingest_captures_evidence(catalog, tmp_path)
        rt_pt = {r.operation_id: r for r in rt_bundle.records}["price_type"]
        assert rt_pt.contract_binding_status == "runtime_bound"
        assert rt_pt.executed_at == "2026-12-14T08:00:00+00:00"
        ok_rt, reasons_rt = verify_evidence_integrity(rt_pt, pt_op, captures_dir=tmp_path)
        assert ok_rt, reasons_rt

        # Mutating operation contract invalidates runtime-bound evidence (no silent rebinding)
        tampered = pt_op.model_copy(update={"path": "/b/anor/api/v2/mkr/other$export"})
        ok_tampered, tamper_reasons = verify_evidence_integrity(rt_pt, tampered)
        assert ok_tampered is False and any("contract_hash" in r for r in tamper_reasons)

        # F36: Missing TrustedEvidenceAuthority rejected even on valid runtime_bound evidence
        with pytest.raises(ValueError, match="TrustedEvidenceAuthority"):
            approve_evidence_record(
                rt_pt,
                reviewer_id="sec-1",
                review_note="Attempt without authority",
                attestation_confirmed=True,
                authority=None,
            )

        # F36: Valid approval with TrustedEvidenceAuthority signs and verifies artifact+contract
        approved = approve_evidence_record(
            rt_pt,
            reviewer_id="sec-1",
            review_note="Verified synthetic runtime-bound global reference capture",
            attestation_confirmed=True,
            authority=authority,
        )
        assert approved.review_status == "approved_by_reviewer"
        assert authority.verify_canonical_approval(approved) == []

        # F36: Non-passing or org-mismatched runtime-bound evidence rejected
        with pytest.raises(ValueError, match="non-passing"):
            approve_evidence_record(
                rt_pt.model_copy(update={"result_classification": "failed"}),
                reviewer_id="sec-1",
                review_note="Attempt bypass",
                attestation_confirmed=True,
                authority=authority,
            )
        with pytest.raises(ValueError, match="confirmed_single_org"):
            approve_evidence_record(
                rt_pt.model_copy(
                    update={
                        "operation_id": "equipment_balance_export",
                        "org_scope_model": "org_scoped_header_only",
                        "org_scope_confidence": "header_only_unverified",
                    }
                ),
                reviewer_id="sec-1",
                review_note="Attempt approve header-only branch",
                attestation_confirmed=True,
                authority=authority,
            )

    def test_vendor_prose_removed_and_ambiguous_leaf_marked_uncertain_f37(self) -> None:
        catalog = load_catalog(CANONICAL_CATALOG)
        notes_seen: set[str] = set()
        ambig_fields = 0

        def walk(fields: list) -> None:
            nonlocal ambig_fields
            for f in fields:
                if f.notes:
                    notes_seen.add(f.notes)
                if f.provenance == "ambiguous_leaf_match_uncertain":
                    ambig_fields += 1
                    assert f.verification_confidence == "uncertain"
                if f.children:
                    walk(f.children)
                if f.items:
                    walk([f.items])

        for op in catalog.operations:
            walk(op.request_schema.fields)
            walk(op.response_schema.fields)

        assert ambig_fields > 0
        for note in notes_seen:
            assert (
                note.startswith("Documented enum codes:")
                or note.startswith("Documented as ignored by server")
                or note.startswith("Ambiguous parameter-table match")
            ), f"Unexpected vendor prose or unnormalized note: {note}"


class TestAuthorizedLiveIntegrationBoundaries:
    """5. Verifies live coverage metrics are tracked distinctly from synthetic checks."""

    def test_coverage_matrix_distinguishes_synthetic_from_full_live_verification_f29(self) -> None:
        cov = json.loads(COVERAGE_PATH.read_text(encoding="utf-8"))
        summary = cov["audit_summary"]
        assert summary["total_operations"] == 98
        assert summary["official_source_reconciled"] == 97
        assert summary["synthetic_fixtures_validated"] == 97
        assert summary["live_row_fields_sampled"] == 8
        assert summary["full_contract_verified"] == 0


class TestBusinessSemantics:
    """6. Business semantic tests: Decimal precision, limits counters, and org taxonomy (F24)."""

    def test_decimal_precision_avoids_binary_float_drift(self) -> None:
        d1 = normalize_decimal_value("12500.33", field_name="product_price")
        d2 = normalize_decimal_value("0.17", field_name="margin_amount")
        assert isinstance(d1, Decimal)
        assert d1 + d2 == Decimal("12500.50")

        for bad in (True, "", "NaN", "Infinity", "12.3.4", {"amount": 1}):
            with pytest.raises(ValueError):
                normalize_decimal_value(bad, field_name="amount")

    def test_scope_taxonomy_separates_company_global_from_multi_filial_feed(self) -> None:
        catalog = load_catalog(CANONICAL_CATALOG)
        by_id = {op.id: op for op in catalog.operations}
        assert (
            classify_org_scope_model(by_id["v2_legal_person_list"])
            == OrgScopeModel.COMPANY_GLOBAL_REFERENCE
        )
        assert (
            classify_org_scope_model(by_id["v2_order_list"])
            == OrgScopeModel.MULTI_FILIAL_COMPANY_STREAM
        )

    def test_phase1_nested_contract_disambiguation_and_unknown_preservation(self) -> None:
        catalog = load_catalog(CANONICAL_CATALOG)
        by_id = {op.id: op for op in catalog.operations}
        cov = json.loads(COVERAGE_PATH.read_text(encoding="utf-8"))
        summary = cov["audit_summary"]

        # Section 8: Preserve all 2,136 unknown response-presence fields strictly.
        assert summary["total_response_unknown_presence_fields"] == 2136

        # Prioritized master-data & order container fields resolve without leaf ambiguity.
        for op_id in (
            "inventory",
            "product_group",
            "legal_person",
            "natural_person",
            "contract",
            "robot_export",
        ):
            op = by_id[op_id]
            amb: list[str] = []

            def _walk_amb(fields: list[FieldSummary], acc: list[str]) -> None:
                for f in fields:
                    if f.provenance == "ambiguous_leaf_match_uncertain":
                        acc.append(f.name)
                    if f.children:
                        _walk_amb(f.children, acc)

            _walk_amb(op.request_schema.fields, amb)
            _walk_amb(op.response_schema.fields, amb)
            assert amb == [], f"{op_id} still has ambiguous fields: {amb}"

        # Order external_id vs order_products.external_id now disambiguates cleanly.
        order_exp = by_id["order_export"]
        order_root = _find_field(order_exp.response_schema.fields, "order")
        assert order_root is not None and order_root.children
        order_ext = next(f for f in order_root.children if f.name == "external_id")
        order_prods = next(f for f in order_root.children if f.name == "order_products")
        assert order_prods.children
        prod_ext = next(f for f in order_prods.children if f.name == "external_id")
        assert order_ext.verification_confidence == "source_verified"
        assert prod_ext.verification_confidence == "source_verified"

    def test_request_contract_change_ledger_f47(self) -> None:
        ledger_path = ROOT / "catalog" / "request_contract_change_ledger.json"
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        assert ledger["old_total_request_fields"] == 1366
        assert ledger["new_total_request_fields"] == 1224
        assert ledger["total_field_changes"] == 142
        assert ledger["classification_counts"] == {
            "duplicate_removed": 140,
            "renamed_to_match_official": 2,
        }
        assert ledger["operations_changed"] == 19

        catalog = load_catalog(CANONICAL_CATALOG)
        by_id = {op.id: op for op in catalog.operations}
        # Verify critical nested required fields remain intact after flat-duplicate cleanup.
        for op_id, nested_field in (
            ("order_import", "inventory_kind"),
            ("return_import", "product_code"),
            ("purchase_import", "quantity"),
            ("write_off_import", "marking_code"),
            ("cross_organizational_movement_import", "from_inventory_kind"),
            ("receipts_to_warehouse_import", "purchase_id"),
            ("internal_movement_import", "inventory_kind"),
        ):
            found = _find_field(by_id[op_id].request_schema.fields, nested_field)
            assert found is not None, f"Missing nested {nested_field} in {op_id}"
            assert found.verification_confidence == "source_verified"

