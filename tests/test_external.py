from dataclasses import replace

import pytest

from faultline.external import ChargeRecord, compare_charges


@pytest.mark.parametrize(
    ("change", "failed"),
    [
        ({}, set()),
        ({"currency": "eur"}, {"currency"}),
        ({"amount": 5000}, {"amount"}),
        ({"status": "pending"}, {"status"}),
        ({"charge_id": "other"}, {"charge_id"}),
    ],
)
def test_external_charge_observation_checks_each_field(change, failed):
    expected = ChargeRecord("ch_fixture", 4999, "usd", "succeeded")
    results = compare_charges([replace(expected, **change)], expected)
    assert {field for field, passed in results.items() if not passed} == failed


def test_external_charge_observation_does_not_hide_duplicate_rows():
    expected = ChargeRecord("ch_fixture", 4999, "usd", "succeeded")
    assert not compare_charges([expected, expected], expected)["charge_count"]
