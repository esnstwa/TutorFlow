"""Control used when assessing the equivalent equal-interval mutation."""
from tests.test_schedule_mills_pz02 import assert_created, create, snapshot
from tests.test_schedule_pz02 import schedule_case


def test_equal_interval_has_explanatory_detail_and_preserves_lessons(schedule_case):
    assert_created(schedule_case, create(schedule_case))
    before = snapshot(schedule_case)
    response = create(schedule_case, start="14:00", end="14:00")
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert isinstance(detail, str)
    assert "окончание" in detail.casefold() and "позже" in detail.casefold()
    assert snapshot(schedule_case) == before
