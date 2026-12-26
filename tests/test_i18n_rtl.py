import string
import sys

import pytest

from approvecode import cli, i18n, rtl, ui
from approvecode.i18n import MESSAGES, t
from tests.fakes import FakeClient, reply

PERSIAN = "سلام دنیا"


def placeholders(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


# --- i18n ------------------------------------------------------------------------------------


def test_both_languages_have_the_same_keys_and_placeholders():
    assert set(MESSAGES["en"]) == set(MESSAGES["fa"])
    for key, english in MESSAGES["en"].items():
        assert placeholders(MESSAGES["fa"][key]) == placeholders(english), key


def test_every_message_formats_with_its_placeholders():
    for lang in MESSAGES:
        i18n.set_language(lang)
        for key, text in MESSAGES[lang].items():
            t(key, **{name: 1 for name in placeholders(text)})


def test_language_selection_and_fallbacks():
    i18n.set_language("fa")
    assert i18n.get_language() == "fa" and "خداحافظ" in t("goodbye")
    i18n.set_language("xx")  # unknown languages fall back to English
    assert i18n.get_language() == "en" and t("goodbye") == "Goodbye."
    i18n.set_language(None)
    assert i18n.get_language() == "en"


def test_persian_yes_answers_are_accepted(monkeypatch):
    for answer in ("بله", "آره", "ب", "Y", " yes "):
        monkeypatch.setattr("builtins.input", lambda _p, a=answer: a)
        assert ui.confirm("?") is True
    monkeypatch.setattr("builtins.input", lambda _p: "نه")
    assert ui.confirm("?") is False


@pytest.fixture
def start(monkeypatch, project):
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    monkeypatch.setattr(cli, "create_client", lambda key: FakeClient([]))

    def run(*flags, line="/help"):
        lines = iter([line, "/exit"])
        monkeypatch.setattr(ui, "read_line", lambda p, h=None: next(lines))
        return cli.main([str(project), "--no-transcript", *flags])

    return run


def test_persian_cli_messages(start, capsys):
    assert start("--lang", "fa") == 0
    out = capsys.readouterr().out
    assert "پروژه:" in out and "دستورها:" in out and "خداحافظ." in out


def test_language_from_environment(start, monkeypatch, capsys):
    monkeypatch.setenv("APPROVECODE_LANG", "fa")
    start()
    assert "پروژه:" in capsys.readouterr().out
    start("--lang", "en")  # the flag wins
    assert "Project:" in capsys.readouterr().out


def test_persian_startup_errors(monkeypatch, project, capsys):
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    assert cli.main([str(project), "--lang", "fa"]) == 1
    assert "NVIDIA_API_KEY تنظیم نشده" in capsys.readouterr().out


def test_persian_approval_prompts(make_agent, project, monkeypatch, capsys):
    i18n.set_language("fa")
    prompts = []
    monkeypatch.setattr(ui, "confirm", lambda p: prompts.append(p) or True)
    agent, _ = make_agent([])
    agent.ctx.editor.write("a.py", "x = 1\n")
    assert prompts == ["این تغییر اعمال بشه؟ [y/N]: "] and "تغییر پیشنهادی فایل" in capsys.readouterr().out


# --- RTL ---------------------------------------------------------------------------------------


def test_helpers_and_disabled_mode():
    assert rtl.has_rtl(PERSIAN) and not rtl.has_rtl("hello") and not rtl.is_enabled()
    assert rtl.shape_line(PERSIAN) == PERSIAN and rtl.shape_text(PERSIAN) == PERSIAN


def test_enabled_mode_reshapes_only_rtl_lines():
    rtl.enable()
    assert rtl.is_enabled()
    assert rtl.shape_line("plain ascii line") == "plain ascii line"
    assert rtl.shape_line("    def f(): pass  # code") == "    def f(): pass  # code"
    shaped = rtl.shape_line(PERSIAN, width=40).strip()
    assert shaped != PERSIAN and all(ord(c) > 0xFB00 or c == " " for c in shaped)  # joined letter forms
    assert shaped.startswith("ﺎﯿﻧﺩ")  # visual order: the last word comes first
    assert len(rtl.shape_line(PERSIAN, width=40)) == 39  # right-aligned
    rtl.disable()
    assert rtl.shape_line(PERSIAN) == PERSIAN


def test_long_lines_wrap_and_mixed_text_keeps_latin():
    rtl.enable()
    long_line = " ".join([PERSIAN] * 12)
    out = rtl.shape_line(long_line, width=40)
    assert len(out.splitlines()) > 1 and all(len(piece) <= 39 for piece in out.splitlines())
    mixed = rtl.shape_line("فایل app.py تغییر کرد", width=60)
    assert "app.py" in mixed
    assert rtl.shape_text("one\n" + PERSIAN).splitlines()[0] == "one"


def test_enable_without_the_libraries_explains_how_to_install(monkeypatch):
    monkeypatch.setitem(sys.modules, "arabic_reshaper", None)
    with pytest.raises(RuntimeError, match="approvecode\\[rtl\\]"):
        rtl.enable()
    assert not rtl.is_enabled()


def test_cli_flag_and_environment(start, monkeypatch, capsys):
    assert start("--rtl", "--lang", "fa") == 0
    assert rtl.is_enabled() and "خداحافظ" not in capsys.readouterr().out.split("\n")[-2]  # printed reshaped
    rtl.disable()
    monkeypatch.setenv("APPROVECODE_RTL", "1")
    start()
    assert rtl.is_enabled()


def test_cli_rtl_flag_fails_cleanly_without_libraries(start, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "arabic_reshaper", None)
    assert start("--rtl") == 1
    assert "extra packages" in capsys.readouterr().out


def test_streamed_answers_are_reshaped_line_by_line(make_agent, capsys):
    rtl.enable()
    agent, _ = make_agent([reply(f"{PERSIAN}\nsecond line in English\n{PERSIAN} آخر")])
    agent.handle_input("hi")
    out = capsys.readouterr().out
    assert PERSIAN not in out and "second line in English" in out
    assert "Agent:\n" in out  # label on its own line so the right-aligned text has room
    assert out.count("ﺎﯿﻧﺩ") >= 1
