"""Unit tests for resolver level hints preserved after legacy mapper retirement."""

from __future__ import annotations

from app.components.resolver import TARGET_LEVELS, guess_target_level


def test_guess_target_level_hints():
    assert guess_target_level("replaced P-205 seal") == "Equipment"
    assert guess_target_level("LDO-241 drift") == "Equipment"
    assert guess_target_level("building power outage") == "Site"
    assert guess_target_level("PLC rebooted") == "ProcessUnit"
    assert guess_target_level("routine walkthrough") is None
    assert set(TARGET_LEVELS) == {"Equipment", "SamplingPoint", "ProcessUnit", "Site", "Campaign"}
