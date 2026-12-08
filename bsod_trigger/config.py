"""手动蓝屏的配置。

放真正需要人改的东西：用哪种效果、崩哪一种、泄漏多快多久。
转储策略不在这里 —— 它不是偏好，是"不留垃圾"的前提，见 dumper.py。

四种效果的破坏性按代码里的注释区分为三档：
- leak：不崩不重启，随时可中断，最安全
- crash / bugcheck：走内核正常停机流程，缓存会 flush，文件系统安全
- hang：不走停机流程，只能长按电源，文件系统有风险
"""

from __future__ import annotations

from one_dragon.base.operation.application.application_config import ApplicationConfig

from . import const


class BsodTriggerConfig(ApplicationConfig):

    def __init__(self, instance_idx: int, group_id: str) -> None:
        ApplicationConfig.__init__(
            self,
            app_id=const.APP_ID,
            instance_idx=instance_idx,
            group_id=group_id,
        )

    # ─── 效果类型 ────────────────────────────────────────

    @property
    def effect(self) -> str:
        """用哪种效果。给白名单之外的值时回落到 crash。"""
        value = str(self.get('effect', const.EFFECT_CRASH)).strip()
        if value not in const.EFFECT_ALLOWED:
            return const.EFFECT_CRASH
        return value

    @effect.setter
    def effect(self, new_value: str) -> None:
        text = str(new_value).strip()
        if text not in const.EFFECT_ALLOWED:
            text = const.EFFECT_CRASH
        self.update('effect', text)

    # ─── crash ───────────────────────────────────────────

    @property
    def crash_type(self) -> str:
        """崩溃类型。默认 0x01（High IRQL 内核态）。"""
        value = str(self.get('crash_type', const.CRASH_TYPE_DEFAULT)).strip()
        if value not in const.CRASH_TYPE_ALLOWED:
            return const.CRASH_TYPE_DEFAULT
        return value

    @crash_type.setter
    def crash_type(self, new_value: str) -> None:
        text = str(new_value).strip()
        if text not in const.CRASH_TYPE_ALLOWED:
            text = const.CRASH_TYPE_DEFAULT
        self.update('crash_type', text)

    # ─── hang ────────────────────────────────────────────

    @property
    def hang_type(self) -> str:
        value = str(self.get('hang_type', const.HANG_TYPE_DEFAULT)).strip()
        if value not in const.HANG_TYPE_ALLOWED:
            return const.HANG_TYPE_DEFAULT
        return value

    @hang_type.setter
    def hang_type(self, new_value: str) -> None:
        text = str(new_value).strip()
        if text not in const.HANG_TYPE_ALLOWED:
            text = const.HANG_TYPE_DEFAULT
        self.update('hang_type', text)

    # ─── leak ────────────────────────────────────────────

    @property
    def leak_type(self) -> str:
        value = str(self.get('leak_type', const.LEAK_TYPE_DEFAULT)).strip()
        if value not in const.LEAK_TYPE_ALLOWED:
            return const.LEAK_TYPE_DEFAULT
        return value

    @leak_type.setter
    def leak_type(self, new_value: str) -> None:
        text = str(new_value).strip()
        if text not in const.LEAK_TYPE_ALLOWED:
            text = const.LEAK_TYPE_DEFAULT
        self.update('leak_type', text)

    @property
    def leak_rate_kb(self) -> int:
        """每秒泄漏多少 KB。"""
        value = self.get('leak_rate_kb', const.LEAK_RATE_DEFAULT_KB)
        try:
            rate = int(value)
        except (TypeError, ValueError):
            return const.LEAK_RATE_DEFAULT_KB
        return max(1, min(const.LEAK_RATE_MAX_KB, rate))

    @leak_rate_kb.setter
    def leak_rate_kb(self, new_value: int) -> None:
        self.update('leak_rate_kb', max(1, min(const.LEAK_RATE_MAX_KB, int(new_value))))

    @property
    def leak_duration_seconds(self) -> int:
        """泄漏持续多少秒。到期后工具自己退出，内存会被系统回收。"""
        value = self.get('leak_duration_seconds', const.LEAK_DURATION_DEFAULT_SECONDS)
        try:
            seconds = int(value)
        except (TypeError, ValueError):
            return const.LEAK_DURATION_DEFAULT_SECONDS
        return max(1, min(const.LEAK_DURATION_MAX_SECONDS, seconds))

    @leak_duration_seconds.setter
    def leak_duration_seconds(self, new_value: int) -> None:
        self.update('leak_duration_seconds',
                    max(1, min(const.LEAK_DURATION_MAX_SECONDS, int(new_value))))

    # ─── bugcheck ────────────────────────────────────────

    @property
    def bugcheck_code(self) -> str:
        """直接触发的 stop code，形如 0x19。只接受 0x 开头的十六进制。"""
        value = str(self.get('bugcheck_code', const.BUGCHECK_CODE_DEFAULT)).strip()
        if not self._is_hex_code(value):
            return const.BUGCHECK_CODE_DEFAULT
        return value

    @bugcheck_code.setter
    def bugcheck_code(self, new_value: str) -> None:
        text = str(new_value).strip()
        if not self._is_hex_code(text):
            text = const.BUGCHECK_CODE_DEFAULT
        self.update('bugcheck_code', text)

    @staticmethod
    def _is_hex_code(text: str) -> bool:
        """是否形如 0x19 / 0x133 的十六进制码。"""
        if not text.lower().startswith('0x'):
            return False
        body = text[2:]
        if not body:
            return False
        try:
            int(body, 16)
        except ValueError:
            return False
        return True

    # ─── 通用 ────────────────────────────────────────────

    @property
    def delay_seconds(self) -> int:
        """按下运行后等多少秒才真的动手。

        留出这段时间是为了让人来得及关掉不想丢的东西 —— 蓝屏会终止所有
        未保存的程序，这个延时是唯一的缓冲。
        """
        value = self.get('delay_seconds', 10)
        try:
            seconds = int(value)
        except (TypeError, ValueError):
            return 10
        return max(0, min(300, seconds))

    @delay_seconds.setter
    def delay_seconds(self, new_value: int) -> None:
        self.update('delay_seconds', max(0, min(300, int(new_value))))

    @property
    def keep_bsod_page(self) -> bool:
        """崩完停在蓝屏页等人按键，而不是十秒后自动重启。

        上次实跑踩过：转储创建失败（volmgr 161）会让 Windows 跳过蓝屏渲染
        直接重启，看到的只是一闪而过的花屏。想看清蓝屏界面和 bugcheck 代码，
        就得把 AutoReboot 关掉，让系统停在那一页。
        """
        return bool(self.get('keep_bsod_page', False))

    @keep_bsod_page.setter
    def keep_bsod_page(self, new_value: bool) -> None:
        self.update('keep_bsod_page', bool(new_value))

    @property
    def auto_resume(self) -> bool:
        """崩溃重启后，要不要自动把一条龙拉起来。

        开着时会写一个登录计划任务（最高权限）。关着时崩溃就是终点，
        重启后要人自己开。
        """
        return bool(self.get('auto_resume', False))

    @auto_resume.setter
    def auto_resume(self, new_value: bool) -> None:
        self.update('auto_resume', bool(new_value))
