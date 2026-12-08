r"""崩溃转储策略的临时改写与还原。

蓝屏本身不留伤，留垃圾的是转储：Windows 默认每次崩溃都往 C:\Windows 写一份
内核转储，还可能在 Minidump 目录里攒小文件。转储对"只是想崩一下"的用途毫无
价值，所以触发前把它关掉，崩溃重启后再改回来。

关掉的写法是把 CrashDumpEnabled 设成 0。这个值同时关掉写盘和蓝屏页上的
"正在写入转储"进度，蓝屏停留时间因此从几十秒缩到十秒左右。

**改完必须读回来核对**。winreg.SetValueEx 返回成功只代表写入调用没报错，
不代表内核下一次崩溃时看到的就是这个值 —— 实测踩过：注册表读回来是 0，
崩溃照样落了 Minidump。所以写入后要重新读一遍，读不到目标值就返回失败，
让上层在"没准备好"的情况下中止，而不是崩完才发现改了个寂寞。
"""

from __future__ import annotations

import ctypes
import os
import winreg
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log

from . import const

if TYPE_CHECKING:
    from pathlib import Path


VALUE_CRASH_DUMP_ENABLED = 'CrashDumpEnabled'
VALUE_AUTO_REBOOT = 'AutoReboot'

# 备份文件里每行一个 "键=值"，够用且人眼可读，不需要 yaml
_BACKUP_SEPARATOR = '='


def read_policy() -> dict[str, int]:
    """读取当前的崩溃转储策略。

    Returns:
        值名到整数值的字典；读不到的项不会出现在结果里。
    """
    policy: dict[str, int] = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, const.CRASH_CONTROL_KEY) as key:
            for name in (VALUE_CRASH_DUMP_ENABLED, VALUE_AUTO_REBOOT):
                try:
                    value, _ = winreg.QueryValueEx(key, name)
                except OSError:
                    continue
                if isinstance(value, int):
                    policy[name] = value
    except OSError:
        log.warning('读取崩溃转储策略失败', exc_info=True)
    return policy


def _flush_key(key: winreg.HKEYType) -> bool:
    """把注册表改动强制刷到磁盘。

    winreg 没有暴露 FlushKey，只能走 ctypes。不刷的话，崩溃会把改动一起带走：
    重启后读到的仍是旧值，而程序当时以为改成功了。

    Args:
        key: 已打开的注册表键。

    Returns:
        是否刷新成功。
    """
    try:
        handle = key.handle
    except AttributeError:
        log.warning('拿不到注册表句柄，跳过 FlushKey')
        return False

    try:
        advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)
        advapi32.RegFlushKey.argtypes = [ctypes.c_void_p]
        advapi32.RegFlushKey.restype = ctypes.c_long
        result = advapi32.RegFlushKey(ctypes.c_void_p(handle))
    except (OSError, AttributeError):
        log.warning('调用 RegFlushKey 失败', exc_info=True)
        return False

    if result != 0:
        log.warning(f'RegFlushKey 返回 {result}')
        return False
    return True


def write_policy(policy: dict[str, int]) -> bool:
    """把策略写回注册表，并读回来确认真的生效。

    Args:
        policy: 值名到整数值的字典。

    Returns:
        是否全部写入并核对通过。
    """
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, const.CRASH_CONTROL_KEY, 0,
            winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE,
        ) as key:
            for name, value in policy.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)

            # 必须 FlushKey，否则改动只在内存的注册表 hive 里。蓝屏会立刻掐掉系统，
            # 没落盘的 hive 会在重启后还原 —— 实测踩过：日志写着"转储已关闭"、程序也
            # 返回成功，但崩溃时内核读到的还是旧值 3，照样写了 Minidump。
            _flush_key(key)

            # 立刻读回来核对：写成功不等于读得到目标值
            for name, value in policy.items():
                try:
                    actual, _ = winreg.QueryValueEx(key, name)
                except OSError:
                    log.error(f'写后读不回 {name}，视为失败')
                    return False
                if actual != value:
                    log.error(f'{name} 写入后是 {actual}，期望 {value}，视为失败')
                    return False
    except OSError:
        log.error('写入崩溃转储策略失败', exc_info=True)
        return False
    return True


def save_backup(backup_file: Path) -> bool:
    """把当前策略存到备份文件。

    已经有备份就不覆盖 —— 连续两次触发时，第二次读到的可能已经是"关掉的"
    策略，覆盖就会把原始值弄丢，恢复时反而留下垃圾。

    Args:
        backup_file: 备份文件路径。

    Returns:
        备份文件是否可用（本次新写的或之前就有）。
    """
    if backup_file.exists():
        return True

    policy = read_policy()
    if not policy:
        return False

    try:
        backup_file.parent.mkdir(parents=True, exist_ok=True)
        lines = [f'{name}{_BACKUP_SEPARATOR}{value}' for name, value in policy.items()]
        content = '\n'.join(lines) + '\n'
        # 崩溃会立刻掐掉进程，不 fsync 的话文件内容还躺在缓存里，重启后可能只剩
        # 一串 \x00（实测踩过：备份和标记都变成了全零，等于备份白做）
        with open(backup_file, 'w', encoding='utf-8') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        log.error('保存崩溃转储策略备份失败', exc_info=True)
        return False
    return True


def restore_backup(backup_file: Path) -> bool:
    """从备份文件还原策略，成功后删掉备份。

    Args:
        backup_file: 备份文件路径。

    Returns:
        是否需要且成功还原。备份不存在时返回 False（本来就没改过）。
    """
    if not backup_file.exists():
        return False

    policy: dict[str, int] = {}
    try:
        for line in backup_file.read_text(encoding='utf-8').splitlines():
            line = line.strip().strip('\x00')
            if _BACKUP_SEPARATOR not in line:
                continue
            name, _, raw = line.partition(_BACKUP_SEPARATOR)
            policy[name.strip()] = int(raw.strip())
    except (OSError, ValueError):
        log.error('读取崩溃转储策略备份失败', exc_info=True)
        return False

    if not policy:
        log.error('备份文件内容为空或全零，无法还原，保留文件待人工处理')
        return False

    if not write_policy(policy):
        return False

    backup_file.unlink(missing_ok=True)
    return True


def disable_dump(keep_bsod_page: bool = False) -> bool:
    """关掉崩溃转储，并确认真的关掉了。

    AutoReboot 单独控制：默认 1（十秒后自己重启），设 0 则停在蓝屏页等人按键。
    停屏模式能让蓝屏界面完整显示出来，代价是得手动重启。

    Args:
        keep_bsod_page: 为 True 时把 AutoReboot 设成 0，停在蓝屏页。

    Returns:
        是否确认生效。
    """
    auto_reboot = (
        const.AUTO_REBOOT_OFF if keep_bsod_page else const.AUTO_REBOOT_ON
    )
    if not write_policy({
        VALUE_CRASH_DUMP_ENABLED: 0,
        VALUE_AUTO_REBOOT: auto_reboot,
    }):
        return False

    # 再独立读一次：上面的核对用的是同一个句柄，这里换成新句柄更接近
    # "下一次崩溃时内核读到什么" 这件事
    actual = read_policy()
    if actual.get(VALUE_CRASH_DUMP_ENABLED) != 0:
        log.error(f'转储策略读回是 {actual.get(VALUE_CRASH_DUMP_ENABLED)}，未关闭')
        return False
    return True
