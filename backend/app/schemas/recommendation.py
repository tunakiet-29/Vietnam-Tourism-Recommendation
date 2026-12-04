from pydantic import BaseModel, Field


class RecommendationRequest(BaseModel):
    history: list[str] = Field(
        ...,
        min_length=1,
        description="Ordered travel history",
    )
    top_k: int = Field(default=5, ge=1, le=20)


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