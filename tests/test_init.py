import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from approvecode import cli

KEY = "nvapi-" + "Ab1_" * 8


class Typed(list):
    """What the person types: the hidden key (this list) and then the model ID (`models`)."""

    def __init__(self):
        super().__init__()
        self.models = []


@pytest.fixture
def typed(monkeypatch):
    t = Typed()
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": t.pop(0))
    monkeypatch.setattr(cli.ui, "ask", lambda prompt="": t.models.pop(0) if t.models else "")
    return t


def env_file(home):
    return (home / ".env").read_text(encoding="utf-8")


def test_init_saves_the_key_and_model_privately(isolated_home, typed, capsys):
    typed.append(f"  {KEY}  ")
    typed.models.append("  vendor/some-model:v1  ")
    assert cli.main(["--init"]) == 0
    path = isolated_home / ".env"
    assert env_file(isolated_home) == f"NVIDIA_API_KEY={KEY}\nNVIDIA_MODEL=vendor/some-model:v1\n"
    out = capsys.readouterr().out
    assert str(path) in out and KEY not in out  # the key is never echoed back
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not list(isolated_home.glob("*.tmp"))


def test_init_replaces_only_the_lines_it_owns(isolated_home, typed):
    isolated_home.mkdir(exist_ok=True)
    (isolated_home / ".env").write_text(
        "NVIDIA_MODEL=old/model\nNVIDIA_API_KEY=old\n# note\nNVIDIA_BASE_URL=https://example.test/v1\n",
        encoding="utf-8",
    )
    typed.append(KEY)
    typed.models.append("new/model")
    cli.main(["--init"])
    assert env_file(isolated_home) == (
        f"# note\nNVIDIA_BASE_URL=https://example.test/v1\nNVIDIA_API_KEY={KEY}\nNVIDIA_MODEL=new/model\n"
    )


def test_a_blank_model_keeps_the_saved_one(isolated_home, typed, capsys, monkeypatch):
    monkeypatch.delenv("NVIDIA_MODEL")
    isolated_home.mkdir(exist_ok=True)
    (isolated_home / ".env").write_text("NVIDIA_MODEL=kept/model\n", encoding="utf-8")
    typed.append(KEY)  # the model prompt gets an empty answer
    assert cli.main(["--init"]) == 0
    assert "NVIDIA_MODEL=kept/model" in env_file(isolated_home)
    assert "No model is saved yet" not in capsys.readouterr().out


def test_init_warns_when_no_model_exists_anywhere(isolated_home, typed, capsys, monkeypatch):
    monkeypatch.delenv("NVIDIA_MODEL")
    typed.append(KEY)
    assert cli.main(["--init"]) == 0
    assert "NVIDIA_MODEL" not in env_file(isolated_home)
    assert "No model is saved yet" in capsys.readouterr().out


def test_init_rejects_an_empty_key_and_warns_about_odd_ones(isolated_home, typed, capsys):
    typed.append("   ")
    assert cli.main(["--init"]) == 1 and not (isolated_home / ".env").exists()
    assert "nothing was saved" in capsys.readouterr().out
    typed.append("not-an-nvidia-key")
    assert cli.main(["--init"]) == 0
    assert "normally start with 'nvapi-'" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("key", "model"),
    [
        ("key with spaces", ""), ("abc\nEVIL=1", ""), ('abc"def', ""), ("abc#def", ""), ("abc\\def", ""),
        (KEY, "two words"), (KEY, "model\nNVIDIA_BASE_URL=https://evil.test"), (KEY, "m'odel"), (KEY, "m#odel"),
    ],
)  # fmt: skip
def test_values_that_could_inject_settings_are_refused_and_nothing_is_saved(
    isolated_home, typed, capsys, key, model
):
    typed.append(key)
    typed.models.append(model)
    assert cli.main(["--init"]) == 1
    assert not (isolated_home / ".env").exists()
    assert "nothing was saved" in capsys.readouterr().out


def test_init_in_persian(isolated_home, typed, capsys):
    typed.append(KEY)
    typed.models.append("vendor/model")
    assert cli.main(["--init", "--lang", "fa"]) == 0
    assert "ذخیره شد" in capsys.readouterr().out


def test_project_is_required_unless_initialising(capsys):
    with pytest.raises(SystemExit) as info:
        cli.main([])
    assert info.value.code == 2 and "project" in capsys.readouterr().err


def run_python(code: str, *, home: Path, cwd: Path, **env: str) -> str:
    base = {k: v for k, v in os.environ.items() if k not in {"NVIDIA_API_KEY", "APPROVECODE_HOME"}}
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, cwd=cwd, check=True,
        env={**base, "APPROVECODE_HOME": str(home), "PYTHONPATH": str(Path(cli.__file__).parent.parent), **env},
    )  # fmt: skip
    return result.stdout.strip()


SHOW_KEY = "import os, approvecode.config; print(os.environ.get('NVIDIA_API_KEY'))"


def test_an_installed_package_finds_the_key_in_the_user_folder(tmp_path):
    home, elsewhere = tmp_path / "home", tmp_path / "elsewhere"
    home.mkdir(), elsewhere.mkdir()
    (home / ".env").write_text(f"NVIDIA_API_KEY={KEY}\n", encoding="utf-8")
    assert run_python(SHOW_KEY, home=home, cwd=elsewhere) == KEY  # works from any folder


def test_real_environment_variables_win_over_the_file(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".env").write_text("NVIDIA_API_KEY=from-file\n", encoding="utf-8")
    assert run_python(SHOW_KEY, home=home, cwd=tmp_path, NVIDIA_API_KEY="from-env") == "from-env"


def test_a_project_env_file_in_the_working_folder_is_not_loaded(tmp_path):
    """The agent works on other people's folders; their .env must not leak into its process."""
    home, work = tmp_path / "home", tmp_path / "work"
    home.mkdir(), work.mkdir()
    (work / ".env").write_text("NVIDIA_API_KEY=project-secret\n", encoding="utf-8")
    assert run_python(SHOW_KEY, home=home, cwd=work) == "None"
