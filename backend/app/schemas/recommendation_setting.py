from typing import Literal

from pydantic import BaseModel


RecommendationMethod = Literal["euclidean", "fallback"]


class RecommendationMethodUpdate(BaseModel):
    method: RecommendationMethod


class RecommendationMethodResponse(BaseModel):
    method: RecommendationMethod
    label: str
