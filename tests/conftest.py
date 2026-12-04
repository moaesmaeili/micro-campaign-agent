"""Shared fixtures. Everything here runs offline: no API key needed."""

import os

import pytest

os.environ.pop("ANTHROPIC_API_KEY", None)  # prove the tests never call the API


@pytest.fixture(scope="session")
def session():
    from microcohort.agent import Session
    return Session()
