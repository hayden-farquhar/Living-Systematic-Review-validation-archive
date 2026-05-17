"""PubMed E-utilities client for searching and fetching article metadata."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
from lxml import etree

from src.models import PubMedArticle
from src.search.query_builder import SearchQuery

logger = logging.getLogger(__name__)

EUTILS_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
ESEARCH_URL = f"{EUTILS_BASE}/esearch.fcgi"
EFETCH_URL = f"{EUTILS_BASE}/efetch.fcgi"
DEFAULT_BATCH_SIZE = 100
MAX_REQUESTS_PER_SECOND = 10  # With API key; 3 without


class PubMedClient:
    """Async client for PubMed E-utilities API.

    Handles searching, fetching, and parsing PubMed records with rate
    limiting and raw response archiving for reproducibility.
    """

    def __init__(
        self,
        api_key: str | None = None,
        data_dir: Path | str = "data/search_results",
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> None:
        self.api_key = api_key or os.environ.get("NCBI_API_KEY", "")
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.batch_size = batch_size
        self._rate_limit = MAX_REQUESTS_PER_SECOND if self.api_key else 3
        self._last_request_time: float = 0.0

    async def _rate_limited_get(
        self, client: httpx.AsyncClient, url: str, params: dict[str, Any]
    ) -> httpx.Response:
        """Make a rate-limited GET request."""
        min_interval = 1.0 / self._rate_limit
        elapsed = time.monotonic() - self._last_request_time
        if elapsed < min_interval:
            await asyncio.sleep(min_interval - elapsed)

        if self.api_key:
            params["api_key"] = self.api_key

        response = await client.get(url, params=params, timeout=30.0)
        self._last_request_time = time.monotonic()
        response.raise_for_status()
        return response

    async def search(self, query: SearchQuery) -> list[str]:
        """Search PubMed and return a list of PMIDs.

        Args:
            query: A SearchQuery with the Boolean search string and
                optional date bounds.

        Returns:
            List of PMID strings matching the query.
        """
        params: dict[str, Any] = {
            "db": "pubmed",
            "term": query.query,
            "retmax": 0,  # First call to get count
            "retmode": "json",
            "usehistory": "y",
        }
        if query.min_date:
            params["mindate"] = query.min_date.strftime("%Y/%m/%d")
            params["datetype"] = "pdat"
        if query.max_date:
            params["maxdate"] = query.max_date.strftime("%Y/%m/%d")
            params["datetype"] = "pdat"

        async with httpx.AsyncClient() as client:
            # Get total count and web environment
            resp = await self._rate_limited_get(client, ESEARCH_URL, params)
            result = resp.json()["esearchresult"]
            total = int(result["count"])
            webenv = result.get("webenv", "")
            query_key = result.get("querykey", "")
            logger.info("PubMed search returned %d results", total)

            # Fetch all PMIDs in batches
            all_pmids: list[str] = []
            for start in range(0, total, self.batch_size):
                batch_params: dict[str, Any] = {
                    "db": "pubmed",
                    "retmax": self.batch_size,
                    "retstart": start,
                    "retmode": "json",
                    "webenv": webenv,
                    "query_key": query_key,
                }
                resp = await self._rate_limited_get(
                    client, ESEARCH_URL, batch_params
                )
                batch_result = resp.json()["esearchresult"]
                pmids = batch_result.get("idlist", [])
                all_pmids.extend(pmids)
                logger.debug(
                    "Fetched PMIDs %d-%d of %d",
                    start,
                    start + len(pmids),
                    total,
                )

        # Archive the search
        self._archive_search(query, all_pmids)
        return all_pmids

    async def fetch_articles(self, pmids: list[str]) -> list[PubMedArticle]:
        """Fetch full article metadata for a list of PMIDs.

        Args:
            pmids: List of PubMed IDs to fetch.

        Returns:
            List of parsed PubMedArticle objects.
        """
        articles: list[PubMedArticle] = []

        async with httpx.AsyncClient() as client:
            for start in range(0, len(pmids), self.batch_size):
                batch = pmids[start : start + self.batch_size]
                params: dict[str, Any] = {
                    "db": "pubmed",
                    "id": ",".join(batch),
                    "retmode": "xml",
                    "rettype": "abstract",
                }
                resp = await self._rate_limited_get(client, EFETCH_URL, params)

                # Archive raw XML
                self._archive_xml(batch, resp.text)

                # Parse articles
                parsed = self._parse_xml(resp.text)
                articles.extend(parsed)
                logger.debug(
                    "Fetched articles %d-%d of %d",
                    start,
                    start + len(batch),
                    len(pmids),
                )

        return articles

    async def search_and_fetch(
        self, query: SearchQuery
    ) -> list[PubMedArticle]:
        """Search PubMed and fetch full metadata in one call."""
        pmids = await self.search(query)
        if not pmids:
            return []
        return await self.fetch_articles(pmids)

    async def fetch_full_text(self, pmc_id: str) -> str | None:
        """Fetch full-text XML from PMC Open Access for a given PMC ID.

        Args:
            pmc_id: PMC identifier (e.g. "PMC3641915" or "3641915").

        Returns:
            Plain-text extraction of the article body, or None if not
            available in PMC Open Access.
        """
        if not pmc_id:
            return None
        # Normalise — strip "PMC" prefix if present
        pmc_num = pmc_id.replace("PMC", "")

        params: dict[str, Any] = {
            "db": "pmc",
            "id": pmc_num,
            "retmode": "xml",
        }

        async with httpx.AsyncClient() as client:
            try:
                resp = await self._rate_limited_get(client, EFETCH_URL, params)
            except httpx.HTTPStatusError:
                logger.warning("PMC full text not available for %s", pmc_id)
                return None

        # Archive raw XML
        timestamp = datetime.utcnow().isoformat().replace(":", "-")
        filepath = self.data_dir / f"pmc_{pmc_num}_{timestamp}.xml"
        filepath.write_text(resp.text)

        # Extract body text from XML
        try:
            return self._extract_body_text(resp.text)
        except Exception:
            logger.warning("Failed to parse PMC XML for %s", pmc_id)
            return None

    @staticmethod
    def _extract_body_text(xml_text: str) -> str:
        """Extract readable body text from PMC full-text XML."""
        root = etree.fromstring(xml_text.encode("utf-8"))

        # PMC articles have <body> containing <sec> elements
        body = root.find(".//body")
        if body is None:
            return ""

        sections: list[str] = []
        for sec in body.iter("sec"):
            title_elem = sec.find("title")
            if title_elem is not None:
                title_text = "".join(title_elem.itertext()).strip()
                if title_text:
                    sections.append(f"\n## {title_text}\n")

            for p in sec.findall("p"):
                text = "".join(p.itertext()).strip()
                if text:
                    sections.append(text)

        return "\n\n".join(sections)

    def _parse_xml(self, xml_text: str) -> list[PubMedArticle]:
        """Parse PubMed XML response into PubMedArticle objects."""
        root = etree.fromstring(xml_text.encode("utf-8"))
        articles: list[PubMedArticle] = []

        for article_elem in root.findall(".//PubmedArticle"):
            try:
                articles.append(self._parse_article(article_elem))
            except Exception:
                logger.exception("Failed to parse article element")
                continue

        return articles

    def _parse_article(self, elem: etree._Element) -> PubMedArticle:
        """Parse a single PubmedArticle XML element."""
        medline = elem.find(".//MedlineCitation")
        article = medline.find(".//Article")

        # PMID
        pmid = medline.findtext("PMID", default="")

        # Title
        title_elem = article.find(".//ArticleTitle")
        title = self._get_text_content(title_elem) if title_elem is not None else ""

        # Abstract
        abstract_parts: list[str] = []
        abstract_elem = article.find(".//Abstract")
        if abstract_elem is not None:
            for text_elem in abstract_elem.findall(".//AbstractText"):
                label = text_elem.get("Label", "")
                text = self._get_text_content(text_elem)
                if label:
                    abstract_parts.append(f"{label}: {text}")
                else:
                    abstract_parts.append(text)
        abstract = " ".join(abstract_parts)

        # Authors
        authors: list[str] = []
        for author in article.findall(".//AuthorList/Author"):
            last = author.findtext("LastName", default="")
            initials = author.findtext("Initials", default="")
            if last:
                authors.append(f"{last} {initials}".strip())

        # Journal
        journal = article.findtext(".//Journal/Title", default="")

        # Publication date
        year = None
        pub_date = None
        pub_date_elem = article.find(".//Journal/JournalIssue/PubDate")
        if pub_date_elem is not None:
            year_str = pub_date_elem.findtext("Year", default="")
            month_str = pub_date_elem.findtext("Month", default="1")
            day_str = pub_date_elem.findtext("Day", default="1")
            if year_str:
                year = int(year_str)
                try:
                    month = _parse_month(month_str)
                    day = int(day_str) if day_str.isdigit() else 1
                    pub_date = date(year, month, day)
                except (ValueError, TypeError):
                    pub_date = None

        # DOI
        doi = None
        for id_elem in elem.findall(".//ArticleIdList/ArticleId"):
            if id_elem.get("IdType") == "doi":
                doi = id_elem.text

        # PMC ID
        pmc_id = None
        for id_elem in elem.findall(".//ArticleIdList/ArticleId"):
            if id_elem.get("IdType") == "pmc":
                pmc_id = id_elem.text

        # Publication types
        pub_types = [
            pt.text
            for pt in article.findall(".//PublicationTypeList/PublicationType")
            if pt.text
        ]

        # MeSH terms
        mesh_terms = [
            mh.findtext("DescriptorName", default="")
            for mh in medline.findall(".//MeshHeadingList/MeshHeading")
        ]
        mesh_terms = [m for m in mesh_terms if m]

        # Keywords
        keywords = [
            kw.text
            for kw in medline.findall(".//KeywordList/Keyword")
            if kw.text
        ]

        return PubMedArticle(
            pmid=pmid,
            title=title,
            abstract=abstract,
            authors=authors,
            journal=journal,
            year=year,
            pub_date=pub_date,
            doi=doi,
            pmc_id=pmc_id,
            pub_types=pub_types,
            mesh_terms=mesh_terms,
            keywords=keywords,
        )

    @staticmethod
    def _get_text_content(elem: etree._Element) -> str:
        """Get all text content from an element, including tail text of children."""
        return "".join(elem.itertext()).strip()

    def _archive_search(
        self, query: SearchQuery, pmids: list[str]
    ) -> None:
        """Save search metadata and results for reproducibility."""
        timestamp = datetime.utcnow().isoformat()
        record = {
            "timestamp": timestamp,
            "query": query.query,
            "description": query.description,
            "min_date": query.min_date.isoformat() if query.min_date else None,
            "max_date": query.max_date.isoformat() if query.max_date else None,
            "n_results": len(pmids),
            "pmids": pmids,
        }
        filename = f"search_{timestamp.replace(':', '-')}.json"
        filepath = self.data_dir / filename
        filepath.write_text(json.dumps(record, indent=2))
        logger.info("Archived search to %s", filepath)

    def _archive_xml(self, pmids: list[str], xml_text: str) -> None:
        """Save raw XML response for reproducibility."""
        timestamp = datetime.utcnow().isoformat().replace(":", "-")
        batch_id = f"{pmids[0]}-{pmids[-1]}" if len(pmids) > 1 else pmids[0]
        filename = f"fetch_{batch_id}_{timestamp}.xml"
        filepath = self.data_dir / filename
        filepath.write_text(xml_text)


def _parse_month(month_str: str) -> int:
    """Parse a month string that may be numeric or abbreviated name."""
    if month_str.isdigit():
        return int(month_str)
    months = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4,
        "may": 5, "jun": 6, "jul": 7, "aug": 8,
        "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    }
    return months.get(month_str.lower()[:3], 1)
