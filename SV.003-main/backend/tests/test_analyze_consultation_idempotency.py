"""Regression tests for CDS analysis retry/idempotency behavior."""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)


class AnalyzeConsultationIdempotency(unittest.IsolatedAsyncioTestCase):
    async def test_completed_analysis_returns_existing_result_without_cupo_gate(self):
        import server_simple

        profile = {
            "id": "vet-1",
            "email": "vet@example.com",
            "membership_type": None,
            "consultations_remaining": 0,
        }
        consultation = {
            "id": "consultation-1",
            "status": "completed",
            "analysis": "Analisis ya guardado",
            "payload": {
                "credit": {
                    "policy": server_simple.CREDIT_POLICY_ON_ANALYSIS,
                    "charged_at": "2026-12-01T12:00:00+00:00",
                }
            },
        }

        with mock.patch.object(
            server_simple,
            "_require_vet_id",
            return_value="vet-1",
        ), mock.patch.object(
            server_simple,
            "_require_consultation_owned",
            return_value=consultation,
        ), mock.patch.object(
            server_simple,
            "get_profile",
            return_value=(profile, None),
        ), mock.patch(
            "account_access.require_veterinarian_account",
            return_value=None,
        ), mock.patch.object(
            server_simple,
            "require_feature_for_profile",
            side_effect=AssertionError("completed analyses must bypass cupo gate"),
        ), mock.patch.object(
            server_simple,
            "send_llm_message",
            side_effect=AssertionError("completed analyses must not call Claude"),
        ), mock.patch.object(
            server_simple.trial_survey,
            "trial_survey_pending",
            return_value=True,
        ):
            result = await server_simple.analyze_consultation(
                "consultation-1",
                x_veterinarian_id="vet-1",
            )

        self.assertEqual(
            result,
            {
                "analysis": "Analisis ya guardado",
                "trial_survey_due": True,
            },
        )


if __name__ == "__main__":
    unittest.main()
