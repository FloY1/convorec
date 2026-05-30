"""Tests for the tray-related CLI surface: parser, `tray`, `install-tray`."""

import pytest

from convorec import cli, tray_core


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return tmp_path


# --- parser ----------------------------------------------------------------

def test_parser_tray():
    assert cli.build_parser().parse_args(["tray"]).command == "tray"


def test_parser_install_tray_default():
    args = cli.build_parser().parse_args(["install-tray"])
    assert args.command == "install-tray"
    assert args.uninstall is False


def test_parser_install_tray_uninstall():
    args = cli.build_parser().parse_args(["install-tray", "--uninstall"])
    assert args.uninstall is True


# --- cmd_tray --------------------------------------------------------------

def test_tray_execs_system_python_with_app(monkeypatch):
    monkeypatch.setattr(tray_core, "system_python", lambda: "/usr/bin/python3")
    captured = {}

    def fake_exec(path, argv):
        captured["path"] = path
        captured["argv"] = argv
        raise SystemExit(0)  # mimic execv not returning

    args = cli.build_parser().parse_args(["tray"])
    with pytest.raises(SystemExit):
        cli.cmd_tray(args, _exec=fake_exec)

    assert captured["path"] == "/usr/bin/python3"
    assert captured["argv"][0] == "/usr/bin/python3"
    assert captured["argv"][1].endswith("tray_app.py")


# --- cmd_install_tray ------------------------------------------------------

def test_install_tray_writes_autostart(env, monkeypatch, capsys):
    monkeypatch.setattr(tray_core, "convorec_executable", lambda: "/bin/convorec")
    monkeypatch.setattr(tray_core, "system_python", lambda: "/usr/bin/python3")
    monkeypatch.setattr(tray_core, "probe_prerequisites", lambda p: (True, "prereqs ok"))

    assert cli.main(["install-tray"]) == 0
    desktop = env / "config" / "autostart" / "convorec-tray.desktop"
    assert "Exec=/bin/convorec tray" in desktop.read_text()
    assert "prereqs ok" in capsys.readouterr().out


def test_install_tray_reports_missing_prereqs_non_zero(env, monkeypatch, capsys):
    monkeypatch.setattr(tray_core, "convorec_executable", lambda: "/bin/convorec")
    monkeypatch.setattr(tray_core, "system_python", lambda: "/usr/bin/python3")
    monkeypatch.setattr(
        tray_core, "probe_prerequisites", lambda p: (False, "install python3-gi")
    )

    # Autostart is still registered, but the command signals not-ready.
    assert cli.main(["install-tray"]) == 1
    assert (env / "config" / "autostart" / "convorec-tray.desktop").exists()
    assert "install python3-gi" in capsys.readouterr().out


def test_install_tray_uninstall_removes_autostart(env, monkeypatch, capsys):
    monkeypatch.setattr(tray_core, "convorec_executable", lambda: "/bin/convorec")
    monkeypatch.setattr(tray_core, "system_python", lambda: "/usr/bin/python3")
    monkeypatch.setattr(tray_core, "probe_prerequisites", lambda p: (True, "ok"))
    cli.main(["install-tray"])

    assert cli.main(["install-tray", "--uninstall"]) == 0
    assert not (env / "config" / "autostart" / "convorec-tray.desktop").exists()
