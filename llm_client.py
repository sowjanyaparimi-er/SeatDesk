import os

from pydantic import ValidationError

from mock_llm import mock_parse_trip_request
from schemas import TripQuery


def extract_trip_query(text: str) -> TripQuery:
    mode = os.getenv("LLM_MODE", "mock").lower()
    if mode != "mock":
        raise ValueError(f"Unsupported LLM_MODE: {mode}")

    response = mock_parse_trip_request(text)
    if not isinstance(response, str) or not response.strip():
        raise ValueError("Mock parser returned an empty response")

    try:
        return TripQuery.model_validate_json(response)
    except ValidationError as exc:
        raise ValueError("Mock parser returned invalid trip query JSON") from exc
