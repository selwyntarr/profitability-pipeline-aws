from dataclasses import asdict, dataclass


@dataclass
class CanonicalProduct:
    product_id: str          # {supplier}#{ean or sku}
    name: str
    ean: str | None
    supplier: str
    source: str              # api | email | scrape
    unit_cost_gbp: float
    currency_original: str
    unit_cost_original: float
    weight_kg: float
    moq: int
    ingested_at: str         # ISO-8601

    def to_item(self) -> dict:
        return asdict(self)


@dataclass
class Reject:
    source: str
    reason: str
    row: dict

    def to_record(self) -> dict:
        return asdict(self)
