"""Gazetteer: landmark and local-name lookup (Backend Guide sections 5 and 9, Agent 2 step 4).

search() finds places for what a user typed, in English, Hindi or Marathi, with typos, aliases
and partial words ("dagdu" -> Dagdusheth). One SQL query over the gazetteer table:

1. Exact match first: the normalised query equals name_en, name_hi, name_mr or an alias.
   Normalising folds common Hindi/Marathi spelling variants (long/short vowels, ण/न, nukta),
   so बाणेर = बानेर and दगडुशेठ = दगडूशेठ.
2. Otherwise pg_trgm on every name and alias. Per field the match score is the mean of
     similarity(q, field)       whole-string likeness, good for typos ("hinjewdi")
     word_similarity(q, field)  best matching part of the field, good for prefixes ("dagdu")
   and a place's score is its best field. Rows below MIN_WORD_SIMILARITY on every field are
   dropped. Trigrams work on Devanagari too, so Marathi and Hindi typos match.
3. With lat/lon, nearer places get up to PROXIMITY_BONUS extra: bonus / (1 + km / 5), so a
   place 5 km away gets half. This breaks ties such as Hinjewadi Phase 1 / 2 / 3.
Order: exact, then score, then English name. Text is NFC-normalised, trimmed, lower-cased and
folded on both sides (pg_trgm itself ignores case).

The table is small (a few thousand rows per city), so scoring every row is cheaper than tuning
the trigram operators per field; the GIN indexes from the migration still serve exact lookups.
"""

from __future__ import annotations

import difflib
import unicodedata
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.common import City, Language
from app.utils.geo import haversine_m

MIN_WORD_SIMILARITY = 0.5
PROXIMITY_BONUS = 0.2
MAX_LIMIT = 20
CSV_COLUMNS = ("city", "name_en", "name_hi", "name_mr", "aliases", "kind", "lat", "lon")

# Hindi and Marathi spellings of one place differ in a few regular ways; both the query and the
# stored names are folded to one form before matching (Postgres translate() does the same in SQL):
#   long -> short vowel signs and vowels (ू ु, ी ि, ऊ उ, ई इ), retroflex ण -> न,
#   chandrabindu -> anusvara (ँ ं), English-loan vowels (ॉ ो, ॅ े, ऑ ओ), nukta dropped (ड़ ड).
FOLD_FROM = "ूीऊईणँॉॅऑ़"
FOLD_TO = "ुिउइनंोेओ"  # one shorter: nukta deleted
_FOLD = str.maketrans(FOLD_FROM[:-1], FOLD_TO, FOLD_FROM[-1])


@dataclass(frozen=True)
class GazetteerHit:
    id: int
    city: str
    name_en: str
    name_hi: str | None
    name_mr: str | None
    kind: str
    lat: float
    lon: float
    exact: bool
    score: float
    distance_m: float | None

    def name(self, lang: Language | str) -> str:
        """Display name in the requested language, English when that one is missing."""
        local = {"hi": self.name_hi, "mr": self.name_mr}.get(str(lang))
        return local or self.name_en


def normalise(value: str) -> str:
    """NFC, trimmed, single spaces, lower case, Devanagari spelling variants folded."""
    return " ".join(unicodedata.normalize("NFC", value).split()).lower().translate(_FOLD)


# --------------------------------------------------------------------------- CSV rows


def parse_row(row: dict[str, str]) -> dict[str, Any]:
    """One CSV row -> gazetteer values. Raises ValueError with the reason for a bad row."""
    missing = [
        c for c in ("city", "name_en", "kind", "lat", "lon") if not (row.get(c) or "").strip()
    ]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    city = City(row["city"].strip().lower()).value
    lat, lon = float(row["lat"]), float(row["lon"])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"bad coordinates {lat},{lon}")

    def clean(value: str | None) -> str | None:
        text_value = " ".join(unicodedata.normalize("NFC", value or "").split())
        return text_value or None

    aliases = [a for a in (clean(x) for x in (row.get("aliases") or "").split("|")) if a]
    return {
        "city": city,
        "name_en": clean(row["name_en"]),
        "name_hi": clean(row.get("name_hi")),
        "name_mr": clean(row.get("name_mr")),
        "aliases": list(dict.fromkeys(aliases)),  # de-duplicated, order kept
        "kind": row["kind"].strip().lower(),
        "lat": lat,
        "lon": lon,
    }


# --------------------------------------------------------------------------- search

_SEARCH = text(
    """
    WITH folded AS (
      SELECT g.id, g.city, g.name_en, g.name_hi, g.name_mr, g.kind, g.geom,
             lower(translate(g.name_en, :fold_from, :fold_to)) AS en,
             translate(g.name_hi, :fold_from, :fold_to) AS hi,
             translate(g.name_mr, :fold_from, :fold_to) AS mr,
             ARRAY(SELECT lower(translate(a, :fold_from, :fold_to))
                   FROM unnest(g.aliases) AS a) AS al
      FROM gazetteer g
      WHERE CAST(:city AS text) IS NULL OR g.city = CAST(:city AS text)
    ), scored AS (
      SELECT f.id, f.city, f.name_en, f.name_hi, f.name_mr, f.kind,
             ST_Y(f.geom) AS lat, ST_X(f.geom) AS lon,
             (f.en = :q OR f.hi = :q OR f.mr = :q OR :q = ANY(f.al)) AS exact,
             GREATEST(
               (similarity(:q, f.en) + word_similarity(:q, f.en)) / 2,
               COALESCE((similarity(:q, f.hi) + word_similarity(:q, f.hi)) / 2, 0),
               COALESCE((similarity(:q, f.mr) + word_similarity(:q, f.mr)) / 2, 0),
               COALESCE((SELECT max((similarity(:q, a) + word_similarity(:q, a)) / 2)
                         FROM unnest(f.al) AS a), 0)
             ) AS match,
             GREATEST(
               word_similarity(:q, f.en),
               COALESCE(word_similarity(:q, f.hi), 0),
               COALESCE(word_similarity(:q, f.mr), 0),
               COALESCE((SELECT max(word_similarity(:q, a)) FROM unnest(f.al) AS a), 0)
             ) AS best_word,
             CASE WHEN CAST(:lat AS float8) IS NULL THEN NULL ELSE
               ST_Distance(f.geom::geography,
                           ST_SetSRID(ST_MakePoint(CAST(:lon AS float8), :lat), 4326)::geography)
             END AS distance_m
      FROM folded f
    )
    SELECT *, match + COALESCE(CAST(:bonus AS float8) / (1 + distance_m / 5000.0), 0) AS score
    FROM scored
    WHERE exact OR best_word >= CAST(:min_word AS float8)
    ORDER BY exact DESC, score DESC, name_en
    LIMIT :limit
    """
)


GENERIC_PLACE_TOKENS = frozenset(
    {
        "college",
        "school",
        "institute",
        "university",
        "hospital",
        "station",
        "chowk",
        "road",
        "rd",
        "marg",
        "nagar",
        "society",
        "sector",
        "phase",
        "stop",
        "gate",
        "temple",
        "mandir",
        "mall",
        "park",
        "garden",
        "colony",
        "wadi",
        "peth",
        "vihar",
        "bridge",
        "corner",
        "depot",
        "stand",
        "bus",
        "metro",
        "train",
    }
)


SQLITE_MIN_TOKEN_SIMILARITY = 0.68


def _sqlite_similarity(q: str, field: str | None) -> tuple[float, float]:
    """Return (match_mean, best_word) mimicking pg_trgm similarity + word_similarity."""
    if not field:
        return 0.0, 0.0
    f = normalise(field)
    if not f:
        return 0.0, 0.0
    if q == f:
        return 1.0, 1.0
    tokens = f.split()
    q_tokens = q.split()
    specific_q = [t for t in q_tokens if t not in GENERIC_PLACE_TOKENS and len(t) >= 2]
    if len(q_tokens) >= 2 and specific_q:
        best_specific = max(
            (
                difflib.SequenceMatcher(None, qt, ft).ratio()
                for qt in specific_q
                for ft in tokens
            ),
            default=0.0,
        )
        if best_specific < SQLITE_MIN_TOKEN_SIMILARITY and all(qt not in f for qt in specific_q):
            return 0.0, 0.0
    whole = difflib.SequenceMatcher(None, q, f).ratio()
    if q in f:
        word = max(0.85, len(q) / max(len(f), 1))
    else:
        best_tok = max(
            (difflib.SequenceMatcher(None, q, tok).ratio() for tok in tokens),
            default=0.0,
        )
        if best_tok < SQLITE_MIN_TOKEN_SIMILARITY and whole < SQLITE_MIN_TOKEN_SIMILARITY:
            return 0.0, 0.0
        word = max(whole, best_tok)
    return (whole + word) / 2.0, word


async def _search_sqlite(
    session: AsyncSession,
    q: str,
    *,
    city: City | str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    limit: int = 8,
) -> list[GazetteerHit]:
    from app.data.models import GazetteerEntry
    from app.data.sqlite_compat import parse_wkt_point

    stmt = select(GazetteerEntry)
    if city is not None:
        stmt = stmt.where(GazetteerEntry.city == City(city).value)
    rows = list(await session.scalars(stmt))
    hits: list[GazetteerHit] = []
    for r in rows:
        coords = parse_wkt_point(r.geom)
        if coords is None:
            continue
        rlat, rlon = coords
        candidates = [r.name_en, r.name_hi, r.name_mr, *(r.aliases or [])]
        exact = any(normalise(c) == q for c in candidates if c)
        sims = [_sqlite_similarity(q, c) for c in candidates if c]
        match = max((m for m, _ in sims), default=0.0)
        best_word = max((w for _, w in sims), default=0.0)
        if not exact and best_word < MIN_WORD_SIMILARITY:
            continue
        dist = haversine_m(lat, lon, rlat, rlon) if lat is not None and lon is not None else None
        bonus = PROXIMITY_BONUS / (1.0 + dist / 5000.0) if dist is not None else 0.0
        hits.append(
            GazetteerHit(
                id=r.id,
                city=r.city,
                name_en=r.name_en,
                name_hi=r.name_hi,
                name_mr=r.name_mr,
                kind=r.kind,
                lat=rlat,
                lon=rlon,
                exact=exact,
                score=round(match + bonus, 3),
                distance_m=dist,
            )
        )
    hits.sort(key=lambda h: (not h.exact, -h.score, h.name_en))
    return hits[: max(1, min(limit, MAX_LIMIT))]


async def search(
    session: AsyncSession,
    query: str,
    *,
    city: City | str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    limit: int = 8,
) -> list[GazetteerHit]:
    """Places matching `query`, best first. lat and lon are used together or not at all."""
    q = normalise(query)
    if not q:
        return []
    if (lat is None) != (lon is None):
        raise ValueError("give lat and lon together")
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "sqlite":
        return await _search_sqlite(session, q, city=city, lat=lat, lon=lon, limit=limit)
    rows = await session.execute(
        _SEARCH,
        {
            "q": q,
            "fold_from": FOLD_FROM,
            "fold_to": FOLD_TO,
            "city": City(city).value if city is not None else None,
            "lat": lat,
            "lon": lon,
            "bonus": PROXIMITY_BONUS,
            "min_word": MIN_WORD_SIMILARITY,
            "limit": max(1, min(limit, MAX_LIMIT)),
        },
    )
    return [
        GazetteerHit(
            id=r.id,
            city=r.city,
            name_en=r.name_en,
            name_hi=r.name_hi,
            name_mr=r.name_mr,
            kind=r.kind,
            lat=float(r.lat),
            lon=float(r.lon),
            exact=bool(r.exact),
            score=round(float(r.score), 3),
            distance_m=None if r.distance_m is None else float(r.distance_m),
        )
        for r in rows
    ]


# --------------------------------------------------------------------------- loading

_EXISTING = text("SELECT id, city, lower(name_en) AS key FROM gazetteer WHERE city = ANY(:cities)")
_INSERT = text(
    """
    INSERT INTO gazetteer (city, name_en, name_hi, name_mr, aliases, kind, geom)
    VALUES (:city, :name_en, :name_hi, :name_mr, :aliases, :kind,
            ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
    """
)
_UPDATE = text(
    """
    UPDATE gazetteer SET name_en = :name_en, name_hi = :name_hi, name_mr = :name_mr,
           aliases = :aliases, kind = :kind, geom = ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)
    WHERE id = :id
    """
)


async def upsert(session: AsyncSession, records: list[dict[str, Any]]) -> tuple[int, int]:
    """Insert or update by (city, lower(name_en)); safe to re-run. Returns (inserted, updated).

    The caller owns the transaction. A later row with the same key wins.
    """
    latest = {(r["city"], r["name_en"].lower()): r for r in records}
    cities = sorted({city for city, _ in latest})
    rows = await session.execute(_EXISTING, {"cities": cities})
    existing = {(r.city, r.key): r.id for r in rows}
    inserts = [r for k, r in latest.items() if k not in existing]
    updates = [{**r, "id": existing[k]} for k, r in latest.items() if k in existing]
    if inserts:
        await session.execute(_INSERT, inserts)
    if updates:
        await session.execute(_UPDATE, updates)
    return len(inserts), len(updates)
