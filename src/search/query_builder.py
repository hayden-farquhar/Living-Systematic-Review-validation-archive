"""Build PubMed search queries from review configuration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.config import ReviewConfig


@dataclass
class SearchQuery:
    """A PubMed search query with optional date bounds."""

    query: str
    min_date: date | None = None
    max_date: date | None = None
    description: str = ""


def build_query_from_config(
    config: ReviewConfig,
    min_date: date | None = None,
    max_date: date | None = None,
) -> SearchQuery:
    """Build the PubMed search query from a ReviewConfig.

    Args:
        config: Loaded review configuration.
        min_date: Optional start date for living update queries.
        max_date: Optional end date for the search window.

    Returns:
        A SearchQuery with the assembled Boolean string and date bounds.
    """
    query = config.build_search_query()
    description = config.title or "Living review search"
    if min_date:
        description += f" from {min_date.isoformat()}"
    if max_date:
        description += f" to {max_date.isoformat()}"

    return SearchQuery(
        query=query,
        min_date=min_date,
        max_date=max_date,
        description=description,
    )


# ── Legacy convenience function (backwards-compatible) ────────────────

# Hardcoded terms kept for backwards compatibility with existing tests
_INTERVENTION_TERMS = (
    '"statins"[MeSH Terms]'
    " OR "
    '"hydroxymethylglutaryl-CoA reductase inhibitors"[MeSH Terms]'
    " OR "
    "statin[tiab] OR statins[tiab]"
    " OR "
    "atorvastatin[tiab] OR simvastatin[tiab] OR rosuvastatin[tiab]"
    " OR "
    "pravastatin[tiab] OR lovastatin[tiab] OR fluvastatin[tiab]"
    " OR "
    "pitavastatin[tiab] OR cerivastatin[tiab]"
)

_POPULATION_TERMS = (
    '"sepsis"[MeSH Terms]'
    " OR "
    '"shock, septic"[MeSH Terms]'
    " OR "
    '"systemic inflammatory response syndrome"[MeSH Terms]'
    " OR "
    '"respiratory distress syndrome"[MeSH Terms]'
    " OR "
    '"pneumonia, ventilator-associated"[MeSH Terms]'
    " OR "
    "sepsis[tiab] OR septic[tiab] OR septicemia[tiab] OR septicaemia[tiab]"
    " OR "
    '"systemic inflammatory response"[tiab]'
    " OR "
    '"acute respiratory distress syndrome"[tiab] OR ARDS[tiab]'
    " OR "
    '"ventilator-associated pneumonia"[tiab] OR VAP[tiab]'
    " OR "
    '"critical illness"[tiab] OR "critically ill"[tiab]'
)

_RCT_FILTER = (
    '"randomized controlled trial"[pt]'
    " OR "
    '"controlled clinical trial"[pt]'
    " OR "
    "randomized[tiab] OR randomised[tiab]"
    " OR "
    "placebo[tiab]"
    " OR "
    '"clinical trial"[tiab]'
)


def build_statin_sepsis_query(
    min_date: date | None = None,
    max_date: date | None = None,
) -> SearchQuery:
    """Build the statins-for-sepsis query using hardcoded terms.

    Kept for backwards compatibility. New code should use
    build_query_from_config() with a ReviewConfig.
    """
    query = f"({_INTERVENTION_TERMS}) AND ({_POPULATION_TERMS}) AND ({_RCT_FILTER})"
    description = "Statins for sepsis — RCTs"
    if min_date:
        description += f" from {min_date.isoformat()}"
    if max_date:
        description += f" to {max_date.isoformat()}"

    return SearchQuery(
        query=query,
        min_date=min_date,
        max_date=max_date,
        description=description,
    )
