import multiprocessing
from unittest.mock import Mock

from argon2 import PasswordHasher, extract_parameters
from argon2.low_level import Type
import pytest

from experiments import password_batch as batch


def test_synthetic_fixture_profile_and_reproduction():
    profile = extract_parameters(batch.HASH)
    assert (profile.type, profile.version, profile.memory_cost, profile.time_cost,
            profile.parallelism, profile.salt_len, profile.hash_len) == (Type.ID, 19, 65536, 3, 4, 16, 32)
    assert PasswordHasher().hash(batch.PASSWORD, salt=batch.SALT) == batch.HASH
    assert len(batch.CASES) == len(batch.EXPECTED) == 72


@pytest.mark.parametrize("workers", [1, 2, 5, 12])
def test_partition_is_complete_balanced_and_ordered(workers):
    blocks = batch.partition(batch.CASES, workers)
    assert len(blocks) == workers
    assert tuple(pair for block in blocks for pair in block) == tuple(enumerate(batch.CASES))
    sizes = [len(block) for block in blocks]
    assert max(sizes) - min(sizes) <= 1


@pytest.mark.parametrize("workers", [0, -1, 73, True, 1.5])
def test_invalid_worker_count(workers):
    with pytest.raises(ValueError):
        batch.partition(batch.CASES, workers)


@pytest.mark.parametrize("workers", [12, 61])
def test_windows_preflight_accepts_supported_count_without_starting_work(monkeypatch, workers):
    monkeypatch.setattr(batch.sys, "platform", "win32")
    memory = Mock(return_value=batch.required_memory(workers))
    monkeypatch.setattr(batch, "available_memory", memory)
    forbidden = Mock(side_effect=AssertionError("Preflight started computation or a pool"))
    for name in ("ProcessPoolExecutor", "sequential", "parallel"):
        monkeypatch.setattr(batch, name, forbidden)
    monkeypatch.setattr(batch.sys, "argv", ["password_batch", "--workers", str(workers), "--preflight-only"])
    assert batch.main() == 0
    memory.assert_called_once_with()
    forbidden.assert_not_called()


@pytest.mark.parametrize("workers", [62, 72])
@pytest.mark.parametrize("entry", ["partition", "parallel", "cli", "preflight"])
def test_windows_limit_refuses_before_memory_or_pool(monkeypatch, capsys, workers, entry):
    monkeypatch.setattr(batch.sys, "platform", "win32")
    memory = Mock(return_value=batch.required_memory(72))
    monkeypatch.setattr(batch, "available_memory", memory)
    forbidden = Mock(side_effect=AssertionError("Invalid count reached computation or a pool"))
    monkeypatch.setattr(batch, "ProcessPoolExecutor", forbidden)
    monkeypatch.setattr(batch, "sequential", forbidden)
    if entry in ("partition", "parallel"):
        with pytest.raises(ValueError, match=r"1\.\.61.*win32"):
            if entry == "partition":
                batch.partition(batch.CASES, workers)
            else:
                batch.parallel(workers=workers)
    else:
        args = ["password_batch", "--workers", str(workers)]
        if entry == "preflight":
            args.append("--preflight-only")
        monkeypatch.setattr(batch.sys, "argv", args)
        with pytest.raises(SystemExit) as error:
            batch.main()
        assert error.value.code == 1
        assert "1..61" in capsys.readouterr().err
    memory.assert_not_called()
    forbidden.assert_not_called()


@pytest.mark.parametrize("workers", [62, 72])
def test_linux_preflight_does_not_apply_windows_limit(monkeypatch, workers):
    monkeypatch.setattr(batch.sys, "platform", "linux")
    memory = Mock(return_value=batch.required_memory(workers))
    monkeypatch.setattr(batch, "available_memory", memory)
    forbidden = Mock(side_effect=AssertionError("Preflight created a pool"))
    monkeypatch.setattr(batch, "ProcessPoolExecutor", forbidden)
    monkeypatch.setattr(batch.sys, "argv", ["password_batch", "--workers", str(workers), "--preflight-only"])
    assert len(batch.partition(batch.CASES, workers)) == workers
    assert batch.main() == 0
    memory.assert_called_once_with()
    forbidden.assert_not_called()


def test_merge_restores_order_and_checks_completeness():
    assert batch.merge((((2, False),), ((0, True), (1, False))), 3) == (True, False, False)
    for parts in [(((0, True), (0, False)),), (((1, True),),), (((0, "True"),),)]:
        with pytest.raises(ValueError):
            batch.merge(parts, 1)


def test_low_memory_refuses_before_creating_a_pool(monkeypatch):
    monkeypatch.setattr(batch, "available_memory", lambda: batch.required_memory(2) - 1)
    def forbidden_pool(**_):
        pytest.fail("Pool was created after a failed RAM preflight")
    monkeypatch.setattr(batch, "ProcessPoolExecutor", forbidden_pool)
    with pytest.raises(RuntimeError, match="RAM preflight refused p=2"):
        batch.parallel(workers=2)


def test_full_vector_matches_contract_and_workers_are_joined():
    before = {child.pid for child in multiprocessing.active_children()}
    original = batch.CASES
    assert batch.sequential() == batch.EXPECTED
    assert batch.parallel(workers=2) == batch.EXPECTED
    assert batch.CASES == original
    assert {child.pid for child in multiprocessing.active_children()} == before


def test_workers_are_joined_after_a_worker_error():
    before = {child.pid for child in multiprocessing.active_children()}
    # A deliberately malformed experiment record fails inside a spawned worker.
    with pytest.raises(ValueError):
        batch.parallel((("missing-hash",),), workers=1)
    assert {child.pid for child in multiprocessing.active_children()} == before
