"""Follow-up for the explicit cancelled status omitted from the frozen suite."""
from tests.test_schedule_mills_pz02 import assert_created, create
from tests.test_schedule_pz02 import schedule_case


def test_create_preserves_explicit_cancelled_status(schedule_case):
    response = create(schedule_case, status="cancelled")
    assert_created(schedule_case, response, status="cancelled")
