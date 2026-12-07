import math

from pydantic import BaseModel, Field, field_validator


class MLRecommendationFeatures(BaseModel):
    satisfaction_vector: list[float] = Field(
        ...,
        min_length=10,
        max_length=10,
    )
    cust_segment_vector: list[float] = Field(
        ...,
        min_length=10,
        max_length=10,
    )
    tour_type_vector: list[float] = Field(
        ...,
        min_length=10,
        max_length=10,
    )

    @field_validator(
        "satisfaction_vector",
        "cust_segment_vector",
        "tour_type_vector",
    )
    @classmethod
    def _validate_values(cls, values: list[float]) -> list[float]:
        if any(
            not math.isfinite(value) or value < 0 or value > 1
            for value in values
        ):
            raise ValueError("Feature vector values must be in [0, 1].")
        return values


class RecommendationRequest(BaseModel):
    history: list[str] = Field(
        ...,
        min_length=1,
        description="Ordered travel history",
    )
    top_k: int = Field(default=5, ge=1, le=20)
    ml_features: MLRecommendationFeatures | None = None


class RecommendationItem(BaseModel):
    destination: str
    score: float
    matched_pattern_count: int
    max_support: float
    max_pattern_length: int | None = None


class MatchedItemset(BaseModel):
    itemset: str
    pattern: list[str]
    support: float
    user_count: int


class RecommendationResponse(BaseModel):
    status: str
    algorithm: str
    history: list[str]
    pattern_used: list[str]
    pattern_length: int
    fallback: bool
    recommendations: list[RecommendationItem]
    patterns_used: list[list[str]] = Field(default_factory=list)
    matched_itemsets: list[MatchedItemset] = Field(default_factory=list)