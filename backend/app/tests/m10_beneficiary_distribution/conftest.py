import pytest

from tests.m1_user_management.test_role_flows import api  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def _fresh_beneficiary_limits():
    """The public registration limit per connection is kept in memory;
    every test starts from zero."""
    from core.m10_beneficiary_distribution import limits
    limits.clear()
    yield
    limits.clear()
