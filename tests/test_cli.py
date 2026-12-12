from camit.__main__ import main


def test_audit_without_target_fails(capsys):
    assert main(["audit"]) == 2
    assert "nothing was checked" in capsys.readouterr().err
