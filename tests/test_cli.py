from leader.cli import build_parser, _cmd_ingest


def test_parser_has_three_subcommands():
    parser = build_parser()
    args = parser.parse_args(["scrape-incoming"])
    assert args.command == "scrape-incoming"
    assert args.chunk_size == 200

    args = parser.parse_args(["ingest", "--ledger-path", "x.db"])
    assert args.command == "ingest"
    assert args.ledger_path == "x.db"


def test_ingest_command_fails_fast_without_salesforce_credentials(monkeypatch, tmp_path, caplog):
    for var in ("SF_USERNAME", "SF_PASSWORD", "SF_SECURITY_TOKEN"):
        monkeypatch.delenv(var, raising=False)

    parser = build_parser()
    args = parser.parse_args(["ingest", "--ledger-path", str(tmp_path / "ledger.db")])

    result = _cmd_ingest(args)

    assert result == 1
    assert "Missing required environment variable" in caplog.text
