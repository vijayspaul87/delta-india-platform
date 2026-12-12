from engine.scripts import keycheck


def test_clean_key_has_no_problems() -> None:
    assert keycheck.describe("X", "a" * 60) == []


def test_flags_quotes_spaces_cr_and_dollar() -> None:
    probs = " ".join(keycheck.describe("X", ' "ab c$d"\r'))
    assert "whitespace" in probs
    assert "\\r" in probs
    assert "quote" in probs
    assert "space" in probs
    assert "'$'" in probs


def test_main_never_prints_secret(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    secret = "S3cretValueThatMustNotAppear0123456789abcdefghijklmnopqrstuv"
    env = {
        "DELTA_TRADE_API_KEY": "KEYabcdefghijklmnopqrstuvwxyz0123",
        "DELTA_TRADE_API_SECRET": secret + "  #comment",
    }
    monkeypatch.setattr(keycheck, "_load_env_with_dotenv", lambda: env)
    code = keycheck.main()
    out = capsys.readouterr().out
    assert code == 1
    assert secret not in out
    assert "unexpected characters" in out
    assert "...0123" in out
