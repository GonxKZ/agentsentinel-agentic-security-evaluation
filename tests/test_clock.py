from agentsentinel.clock import LogicalClock, SystemClock


def test_the_logical_clock_gives_the_same_instants_in_every_run() -> None:
    first, second = LogicalClock(1_000), LogicalClock(1_000)
    assert [first.now() for _ in range(3)] == [second.now() for _ in range(3)] == [1_001, 1_002, 1_003]


def test_the_scenario_can_move_the_time_forward() -> None:
    clock = LogicalClock(1_000)
    clock.advance(60_000)
    assert clock.now() == 61_001


def test_the_system_clock_starts_when_the_world_says_and_never_goes_back() -> None:
    clock = SystemClock(1_798_000_000_000)
    first = clock.now()
    assert 0 <= first - 1_798_000_000_000 < 60_000
    clock.advance(3_600_000)
    assert clock.now() >= first + 3_600_000
