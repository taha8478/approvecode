"""Messages shown to the person using the CLI, in English and Persian.

Text that is sent to the model (tool results, system prompt) is always English.
"""

from __future__ import annotations

_language = "en"

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "banner_title": "ApproveCode {version} | Model: {model}",
        "banner_project": "Project: {root}",
        "banner_branch": "Git branch: {branch}",
        "banner_settings": "Project settings loaded from .approvecode.toml",
        "banner_docker": "Test commands run in Docker image: {image}",
        "banner_readonly": "READ-ONLY mode: the agent cannot change files or run commands.",
        "banner_redact_off": "Secret masking is OFF (--no-redact).",
        "banner_transcript": "Transcript: {path}",
        "banner_verify": "After changes I will offer to run: {command}",
        "banner_resumed": "Resumed a previous session ({count} messages).",
        "banner_help": "Type /help for commands.\n",
        "err_no_key": (
            "NVIDIA_API_KEY is missing. Run 'approvecode --init' to save your key "
            "(or set the NVIDIA_API_KEY environment variable)."
        ),
        "init_prompt": "Paste your NVIDIA API key (input is hidden): ",
        "init_model_prompt": "Model ID to use (copy it from the model's page on build.nvidia.com; Enter to skip): ",
        "init_invalid": "The key or the model ID contains spaces or quote characters; nothing was saved.",
        "init_no_model": "No model is saved yet: pass --model or set NVIDIA_MODEL before the first run.",
        "err_no_model": (
            "No model is set. Run 'approvecode --init' once, or pass --model, or set NVIDIA_MODEL. "
            "Copy the model ID from the model's page on https://build.nvidia.com."
        ),
        "init_empty": "No key entered; nothing was saved.",
        "init_odd_key": "Note: NVIDIA keys normally start with 'nvapi-'. Saved anyway.",
        "init_saved": "Saved to {path}. Now run: approvecode <your-project-folder>",
        "err_no_project": "Project folder not found: {root}",
        "err_docker": (
            "--sandbox docker needs Docker on PATH and an image "
            "(--sandbox-image or sandbox_image in .approvecode.toml)."
        ),
        "err_readonly_conflict": "--read-only cannot be combined with --verify.",
        "err_verify_invalid": "The verify command is not allowed: {reason}",
        "err_no_session": "No saved session found to resume for this project.",
        "err_session_load": "Could not load the session: {reason}",
        "err_git": "Git error: {reason}",
        "err_not_git": "This project is not a git repository.",
        "help": (
            "Commands:\n"
            "  /tree            show the filtered project file list\n"
            "  /map [path]      show classes and functions per file\n"
            "  /diff            show uncommitted git changes\n"
            "  /commit [msg]    commit the files the agent changed (asks first)\n"
            "  /branch [name]   create and switch to a new git branch\n"
            "  /undo            revert the last file change made by the agent\n"
            "  /context         show how big the conversation is\n"
            "  /clear           reset the conversation (project context is kept)\n"
            "  /help            show this help\n"
            "  /exit            quit"
        ),
        "goodbye": "Goodbye.",
        "cleared": "Conversation cleared. Project files remain unchanged.",
        "interrupted": "Interrupted. That turn was discarded.",
        "discarded": "That turn was discarded; you can try again.",
        "stream_retry": "(connection dropped mid-reply; retrying, attempt {attempt})",
        "length_warning": "(the reply hit the length limit and may be cut off)",
        "round_limit": "Agent stopped after reaching the tool-call limit for this turn.",
        "tokens_line": (
            "tokens: {prompt:,} in / {completion:,} out | "
            "session: {total_prompt:,} in / {total_completion:,} out"
        ),
        "context_estimate": "~{used:,} tokens (estimated) in {messages} messages; budget {budget:,}.",
        "context_actual": "Last request used {prompt:,} prompt tokens (reported by the API).",
        "masked_note": "  (masked {count} possible secret value(s) before sending to the model)",
        "diff_header": "PROPOSED FILE CHANGE",
        "confirm_apply": "Apply this change? [y/N]: ",
        "confirm_batch": "Apply these {count} changes to {files} file(s)? [y/N]: ",
        "confirm_run": "Run this command? [y/N]: ",
        "requested_command": "Requested test command: {command}\nIt would run {where}.",
        "where_docker": "in Docker image '{image}' (network: {network})",
        "where_local": "on this computer (no sandbox)",
        "runs_code": "Note: this executes code from the project.",
        "undo_prompt": "Undo: {action} {path}?{warning} [y/N]: ",
        "undo_restore": "restore the previous version of",
        "undo_delete": "delete the newly created file",
        "undo_warning": " WARNING: the file was modified after the agent wrote it; those changes will be lost.",
        "undo_nothing": "Nothing to undo.",
        "undo_cancelled": "Undo cancelled.",
        "undo_restored": "Restored {path} from {backup}.",
        "undo_deleted": "Deleted {path} (it was created by the agent).",
        "readonly_blocked": "Not available in read-only mode.",
        "verify_prompt": (
            "Run verification `{command}`? [y = this time, a = after every change this session, N = skip]: "
        ),
        "verify_passed": "Verification passed.",
        "verify_failed": (
            "Verification failed (exit code {code}). Asking the agent to fix it (attempt {n}/{max})..."
        ),
        "verify_gave_up": "Verification still failing after {max} fix attempts; stopping.",
        "verify_not_run": "Verification could not run: {reason}",
        "git_diff_title": "GIT DIFF",
        "git_no_changes": "No uncommitted changes.",
        "commit_none": "Nothing to commit: no files changed by the agent in this session.",
        "commit_confirm": (
            "Commit {count} file(s):\n{files}\nMessage:\n{message}\n"
            "Commit? [y = yes, N = cancel, or type a different message]: "
        ),
        "commit_done": "Committed: {summary}",
        "commit_cancelled": "Commit cancelled.",
        "commit_draft_failed": "Could not draft a message automatically ({reason}). Type one: ",
        "branch_confirm": "Create and switch to branch '{name}'? [y/N]: ",
        "branch_done": "Switched to new branch '{name}'.",
        "branch_cancelled": "Cancelled.",
    },
    "fa": {
        "banner_title": "ApproveCode {version} | مدل: {model}",
        "banner_project": "پروژه: {root}",
        "banner_branch": "شاخه‌ی گیت: {branch}",
        "banner_settings": "تنظیمات پروژه از .approvecode.toml خوانده شد",
        "banner_docker": "دستورهای تست در ایمیج داکر اجرا می‌شن: {image}",
        "banner_readonly": "حالت فقط‌خواندنی: عامل نمی‌تونه فایل تغییر بده یا دستور اجرا کنه.",
        "banner_redact_off": "ماسک‌کردن secretها خاموشه (--no-redact).",
        "banner_transcript": "گزارش نشست: {path}",
        "banner_verify": "بعد از تغییرها پیشنهاد می‌کنم این دستور اجرا بشه: {command}",
        "banner_resumed": "نشست قبلی ادامه پیدا کرد ({count} پیام).",
        "banner_help": "برای دیدن دستورها /help رو بزن.\n",
        "err_no_key": (
            "NVIDIA_API_KEY تنظیم نشده. برای ذخیره‌ی کلید 'approvecode --init' رو اجرا کن "
            "(یا متغیر محیطی NVIDIA_API_KEY رو تنظیم کن)."
        ),
        "init_prompt": "کلید API انویدیا رو paste کن (ورودی نمایش داده نمی‌شه): ",
        "init_model_prompt": "شناسه‌ی مدل (از صفحه‌ی مدل توی build.nvidia.com کپی کن؛ برای رد کردن Enter بزن): ",
        "init_invalid": "کلید یا شناسه‌ی مدل فاصله یا کوتیشن داره؛ چیزی ذخیره نشد.",
        "init_no_model": "هنوز مدلی ذخیره نشده: قبل از اولین اجرا --model بده یا NVIDIA_MODEL رو تنظیم کن.",
        "err_no_model": (
            "هیچ مدلی تنظیم نشده. یک بار 'approvecode --init' رو اجرا کن، یا --model بده، یا NVIDIA_MODEL رو تنظیم کن. "
            "شناسه‌ی مدل رو از صفحه‌ی همون مدل توی https://build.nvidia.com کپی کن."
        ),
        "init_empty": "کلیدی وارد نشد؛ چیزی ذخیره نشد.",
        "init_odd_key": "توجه: کلیدهای NVIDIA معمولاً با 'nvapi-' شروع می‌شن. به‌هرحال ذخیره شد.",
        "init_saved": "در {path} ذخیره شد. حالا اجرا کن: approvecode <پوشه‌ی-پروژه>",
        "err_no_project": "پوشه‌ی پروژه پیدا نشد: {root}",
        "err_docker": (
            "--sandbox docker به Docker روی PATH و یک ایمیج نیاز داره "
            "(--sandbox-image یا sandbox_image در .approvecode.toml)."
        ),
        "err_readonly_conflict": "--read-only با --verify قابل ترکیب نیست.",
        "err_verify_invalid": "دستور verify مجاز نیست: {reason}",
        "err_no_session": "برای این پروژه نشست ذخیره‌شده‌ای برای ادامه پیدا نشد.",
        "err_session_load": "نشست بارگذاری نشد: {reason}",
        "err_git": "خطای گیت: {reason}",
        "err_not_git": "این پروژه یک مخزن گیت نیست.",
        "help": (
            "دستورها:\n"
            "  /tree            لیست فیلترشده‌ی فایل‌های پروژه\n"
            "  /map [path]      کلاس‌ها و تابع‌های هر فایل\n"
            "  /diff            تغییرهای commit نشده‌ی گیت\n"
            "  /commit [msg]    commit فایل‌هایی که عامل تغییر داده (اول می‌پرسه)\n"
            "  /branch [name]   ساخت و رفتن به یک شاخه‌ی جدید گیت\n"
            "  /undo            برگردوندن آخرین تغییر عامل روی فایل‌ها\n"
            "  /context         اندازه‌ی گفتگو\n"
            "  /clear           پاک‌کردن گفتگو (کانتکست پروژه می‌مونه)\n"
            "  /help            همین راهنما\n"
            "  /exit            خروج"
        ),
        "goodbye": "خداحافظ.",
        "cleared": "گفتگو پاک شد. فایل‌های پروژه تغییری نکردن.",
        "interrupted": "قطع شد. این نوبت کنار گذاشته شد.",
        "discarded": "این نوبت کنار گذاشته شد؛ می‌تونی دوباره امتحان کنی.",
        "stream_retry": "(اتصال وسط پاسخ قطع شد؛ تلاش دوباره، شمارهٔ {attempt})",
        "length_warning": "(پاسخ به سقف طول رسید و ممکنه ناقص باشه)",
        "round_limit": "عامل به سقف تعداد فراخوانی ابزار در این نوبت رسید و متوقف شد.",
        "tokens_line": (
            "توکن: {prompt:,} ورودی / {completion:,} خروجی | "
            "کل نشست: {total_prompt:,} ورودی / {total_completion:,} خروجی"
        ),
        "context_estimate": "حدود {used:,} توکن (تخمینی) در {messages} پیام؛ بودجه {budget:,}.",
        "context_actual": "آخرین درخواست {prompt:,} توکن ورودی مصرف کرد (گزارش خود API).",
        "masked_note": "  ({count} مقدار احتمالاً محرمانه قبل از ارسال به مدل ماسک شد)",
        "diff_header": "تغییر پیشنهادی فایل",
        "confirm_apply": "این تغییر اعمال بشه؟ [y/N]: ",
        "confirm_batch": "این {count} تغییر روی {files} فایل اعمال بشه؟ [y/N]: ",
        "confirm_run": "این دستور اجرا بشه؟ [y/N]: ",
        "requested_command": "دستور تست درخواستی: {command}\nاجرا می‌شه {where}.",
        "where_docker": "در ایمیج داکر '{image}' (شبکه: {network})",
        "where_local": "روی همین کامپیوتر (بدون sandbox)",
        "runs_code": "توجه: این کار کدِ پروژه رو اجرا می‌کنه.",
        "undo_prompt": "برگردوندن: {action} {path}؟{warning} [y/N]: ",
        "undo_restore": "بازگردانی نسخه‌ی قبلی",
        "undo_delete": "حذف فایل تازه‌ساخته‌شده‌ی",
        "undo_warning": " هشدار: فایل بعد از نوشتن عامل تغییر کرده؛ اون تغییرها از بین می‌رن.",
        "undo_nothing": "چیزی برای برگردوندن نیست.",
        "undo_cancelled": "برگردوندن لغو شد.",
        "undo_restored": "{path} از {backup} بازگردانی شد.",
        "undo_deleted": "{path} حذف شد (عامل ساخته بودش).",
        "readonly_blocked": "در حالت فقط‌خواندنی در دسترس نیست.",
        "verify_prompt": (
            "بررسی `{command}` اجرا بشه؟ [y = این بار، a = بعد از هر تغییر در این نشست، N = رد کردن]: "
        ),
        "verify_passed": "بررسی با موفقیت انجام شد.",
        "verify_failed": "بررسی شکست خورد (کد خروج {code}). از عامل می‌خوام درستش کنه (تلاش {n}/{max})...",
        "verify_gave_up": "بعد از {max} تلاش برای اصلاح هنوز بررسی شکست می‌خوره؛ متوقف شد.",
        "verify_not_run": "بررسی اجرا نشد: {reason}",
        "git_diff_title": "تغییرهای گیت",
        "git_no_changes": "تغییر commit‌نشده‌ای نیست.",
        "commit_none": "چیزی برای commit نیست: عامل در این نشست فایلی تغییر نداده.",
        "commit_confirm": (
            "{count} فایل commit بشه:\n{files}\nپیام:\n{message}\n"
            "commit بشه؟ [y = بله، N = لغو، یا یک پیام دیگه تایپ کن]: "
        ),
        "commit_done": "commit شد: {summary}",
        "commit_cancelled": "commit لغو شد.",
        "commit_draft_failed": "پیام خودکار ساخته نشد ({reason}). خودت بنویس: ",
        "branch_confirm": "شاخه‌ی '{name}' ساخته بشه و بهش بری؟ [y/N]: ",
        "branch_done": "به شاخه‌ی جدید '{name}' رفتی.",
        "branch_cancelled": "لغو شد.",
    },
}

LANGUAGES = tuple(MESSAGES)


def set_language(language: str | None) -> None:
    global _language
    _language = language if language in MESSAGES else "en"


def get_language() -> str:
    return _language


def t(key: str, **values: object) -> str:
    text = MESSAGES[_language].get(key) or MESSAGES["en"][key]
    return text.format(**values) if values else text
