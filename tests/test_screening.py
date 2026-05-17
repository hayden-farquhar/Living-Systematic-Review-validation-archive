"""Tests for screening module — majority voting, parsing, validation metrics."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from src.models import (
    CriterionAssessment,
    PubMedArticle,
    ScreeningDecision,
    ScreeningResult,
)
from src.screen.abstract_screener import (
    AbstractScreener,
    _parse_llm_response,
    _to_screening_result,
)
from src.validate.metrics import (
    calculate_screening_metrics,
    inter_rater_agreement,
)


# ── Response parsing tests ───────────────────────────────────────────


VALID_JSON_RESPONSE = json.dumps({
    "pmid": "12345",
    "decision": "INCLUDE",
    "confidence": 0.92,
    "reasoning": "This is an RCT of statins in sepsis patients.",
    "inclusion_criteria": {
        "rct_or_quasi_experimental": "MET",
        "adult_sepsis_population": "MET",
        "statin_intervention": "MET",
        "placebo_or_no_statin_comparator": "MET",
        "reports_relevant_outcome": "MET",
    },
    "exclusion_criteria": {
        "not_rct": "DOES_NOT_APPLY",
        "paediatric": "DOES_NOT_APPLY",
        "chronic_statin_only": "DOES_NOT_APPLY",
        "wrong_indication": "DOES_NOT_APPLY",
        "animal_study": "DOES_NOT_APPLY",
        "insufficient_data": "DOES_NOT_APPLY",
    },
})


class TestResponseParsing:
    def test_parse_clean_json(self):
        parsed = _parse_llm_response(VALID_JSON_RESPONSE, "12345")
        assert parsed["decision"] == "INCLUDE"
        assert parsed["confidence"] == 0.92

    def test_parse_json_with_markdown_fences(self):
        wrapped = f"```json\n{VALID_JSON_RESPONSE}\n```"
        parsed = _parse_llm_response(wrapped, "12345")
        assert parsed["decision"] == "INCLUDE"

    def test_parse_json_with_bare_fences(self):
        wrapped = f"```\n{VALID_JSON_RESPONSE}\n```"
        parsed = _parse_llm_response(wrapped, "12345")
        assert parsed["decision"] == "INCLUDE"

    def test_parse_invalid_json_raises(self):
        with pytest.raises(json.JSONDecodeError):
            _parse_llm_response("This is not JSON", "12345")


class TestToScreeningResult:
    def test_converts_valid_response(self):
        parsed = json.loads(VALID_JSON_RESPONSE)
        result = _to_screening_result(parsed, "12345", 0, "test-model", 500, 200)
        assert result.pmid == "12345"
        assert result.decision == ScreeningDecision.INCLUDE
        assert result.confidence == 0.92
        assert result.inclusion_criteria["rct_or_quasi_experimental"] == CriterionAssessment.MET
        assert result.model == "test-model"
        assert result.prompt_tokens == 500
        assert result.cost_usd > 0

    def test_handles_unknown_criterion_values(self):
        parsed = json.loads(VALID_JSON_RESPONSE)
        parsed["inclusion_criteria"]["rct_or_quasi_experimental"] = "MAYBE"
        result = _to_screening_result(parsed, "12345", 0, "test-model", 500, 200)
        assert result.inclusion_criteria["rct_or_quasi_experimental"] == CriterionAssessment.UNCLEAR


# ── Majority voting tests ────────────────────────────────────────────


def _make_result(decision: str, confidence: float = 0.8, run_id: int = 0) -> ScreeningResult:
    return ScreeningResult(
        pmid="12345",
        decision=ScreeningDecision(decision),
        confidence=confidence,
        reasoning=f"Test run {run_id}",
        run_id=run_id,
        model="test",
        prompt_tokens=100,
        completion_tokens=50,
        cost_usd=0.001,
    )


class TestMajorityVoting:
    def setup_method(self):
        # Patch the Anthropic client so we don't need an API key
        with patch("src.screen.abstract_screener.anthropic.Anthropic"):
            self.screener = AbstractScreener(log_dir="/tmp/test_screening_log")

    def test_unanimous_include(self):
        runs = [_make_result("INCLUDE", run_id=i) for i in range(3)]
        consensus = self.screener._majority_vote(runs)
        assert consensus.decision == ScreeningDecision.INCLUDE
        assert "3/3" in consensus.reasoning

    def test_unanimous_exclude(self):
        runs = [_make_result("EXCLUDE", run_id=i) for i in range(3)]
        consensus = self.screener._majority_vote(runs)
        assert consensus.decision == ScreeningDecision.EXCLUDE

    def test_majority_include(self):
        runs = [
            _make_result("INCLUDE", run_id=0),
            _make_result("INCLUDE", run_id=1),
            _make_result("EXCLUDE", run_id=2),
        ]
        consensus = self.screener._majority_vote(runs)
        assert consensus.decision == ScreeningDecision.INCLUDE

    def test_majority_exclude(self):
        runs = [
            _make_result("EXCLUDE", run_id=0),
            _make_result("EXCLUDE", run_id=1),
            _make_result("INCLUDE", run_id=2),
        ]
        consensus = self.screener._majority_vote(runs)
        assert consensus.decision == ScreeningDecision.EXCLUDE

    def test_uncertain_prevents_exclude(self):
        """If any run is UNCERTAIN and others disagree, don't exclude."""
        runs = [
            _make_result("EXCLUDE", run_id=0),
            _make_result("UNCERTAIN", run_id=1),
            _make_result("INCLUDE", run_id=2),
        ]
        consensus = self.screener._majority_vote(runs)
        # No clear majority, and UNCERTAIN present → should not be EXCLUDE
        assert consensus.decision != ScreeningDecision.EXCLUDE

    def test_all_different_defaults_to_include(self):
        runs = [
            _make_result("INCLUDE", run_id=0),
            _make_result("EXCLUDE", run_id=1),
            _make_result("UNCERTAIN", run_id=2),
        ]
        consensus = self.screener._majority_vote(runs)
        assert consensus.decision == ScreeningDecision.INCLUDE

    def test_aggregates_tokens_and_cost(self):
        runs = [_make_result("INCLUDE", run_id=i) for i in range(3)]
        consensus = self.screener._majority_vote(runs)
        assert consensus.prompt_tokens == 300  # 3 × 100
        assert consensus.completion_tokens == 150  # 3 × 50
        assert consensus.cost_usd == pytest.approx(0.003)

    def test_uses_highest_confidence_reasoning(self):
        runs = [
            _make_result("INCLUDE", confidence=0.7, run_id=0),
            _make_result("INCLUDE", confidence=0.95, run_id=1),
            _make_result("INCLUDE", confidence=0.8, run_id=2),
        ]
        consensus = self.screener._majority_vote(runs)
        assert "Test run 1" in consensus.reasoning


# ── Validation metrics tests ─────────────────────────────────────────


class TestScreeningMetrics:
    def test_perfect_screening(self):
        y_true = [True, True, False, False, False]
        y_pred = [True, True, False, False, False]
        m = calculate_screening_metrics(y_true, y_pred)
        assert m.sensitivity == 1.0
        assert m.specificity == 1.0
        assert m.ppv == 1.0
        assert m.npv == 1.0
        assert m.cohens_kappa == 1.0

    def test_missed_one_study(self):
        y_true = [True, True, False, False, False]
        y_pred = [True, False, False, False, False]  # Missed one
        m = calculate_screening_metrics(y_true, y_pred)
        assert m.sensitivity == 0.5
        assert m.fn == 1
        assert m.specificity == 1.0

    def test_one_false_positive(self):
        y_true = [True, True, False, False, False]
        y_pred = [True, True, True, False, False]  # One FP
        m = calculate_screening_metrics(y_true, y_pred)
        assert m.sensitivity == 1.0
        assert m.specificity == pytest.approx(2 / 3)
        assert m.fp == 1

    def test_summary_string(self):
        y_true = [True, False]
        y_pred = [True, False]
        m = calculate_screening_metrics(y_true, y_pred)
        s = m.summary()
        assert "Sensitivity" in s
        assert "Cohen" in s


class TestInterRaterAgreement:
    def test_perfect_agreement(self):
        runs = [
            ["INCLUDE", "EXCLUDE", "INCLUDE"],
            ["INCLUDE", "EXCLUDE", "INCLUDE"],
        ]
        result = inter_rater_agreement(runs)
        assert result["mean_pairwise_kappa"] == 1.0

    def test_single_run(self):
        result = inter_rater_agreement([["INCLUDE", "EXCLUDE"]])
        assert result["overall_kappa"] == 1.0

    def test_disagreement(self):
        runs = [
            ["INCLUDE", "EXCLUDE", "INCLUDE"],
            ["EXCLUDE", "INCLUDE", "EXCLUDE"],
        ]
        result = inter_rater_agreement(runs)
        assert result["mean_pairwise_kappa"] < 0
