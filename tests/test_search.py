"""Tests for the PubMed search module."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.models import PubMedArticle
from src.search.pubmed_client import PubMedClient, _parse_month
from src.search.query_builder import (
    SearchQuery,
    build_statin_sepsis_query,
)

# Ground-truth PMIDs from Chen 2018 meta-analysis (9 included RCTs)
GROUND_TRUTH_PMIDS = {
    "19205663",  # Novack 2009
    "20959555",  # Kruger 2011
    "23232151",  # Patel 2012
    "23348980",  # Kruger 2013
    "24108510",  # Papazian 2013
    "25268516",  # McAuley 2014
    "24835849",  # Truwit 2014
    "29142375",  # Singh 2017
    # El Gendy 2014 has no PMID — excluded from PMID-based checks
}


# ── Query builder tests ──────────────────────────────────────────────


class TestQueryBuilder:
    def test_build_default_query(self):
        sq = build_statin_sepsis_query()
        assert "statins" in sq.query.lower() or "statin" in sq.query.lower()
        assert "sepsis" in sq.query.lower()
        assert "randomized" in sq.query.lower()
        assert sq.min_date is None
        assert sq.max_date is None

    def test_build_query_with_dates(self):
        sq = build_statin_sepsis_query(
            min_date=date(2020, 1, 1), max_date=date(2024, 12, 31)
        )
        assert sq.min_date == date(2020, 1, 1)
        assert sq.max_date == date(2024, 12, 31)
        assert "2020" in sq.description
        assert "2024" in sq.description

    def test_query_contains_mesh_terms(self):
        sq = build_statin_sepsis_query()
        assert "[MeSH Terms]" in sq.query
        assert "hydroxymethylglutaryl" in sq.query.lower()

    def test_query_contains_individual_statins(self):
        sq = build_statin_sepsis_query()
        for statin in ["atorvastatin", "simvastatin", "rosuvastatin", "pravastatin"]:
            assert statin in sq.query.lower()


# ── XML parsing tests ────────────────────────────────────────────────


SAMPLE_XML = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE PubmedArticleSet PUBLIC "-//NLM//DTD PubMedArticle, 1st January 2024//EN" "https://dtd.nlm.nih.gov/ncbi/pubmed/out/pubmed_240101.dtd">
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation Status="MEDLINE" Owner="NLM">
      <PMID Version="1">23348980</PMID>
      <Article PubModel="Print-Electronic">
        <Journal>
          <Title>American journal of respiratory and critical care medicine</Title>
          <JournalIssue CitedMedium="Internet">
            <PubDate>
              <Year>2013</Year>
              <Month>Apr</Month>
              <Day>01</Day>
            </PubDate>
          </JournalIssue>
        </Journal>
        <ArticleTitle>A multicenter randomized trial of atorvastatin therapy in intensive care patients with severe sepsis.</ArticleTitle>
        <Abstract>
          <AbstractText>RATIONALE: Statins have anti-inflammatory properties. METHODS: We randomised 250 patients. RESULTS: Mortality did not differ. CONCLUSIONS: Atorvastatin did not improve outcomes.</AbstractText>
        </Abstract>
        <AuthorList>
          <Author>
            <LastName>Kruger</LastName>
            <Initials>P</Initials>
          </Author>
          <Author>
            <LastName>Bailey</LastName>
            <Initials>M</Initials>
          </Author>
        </AuthorList>
        <PublicationTypeList>
          <PublicationType>Randomized Controlled Trial</PublicationType>
        </PublicationTypeList>
      </Article>
      <MeshHeadingList>
        <MeshHeading>
          <DescriptorName>Sepsis</DescriptorName>
        </MeshHeading>
        <MeshHeading>
          <DescriptorName>Atorvastatin</DescriptorName>
        </MeshHeading>
      </MeshHeadingList>
      <KeywordList>
        <Keyword>sepsis</Keyword>
        <Keyword>statin</Keyword>
      </KeywordList>
    </MedlineCitation>
    <PubmedData>
      <ArticleIdList>
        <ArticleId IdType="pubmed">23348980</ArticleId>
        <ArticleId IdType="doi">10.1164/rccm.201209-1718OC</ArticleId>
        <ArticleId IdType="pmc">PMC3641915</ArticleId>
      </ArticleIdList>
    </PubmedData>
  </PubmedArticle>
</PubmedArticleSet>
"""


class TestXMLParsing:
    def setup_method(self):
        self.client = PubMedClient(data_dir="/tmp/test_pubmed_data")

    def test_parse_single_article(self):
        articles = self.client._parse_xml(SAMPLE_XML)
        assert len(articles) == 1
        art = articles[0]
        assert art.pmid == "23348980"
        assert "multicenter randomized trial" in art.title.lower()
        assert "Kruger P" in art.authors
        assert art.year == 2013
        assert art.doi == "10.1164/rccm.201209-1718OC"
        assert art.pmc_id == "PMC3641915"
        assert "Randomized Controlled Trial" in art.pub_types
        assert "Sepsis" in art.mesh_terms
        assert "sepsis" in art.keywords

    def test_parse_abstract(self):
        articles = self.client._parse_xml(SAMPLE_XML)
        assert "Statins have anti-inflammatory" in articles[0].abstract

    def test_parse_empty_xml(self):
        xml = '<?xml version="1.0"?><PubmedArticleSet></PubmedArticleSet>'
        articles = self.client._parse_xml(xml)
        assert articles == []


class TestParseMonth:
    def test_numeric(self):
        assert _parse_month("1") == 1
        assert _parse_month("12") == 12

    def test_abbreviated(self):
        assert _parse_month("Jan") == 1
        assert _parse_month("apr") == 4
        assert _parse_month("Dec") == 12

    def test_unknown(self):
        assert _parse_month("Unknown") == 1


# ── Integration test (requires network) ──────────────────────────────


@pytest.mark.skipif(
    not Path.home().joinpath(".ncbi_api_key").exists()
    and "NCBI_API_KEY" not in __import__("os").environ,
    reason="No NCBI API key available",
)
class TestPubMedIntegration:
    """Live integration tests — run only when an API key is configured."""

    @pytest.mark.asyncio
    async def test_search_retrieves_ground_truth_studies(self):
        """Verify the search query captures all known included RCTs."""
        client = PubMedClient()
        query = build_statin_sepsis_query()
        pmids = await client.search(query)

        pmid_set = set(pmids)
        missing = GROUND_TRUTH_PMIDS - pmid_set
        assert not missing, (
            f"Search missed {len(missing)} ground-truth studies: {missing}"
        )

    @pytest.mark.asyncio
    async def test_fetch_known_article(self):
        """Fetch a known RCT and verify parsed fields."""
        client = PubMedClient()
        articles = await client.fetch_articles(["23348980"])
        assert len(articles) == 1
        art = articles[0]
        assert art.pmid == "23348980"
        assert "kruger" in art.authors[0].lower()
        assert art.year == 2013

    @pytest.mark.asyncio
    async def test_search_and_fetch_returns_articles(self):
        """End-to-end search and fetch returns parseable articles."""
        client = PubMedClient()
        query = build_statin_sepsis_query()
        articles = await client.search_and_fetch(query)
        assert len(articles) > 0
        assert all(isinstance(a, PubMedArticle) for a in articles)
        # Check that known study is in results
        pmids = {a.pmid for a in articles}
        assert "23348980" in pmids  # Kruger 2013
