from typing import Literal

from pydantic import BaseModel


RecommendationMethod = Literal["euclidean", "fallback", "ml"]


class RecommendationMethodUpdate(BaseModel):
    method: RecommendationMethod


class RecommendationMethodResponse(BaseModel):
    method: RecommendationMethod
    label: str
    available: bool = True
    ml_available: bool = False
