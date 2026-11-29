from audience import demo


def test_demo_runs_offline(capsys, monkeypatch):
    # Any attempt to reach a hosted model would need credentials; the default path must not.
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    demo.main(["--members", "1500", "--brief", "Launch our new monitor in DE and JP"])
    out = capsys.readouterr().out
    assert "Markets: DE, JP" in out
    assert "Product line: monitor" in out
    assert "reachable" in out
    assert "small" in out or "healthy" in out
    assert "Marketer> want other card 3" in out
    assert "adjusted by the marketer: 'only the last 30 days'" in out
    assert out.rstrip().endswith("Agent> Accepted.")
