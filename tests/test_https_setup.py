import subprocess
from pathlib import Path

import https_setup


ADDRESS = "240e:1234::ca59"


def mock_certificate(monkeypatch, remaining):
    monkeypatch.setattr(
        https_setup, "certificate_lifetime",
        lambda cert, key, address: remaining if cert.is_file() and key.is_file() else 0,
    )


def test_first_start_requests_certificate_for_selected_ipv6(tmp_path, monkeypatch):
    answers = iter(["host@example.com", "y"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(https_setup, "require_wacs", lambda: Path("wacs.exe"))
    mock_certificate(monkeypatch, 500_000)

    def issue(executable, args):
        assert executable == Path("wacs.exe")
        assert args[args.index("--host") + 1] == ADDRESS
        assert args[args.index("--profile") + 1] == "shortlived"
        folder = Path(args[args.index("--pemfilespath") + 1])
        (folder / "privatecast-chain.pem").touch()
        (folder / "privatecast-key.pem").touch()

    monkeypatch.setattr(https_setup, "run_acme", issue)
    cert, key = https_setup.prepare_certificate(ADDRESS, tmp_path)
    assert cert.is_file()
    assert key.is_file()

    def must_not_request_again():
        raise AssertionError("Existing certificate should be reused")

    monkeypatch.setattr(https_setup, "require_wacs", must_not_request_again)
    assert https_setup.prepare_certificate(ADDRESS, tmp_path) == (cert, key)


def test_renewal_error_keeps_unexpired_certificate(tmp_path, monkeypatch):
    folder = tmp_path / "privatecast-240e-1234-0000-0000-0000-0000-0000-ca59"
    folder.mkdir()
    cert = folder / "privatecast-chain.pem"
    key = folder / "privatecast-key.pem"
    cert.touch()
    key.touch()
    mock_certificate(monkeypatch, 60)
    monkeypatch.setattr(https_setup, "require_wacs", lambda: Path("wacs.exe"))

    def renewal_failed(executable, args):
        assert "--renew" in args and args[args.index("--id") + 1] == folder.name
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(https_setup, "run_acme", renewal_failed)
    assert https_setup.prepare_certificate(ADDRESS, tmp_path) == (cert, key)
