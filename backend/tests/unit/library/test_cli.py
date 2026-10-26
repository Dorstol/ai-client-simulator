from __future__ import annotations

from pathlib import Path
from types import TracebackType

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from src.cli.library_sync import main

from tests.unit.library.conftest import WriteOrder


class SessionContext:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def __aenter__(self) -> AsyncSession:
        return self.session

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


async def test_cli_prints_sync_result(
    tmp_path: Path,
    write_order: WriteOrder,
    db_session: AsyncSession,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_order(tmp_path)

    code = await main([str(tmp_path)], lambda: SessionContext(db_session))

    assert code == 0
    assert "inserted=1 updated=0 unchanged=0 deactivated=0" in capsys.readouterr().out


async def test_cli_exits_non_zero_on_validation_error(
    tmp_path: Path,
    write_order: WriteOrder,
    db_session: AsyncSession,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_order(tmp_path, gotchas=[])

    code = await main([str(tmp_path)], lambda: SessionContext(db_session))

    assert code == 1
    assert "order.yaml" in capsys.readouterr().err


async def test_cli_refuses_empty_directory_with_active_rows(
    tmp_path: Path,
    write_order: WriteOrder,
    db_session: AsyncSession,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    write_order(source)
    await main([str(source)], lambda: SessionContext(db_session))
    empty = tmp_path / "empty"
    empty.mkdir()
    capsys.readouterr()

    code = await main([str(empty)], lambda: SessionContext(db_session))

    assert code == 1
    assert "--allow-empty" in capsys.readouterr().err


async def test_cli_allow_empty_deactivates(
    tmp_path: Path,
    write_order: WriteOrder,
    db_session: AsyncSession,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    write_order(source)
    await main([str(source)], lambda: SessionContext(db_session))
    empty = tmp_path / "empty"
    empty.mkdir()
    capsys.readouterr()

    code = await main([str(empty), "--allow-empty"], lambda: SessionContext(db_session))

    assert code == 0
    assert "deactivated=1" in capsys.readouterr().out
