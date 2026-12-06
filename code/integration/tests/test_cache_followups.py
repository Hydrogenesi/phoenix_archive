"""Follow-ups from review of the waltz cache fix."""
from code.integration.cache import CachedThreeFingerWaltz
from code.phoenix.operators import IM_ME


def test_completed_call_keeps_cache_keys_and_counts_a_miss():
    waltz = CachedThreeFingerWaltz()
    waltz([{"name": "test"}])
    before = waltz.cache_stats()["waltz_cache_misses"]
    again = waltz([{"name": "test"}])
    assert again["status"] == "ALREADY_COMPLETE"
    assert again["from_cache"] is False and again["cache_hit"] is False
    assert waltz.cache_stats()["waltz_cache_misses"] == before + 1


def test_reversed_waltz_does_not_replay_stale_cache():
    waltz = CachedThreeFingerWaltz()
    first = waltz([{"name": "test"}])
    assert first["status"] == "WALTZ_COMPLETE"
    assert waltz.reverse_waltz()["status"] == "REVERSED"
    again = waltz([{"name": "test"}])
    assert again["from_cache"] is False
    assert waltz.is_complete() == (again["status"] == "WALTZ_COMPLETE")


def test_identity_recursion_serializes_with_metadata():
    import json
    out = json.loads(json.dumps(IM_ME().recurse("self", depth=2).to_dict()))
    assert out["sequence"] == ["IM(self)", "ME(self)", "IM(self)", "ME(self)"]
    assert out["depth"] == 2 and out["pattern"] == "observer_observed_recursion"
