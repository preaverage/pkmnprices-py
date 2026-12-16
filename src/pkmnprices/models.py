from __future__ import annotations

import dataclasses
import types as _types
from collections.abc import Sequence
from pathlib import Path
from typing import (
    Any,
    Generic,
    Literal,
    TypeVar,
    Union,
    get_args,
    get_origin,
    get_type_hints,
)

from .errors import RateLimitInfo

Currency = Literal["USD", "EUR"]
# Where a market price comes from. eBay is not a price source: its sold comps
# are individual sales, served by the eBay listings methods only.
PriceSource = Literal["tcgplayer", "cardmarket"]
HealthStatus = Literal["healthy", "degraded", "unreachable"]

# Whether a sold comp describes one card alone. A variant and its base card can
# map to a single source product page, and when they do both serve the same
# sales, with titles describing whichever printing the seller actually sold.
#
#   exact    the source page belongs to this card and no other
#   shared   the sale appears under another card too, and its title may
#            describe that printing; it prices the group, not this entity
#   unknown  no printing is recorded for this comp: it was collected before
#            printings were recorded, or its title did not narrow the sale
#            to one printing
ListingAttribution = Literal["exact", "shared", "unknown"]

# How an eBay comp sold. fixed_price includes listings that allowed offers but
# sold at the listed price. For best_offer_accepted, price is what the buyer
# paid.
SaleType = Literal["auction", "fixed_price", "best_offer_accepted"]

# The grade_qualifier filter on card eBay comps. pristine is a CGC Pristine 10,
# black_label a BGS Black Label 10, and none the tier with no name of its own
# (a plain CGC or BGS 10, and every other grade). none also returns comps
# whose tier was never recorded.
GradeQualifierFilter = Literal["pristine", "black_label", "none"]

# The seller_country and exclude_seller_country filters: ISO 3166-1 alpha-2
# codes as a list or a comma-separated string ("US,JP"), at most 30.
Countries = str | Sequence[str]

# TCGplayer offers carry a shipping price, so they can be ordered by what a
# buyer actually pays. price_asc / price_desc order by item price alone;
# total_asc / total_desc order by price + shipping_price, which is how
# TCGplayer's own site orders offers, so total_asc puts the true cheapest
# offer first. A cursor is bound to the sort family it was issued under, and
# min_price / max_price filter item price under every sort.
TcgplayerSort = Literal["price_asc", "price_desc", "total_asc", "total_desc"]

# TCGplayer listings come back as "standard" listings unless listing_type asks
# otherwise. A "custom" listing has the seller's own title and photos
# (custom_title) and often sells something else: an opened box, a graded copy,
# another language's printing. "all" returns both.
TcgplayerListingType = Literal["standard", "custom", "all"]

_hints_cache: dict[type, dict[str, Any]] = {}


def _hints(cls: type) -> dict[str, Any]:
    if cls not in _hints_cache:
        _hints_cache[cls] = get_type_hints(cls)
    return _hints_cache[cls]


def _coerce(tp: Any, value: Any) -> Any:
    if value is None:
        return None

    origin = get_origin(tp)

    if origin is Union or origin is _types.UnionType:
        inner = next((arg for arg in get_args(tp) if arg is not type(None)), None)
        return _coerce(inner, value) if inner is not None else value

    if origin in (list, tuple):
        args = get_args(tp)
        inner = args[0] if args else Any
        return [_coerce(inner, item) for item in value]

    if origin is dict:
        args = get_args(tp)
        inner = args[1] if len(args) == 2 else Any
        return {key: _coerce(inner, item) for key, item in value.items()}

    if isinstance(tp, type) and dataclasses.is_dataclass(tp):
        return _build(tp, value)

    return value


def _build(cls: type, data: dict[str, Any]) -> Any:
    hints = _hints(cls)
    kwargs = {
        field.name: _coerce(hints[field.name], data[field.name]) if field.name in data else None
        for field in dataclasses.fields(cls)
    }
    return cls(**kwargs)


class Model:
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Any:
        return _build(cls, data)


@dataclasses.dataclass
class SetRef(Model):
    id: int
    name: str


@dataclasses.dataclass
class Set(Model):
    id: int
    # None for sets with no TCGplayer group, e.g. German and Spanish sets.
    tcg_player_id: int | None
    name: str
    language: str
    card_count: int | None


@dataclasses.dataclass
class Price(Model):
    source: PriceSource
    currency: Currency
    condition: str | None
    variant: str | None
    market_price: float | None
    created_at: str


@dataclasses.dataclass
class CardSummary(Model):
    id: int
    # None for cards with no TCGplayer product, e.g. German and Spanish cards.
    tcg_player_id: int | None
    name: str
    image_url: str | None
    number: str | None
    total_set_number: str | None
    rarity: str | None
    # Foil pattern of this printing, e.g. "Poke Ball Pattern", "Cosmos Holo".
    pattern: str | None
    # Stamp or promotional release, e.g. "GYM", "Costco Exclusive".
    stamp: str | None
    # Number printed inside the stamp (Battle Academy decks), e.g. "15".
    stamp_number: str | None
    # How this copy was handed out, e.g. "Staff".
    distribution: str | None
    # Result a prize copy was awarded for, e.g. "1st Place", "Top 16".
    placement: str | None
    artist: str | None
    hp: int | None
    set: SetRef


@dataclasses.dataclass
class Card(CardSummary):
    cardmarket_url: str | None = None
    cardmarket_product_id: int | None = None
    # Cardmarket's "Available items" count for the product: every language,
    # condition and printing together, so an English card and its German or
    # Spanish print share one number. None when the card has no Cardmarket
    # mapping or the count has not been read yet.
    cardmarket_available_items: int | None = None
    stage: str | None = None
    card_type: str | None = None
    weakness: str | None = None
    resistance: str | None = None
    retreat_cost: int | None = None
    energy_type: list[str] | None = None
    ability: str | None = None
    flavor_text: str | None = None
    attacks: list[str] = dataclasses.field(default_factory=list)
    prices: list[Price] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class PriceHistoryPoint(Model):
    date: str
    source: PriceSource
    currency: Currency
    condition: str | None
    variant: str | None
    avg: float | None
    low: float | None
    high: float | None


@dataclasses.dataclass
class MarkerCount(Model):
    # The value as it appears on cards and as the filter expects it.
    value: str
    cards: int


# Every value the pattern, stamp, distribution and placement card filters
# accept, most common first.
@dataclasses.dataclass
class CardMarkers(Model):
    patterns: list[MarkerCount]
    stamps: list[MarkerCount]
    distributions: list[MarkerCount]
    placements: list[MarkerCount]


# One day of eBay sold comps for a card, per currency, variant and graded.
@dataclasses.dataclass
class SalesVolumePoint(Model):
    date: str
    currency: Currency
    # Printing the sales were filed under. None when the listing title did not
    # narrow the sale to one printing; keep that bucket apart from named ones.
    variant: str | None
    # A slab (a grader or grade is recorded) as against a raw card.
    graded: bool
    # Sold comps that day, every one of them.
    sales: int
    # Sales that went into `median`: all of them except accepted Best Offers,
    # whose listed price can differ from what the buyer paid.
    priced_sales: int
    median: float | None


# One grader's counts for one printing.
@dataclasses.dataclass
class GraderPopulation(Model):
    total: int
    # Copies at this grader's gem grade or higher.
    gems: int
    # `gems` as a percentage of `total`, two decimals.
    gem_rate: float
    # Copies at each numeric grade. Keys are "1" to "10" with halves as "8.5".
    # BGS has no plain "10", only pristine and black_label.
    grades: dict[str, int]
    # 10 Pristine. None for a grader that does not issue it (PSA).
    pristine: int | None
    # BGS Black Label or CGC Perfect 10. None for a grader with neither.
    black_label: int | None
    authentic: int
    # CGC's "Authentic Altered". None for the other graders.
    altered: int | None
    # Copies graded with a qualifier (PSA's OC, MK, ST and so on).
    qualified: int
    # The last day this grader's count changed, as YYYY-MM-DD.
    last_population_change: str | None
    # The grader's own population report page for the set.
    pop_report_url: str | None
    # PSA's spec number for the card. None for other graders.
    spec_id: str | None
    # How the grader names the card in its own report.
    description: str


# How many copies of one printing PSA, BGS, SGC and CGC have graded.
@dataclasses.dataclass
class VariantPopulation(Model):
    # The variant as it appears in price rows, e.g. "Reverse Holofoil".
    variant: str
    # Every graded copy across all graders, authentic and qualified included.
    total_population: int
    # Copies at each grader's gem grade or higher: PSA 10, BGS 9.5 and up.
    total_gems: int
    # total_gems as a percentage of total_population, two decimals. None when
    # nothing has been graded.
    gem_rate: float | None
    # Copies at each numeric grade, summed across graders. Keys are "1" to "10"
    # with halves as "8.5". A grade nobody issued is absent, not zero.
    grades: dict[str, int]
    # 10 Pristine across BGS, CGC and SGC. Above a plain 10, not in `grades`.
    pristine: int
    # BGS Black Label and CGC Perfect 10, summed. Above Pristine.
    black_label: int
    # Graded authentic without a numeric grade.
    authentic: int
    # For each key in `grades`, the percentage of numerically graded copies
    # that graded higher. percent_higher["8.5"] is the share that came back a
    # 9 or better, the usual input to a grading ROI estimate.
    percent_higher: dict[str, float]
    # Each grader's own counts, keyed "PSA", "BGS", "SGC", "CGC". A grader with
    # no copies of this printing on record is absent.
    graders: dict[str, GraderPopulation]
    # The last day any grader's count changed, as YYYY-MM-DD.
    last_population_change: str | None
    # When these counts were last refreshed.
    updated_at: str


# Graded populations for one card. A variant that could not be tied to
# population records is left out, so `variants` can be shorter than the card's
# variant list, or empty. An empty list is not a population of zero.
@dataclasses.dataclass
class CardPopulation(Model):
    card_id: int
    variants: list[VariantPopulation]


@dataclasses.dataclass
class EbayListing(Model):
    id: int
    title: str
    price: float
    grader: str | None
    # Grades are strings and include halves ("9.5", "1.5"), so grade="9"
    # matches PSA 9 and not BGS 9.5.
    grade: str | None
    # Which tier of `grade` this is, when the grader issues more than one at
    # that number: "Pristine" for a CGC 10 that is not a Gem Mint, "Black
    # Label" for a BGS 10 that is not a plain 10. A Pristine ten sells well
    # above a Gem Mint ten. None for the tier with no name of its own, which
    # is nearly every comp, and for comps collected before the tier was
    # recorded. grade="10" still matches every tier; split them on this, or
    # pass the grade_qualifier filter.
    grade_qualifier: str | None
    # The printing this comp was collected under, e.g. "Holofoil".
    variant: str | None
    attribution: ListingAttribution
    sold_at: str
    # When we collected the sale, which is not when it sold: collection runs
    # regularly bring in sales that are weeks old. This is the field to
    # checkpoint on when polling `since`.
    ingested_at: str
    listing_url: str | None
    # The currency of `price`, per comp: USD for ebay.com, EUR for German and
    # Spanish card comps from ebay.de and ebay.es. Sealed comps are always USD.
    currency: Currency
    # The seller's location as an uppercase ISO 3166-1 alpha-2 code, such as
    # "US" or "JP". Puerto Rico is "PR". None when the location is unknown,
    # which covers older comps, some comps mirrored from PriceCharting, and
    # locations that don't match a country. Always None on sealed comps.
    seller_country: str | None
    # None for comps collected before the field existed, comps mirrored from
    # PriceCharting, and sealed comps. Older accepted offers can still carry
    # the list price in `price` with nothing marking them, so pass every
    # sale_type value as a filter to leave the None rows out.
    sale_type: SaleType | None
    # When a field of this comp last changed after it went in: a corrected
    # grade, price, sale type, printing or title, or a move to the card it was
    # for. None when nothing has changed since corrections began being recorded
    # on 2026-10-20, and on every sealed comp. A correction never moves
    # ingested_at, so a `since` poll does not return it. Poll `updated_since`
    # and replace your copy by id.
    updated_at: str | None


@dataclasses.dataclass
class CardmarketListing(Model):
    id: int
    article_id: int | None
    price: float
    variant: str
    condition: str | None
    seller: str | None
    quantity: int | None
    language: str | None
    comment: str | None
    updated_at: str
    # Cardmarket's per-listing special attributes. Any of these being True
    # means the offer is real but does not contribute to the card's market
    # price: a signed and altered Near Mint copy at EUR 200 must not set the
    # Near Mint price of a card whose clean copies sell for EUR 3,800, and a
    # slab is priced for the slab rather than for the card. So the cheapest
    # row from cardmarket() is not necessarily the card's market_price. Filter
    # these out before deriving a price of your own, along with `opened` and
    # any row whose `sell_count` is 0. The graded, signed, altered and opened
    # filters do it server-side.
    signed: bool
    altered: bool
    graded: bool
    # Slab details, named to match the graded eBay sale shape so "PSA 10"
    # reads the same whichever source it came from. None unless graded is
    # True, and possibly None even then: Cardmarket flags a slab without
    # always naming the grader, and these are read from free-text comments.
    grader: str | None
    grade: str | None
    # The offer's own seller says the item is not sealed: an opened wrapper,
    # or a display missing its shrink. Sealed products only; always False on a
    # card listing, where the distinction does not exist. Same treatment as
    # signed/altered/graded: a real offer, excluded from the market price. A
    # Jungle booster pack whose every other offer sits between EUR 799 and
    # EUR 950 carries one at EUR 10.00 reading "Not Sealed (open, just the
    # booster)". That is a real price for an opened pack, not a EUR 10 booster
    # pack.
    opened: bool
    # The seller's completed sales, as Cardmarket reports them. This is why a
    # market_price can sit ABOVE the cheapest listing you can see: an offer
    # from a seller with no completed sales does not set a price.
    #
    # None is not zero. None means no count was recorded for this row; 0 means
    # Cardmarket reports the seller as having sold nothing. If you are
    # reimplementing the price rule, treat only 0 as disqualifying.
    sell_count: int | None
    # The seller's location as an uppercase ISO 3166-1 alpha-2 code, such as
    # "IT" or "DE", read from the offer's item-location flag. Same meaning as
    # seller_country on eBay comps. None for offers scraped before the field
    # existed, offers that show no location, and unmatched countries.
    seller_country: str | None
    # The photo the seller uploaded with this offer, at full size, which can be
    # several megabytes, and a small version of it for lists. Both None when
    # there is none. They can return 404 once the offer is gone from Cardmarket.
    # The photo belongs to the seller: show it with the offer, and don't store
    # or reuse it.
    image_url: str | None
    image_thumbnail_url: str | None


@dataclasses.dataclass
class TcgplayerListing(Model):
    id: int
    listing_id: int | None
    printing: str
    condition: str | None
    language: str | None
    price: float
    shipping_price: float | None
    seller_name: str | None
    seller_id: str | None
    seller_rating: float | None
    seller_sales: str | None
    quantity: int | None
    listing_type: str | None
    direct_seller: bool | None
    gold_seller: bool | None
    verified_seller: bool | None
    custom_title: str | None
    # When this listing's own fields last changed. Not a freshness signal: an
    # offer live and unchanged for a month keeps a month-old value however
    # recently it was confirmed. Read snapshot_at for that.
    updated_at: str
    # When this product's listings were last confirmed against TCGplayer. The
    # same for every row in a response, since a snapshot replaces a product's
    # listings wholesale. None if no successful snapshot has been recorded.
    snapshot_at: str | None


@dataclasses.dataclass
class SealedSummary(Model):
    id: int
    tcg_player_id: int | None
    name: str
    image_url: str | None
    set: SetRef


@dataclasses.dataclass
class Sealed(SealedSummary):
    cardmarket_url: str | None = None
    cardmarket_product_id: int | None = None
    # Cardmarket's "Available items" count for the product, all languages
    # together. It can be higher than what sealed.listings.cardmarket returns,
    # which holds only the offers in the set's own language. None until the
    # product is mapped and the count has been read.
    cardmarket_available_items: int | None = None
    prices: list[Price] = dataclasses.field(default_factory=list)
    # The product's UPC/EAN codes as 13-digit GTINs. Empty when none are
    # recorded.
    barcodes: list[str] = dataclasses.field(default_factory=list)


# GET /v1/quota. The figures are for the whole account: all keys share one
# allowance and one balance.
@dataclasses.dataclass
class Quota(Model):
    plan: str
    # The daily allowance.
    credits_limit: int
    # Spent today across all keys, prepaid credits included.
    credits_used: int
    # Left in today's allowance.
    credits_remaining: int
    # Prepaid credits. 0 when the account holds none.
    credits_balance: int
    # Seconds until the allowance refills at 00:00 UTC.
    credits_reset: int
    # When the allowance refills, RFC 3339 in UTC.
    resets_at: str
    # The response's credit and rate headers.
    rate_limit: RateLimitInfo = dataclasses.field(default_factory=RateLimitInfo)


@dataclasses.dataclass
class Health(Model):
    status: HealthStatus
    database: str
    # Server time this check ran. Tells a live response from a cached one.
    timestamp: str
    # Deployed API version.
    version: str


# The catalog export, written to disk by cards.export().
@dataclasses.dataclass
class CardsExport:
    # Where the file was written.
    path: Path
    # The server's name for the file, e.g. "pkmnprices-cards-2026-10-26.csv.gz".
    filename: str | None
    # Downloads left today. Each account gets two per UTC day.
    downloads_remaining: int | None


@dataclasses.dataclass
class PageInfo(Model):
    page: int
    per_page: int
    total: int
    total_pages: int
    # Set on the set, card and sealed lists, which also page by keyset. Pass it
    # as `cursor` to read the next page without an offset. None on the last
    # page, and on price-sorted or price-filtered lists, which only page by
    # number.
    next_cursor: str | None = None


@dataclasses.dataclass
class CursorInfo(Model):
    has_more: bool
    next_cursor: str | None
    count: int


T = TypeVar("T")


@dataclasses.dataclass
class Page(Generic[T]):
    data: list[T]
    pagination: PageInfo


@dataclasses.dataclass
class CursorPage(Generic[T]):
    data: list[T]
    pagination: CursorInfo
