from __future__ import annotations

import json
import os
import sys
import textwrap
from pathlib import Path

import pytest
from src.modules.delivery.auto_checker import LighthouseRunner
from src.modules.delivery.schemas import LighthouseScores

URL = "https://site.example/"
PROXY_URL = "http://127.0.0.1:41234"
REPORT = {
    "categories": {
        "performance": {"score": 0.91},
        "accessibility": {"score": 1},
        "best-practices": {"score": 0.784},
        "seo": {"score": None},
    }
}


def fake_lighthouse(tmp_path: Path, body: str) -> tuple[str, ...]:
    script = tmp_path / "fake_lighthouse.py"
    script.write_text(textwrap.dedent(body))
    return (sys.executable, str(script))


async def test_parses_category_scores(tmp_path: Path) -> None:
    command = fake_lighthouse(
        tmp_path,
        f"""
        import sys
        sys.stdout.write({json.dumps(json.dumps(REPORT))})
        """,
    )

    scores = await LighthouseRunner(command).run(URL, PROXY_URL)

    assert scores == LighthouseScores(
        performance=91, accessibility=100, best_practices=78, seo=None
    )


async def test_routes_lighthouse_chrome_through_the_guarded_proxy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-must-not-leak")
    dump = tmp_path / "invocation.json"
    command = fake_lighthouse(
        tmp_path,
        f"""
        import json, os, sys
        with open({str(dump)!r}, "w") as out:
            json.dump({{"argv": sys.argv[1:], "env": dict(os.environ)}}, out)
        sys.stdout.write({json.dumps(json.dumps(REPORT))})
        """,
    )

    await LighthouseRunner(command).run(URL, PROXY_URL, chrome_path="/opt/chromium")

    invocation = json.loads(dump.read_text())
    argv: list[str] = invocation["argv"]
    assert argv[0] == URL
    assert "--output=json" in argv
    assert "--quiet" in argv
    [chrome_flags] = [arg for arg in argv if arg.startswith("--chrome-flags=")]
    assert "--headless" in chrome_flags
    assert f"--proxy-server={PROXY_URL}" in chrome_flags
    assert "--proxy-bypass-list=<-loopback>" in chrome_flags
    env: dict[str, str] = invocation["env"]
    assert "ANTHROPIC_API_KEY" not in env
    assert env["CHROME_PATH"] == "/opt/chromium"


async def test_missing_binary_returns_none() -> None:
    runner = LighthouseRunner(("/nonexistent/bin/npx", "--no-install", "lighthouse"))

    assert await runner.run(URL, PROXY_URL) is None


@pytest.mark.parametrize(
    "body",
    [
        "import sys; sys.exit(1)",
        "import sys; sys.stdout.write('not json')",
        "import sys; sys.stdout.write('{\"categories\": {}}')",
        "import sys; sys.stdout.write('[1, 2]')",
        'import sys; sys.stdout.write(\'{"categories": {"seo": {"score": 7}}}\')',
    ],
)
async def test_failures_return_none(tmp_path: Path, body: str) -> None:
    assert await LighthouseRunner(fake_lighthouse(tmp_path, body)).run(URL, PROXY_URL) is None


async def test_oversized_output_returns_none(tmp_path: Path) -> None:
    command = fake_lighthouse(tmp_path, "import sys; sys.stdout.write('x' * 50000)")

    runner = LighthouseRunner(command, max_output_bytes=10000)

    assert await runner.run(URL, PROXY_URL) is None


async def test_timeout_kills_the_process_and_returns_none(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    command = fake_lighthouse(
        tmp_path,
        f"""
        import os, time
        with open({str(pid_file)!r}, "w") as out:
            out.write(str(os.getpid()))
        time.sleep(60)
        """,
    )

    scores = await LighthouseRunner(command, timeout_seconds=1.0).run(URL, PROXY_URL)

    assert scores is None
    pid = int(pid_file.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
