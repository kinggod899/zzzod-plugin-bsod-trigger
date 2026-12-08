"""调 NotMyFault 触发崩溃，以及崩溃前的自恢复准备。

NotMyFault 需要管理员权限去加载 myfault.sys 内核驱动。一条龙的启动器本身由
pyuac 提权（见启动器里的 runAsAdmin），插件跑在框架进程里天然是管理员，
所以这里直接起子进程，不再二次提权 —— 再提一次会拉起一个新进程，
当前这条自动化链就断了。
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from pathlib import Path

from one_dragon.utils.log_utils import log

from . import const


def is_elevated() -> bool:
    """当前进程是否有管理员权限。"""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def system_uptime_seconds() -> float:
    """系统已开机多少秒。

    用 GetTickCount64，不用 psutil：这个函数在触发前要读，多一个依赖不如
    直接问内核。
    """
    try:
        return ctypes.windll.kernel32.GetTickCount64() / 1000.0
    except Exception:
        return 0.0


def boot_time() -> float:
    """本次开机的时刻（时间戳）。"""
    return time.time() - system_uptime_seconds()


def find_notmyfault(plugin_root: Path) -> Path | None:
    """在插件 assets 目录里找 NotMyFault 命令行版。

    Args:
        plugin_root: 插件包根目录。

    Returns:
        可执行文件路径；找不到时返回 None。
    """
    candidate = plugin_root / 'assets' / const.NOTMYFAULT_EXE_NAME
    if candidate.is_file():
        return candidate

    # 有 32 位版也能用，名字不一样而已
    fallback = plugin_root / 'assets' / 'notmyfaultc.exe'
    if fallback.is_file():
        return fallback
    return None


def build_args(effect: str, config: object) -> list[str]:
    """按效果类型拼出 NotMyFault 的参数。

    参数形状以 notmyfaultc64.exe 自己打印的用法为准（实测 v4.6）：
        notmyfaultc.exe [/wait] /crash crash_type_num
        notmyfaultc.exe /hang hang_type_num
        notmyfaultc.exe /leak leak_type_num [/rate KB/s] [/duration seconds]
        notmyfaultc.exe bugcheck id

    早期文档写的裸 `crash 0x01` 是错的：工具只打用法然后退出，系统一点事没有。

    Args:
        effect: 效果类型，见 const.EFFECT_ALLOWED。
        config: 配置对象，按需取该效果的参数。

    Returns:
        命令行参数列表（不含 exe 本身）。
    """
    if effect == const.EFFECT_HANG:
        return ['/hang', config.hang_type]

    if effect == const.EFFECT_LEAK:
        return [
            '/leak', config.leak_type,
            '/rate', str(config.leak_rate_kb),
            '/duration', str(config.leak_duration_seconds),
        ]

    if effect == const.EFFECT_BUGCHECK:
        # 这一个模式不走 /crash，直接给 stop code
        return [config.bugcheck_code]

    return ['/crash', config.crash_type]


def launch(exe: Path, args: list[str]) -> subprocess.Popen:
    """启动 NotMyFault。

    一律带 /accepteula：这个工具首次运行会打印完整许可协议并等人按键，
    在 Popen 里没人按键，就是一个永远不返回的卡死进程。

    崩溃/挂起类正常情况几秒内系统就完了，进程随内核一起消失，所以调用方拿到
    的 Popen 基本等不到正常退出 —— 等得到就说明没生效。

    Args:
        exe: NotMyFault 可执行文件。
        args: 参数列表。

    Returns:
        子进程句柄。
    """
    return subprocess.Popen(
        [str(exe), '/accepteula', *args],
        cwd=str(exe.parent),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )


def remove_leftover_service() -> None:
    """删掉 NotMyFault 留下来的 myfault 驱动服务项。

    驱动本身是运行时临时加载的，崩溃重启后注册表里通常会剩一个指向已不存在
    文件的服务键。它不影响启动和功能，纯粹是垃圾，恢复时顺手清掉。
    """
    try:
        result = subprocess.run(
            ['sc', 'delete', const.LEFTOVER_SERVICE_NAME],
            capture_output=True,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except OSError:
        return
    if result.returncode == 0:
        log.info(f'已清理残留驱动服务 {const.LEFTOVER_SERVICE_NAME}')


def launcher_exe() -> Path | None:
    """找出重启后要拉起的启动器路径。"""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable)

    from one_dragon.utils import os_utils

    work_dir = Path(os_utils.get_work_dir())
    for name in ('OneDragon-Launcher.exe', 'OneDragon-Launcher-CN.exe'):
        candidate = work_dir / name
        if candidate.is_file():
            return candidate
    return None


def register_resume_task(task_name: str) -> bool:
    r"""注册登录时以最高权限跑一条龙模式的计划任务。

    用计划任务而不是注册表 HKCU\Run：Run 项拉起的进程是普通权限，
    启动器会因此再弹一次 UAC，开机时没人点就卡住。计划任务加 /RL HIGHEST
    直接拿到高完整性令牌。

    Args:
        task_name: 计划任务名。

    Returns:
        是否注册成功。
    """
    exe = launcher_exe()
    if exe is None:
        log.warning('找不到启动器，跳过自恢复计划任务')
        return False

    try:
        result = subprocess.run(
            [
                'schtasks', '/Create', '/TN', task_name,
                '/SC', 'ONLOGON', '/RL', 'HIGHEST', '/F',
                '/TR', f'"{exe}" -o',
            ],
            capture_output=True,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except OSError:
        log.error('注册自恢复计划任务失败', exc_info=True)
        return False

    if result.returncode != 0:
        log.warning(f'注册自恢复计划任务失败 返回码 {result.returncode}')
        return False
    return True
def unregister_resume_task(task_name: str) -> None:
    """删掉自恢复计划任务。

    这个任务只在"崩溃后自动把一条龙拉起来"时有用，用完就该消失。
    留着它等于每开机一次就跑一次一条龙，那不是用户要的。
    """
    try:
        result = subprocess.run(
            ['schtasks', '/Delete', '/TN', task_name, '/F'],
            capture_output=True,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except OSError:
        return
    if result.returncode == 0:
        log.info(f'已删除自恢复计划任务 {task_name}')
def get_dump_type(exe: Path) -> str | None:
    """读 NotMyFault 眼里的当前转储类型。

    它认的是同一套 CrashControl 策略，但用的是自己的枚举（"Header" /
    "Full" 等）。用它可以和注册表读到的值互相印证，排查"我以为关了其实没关"。

    Args:
        exe: NotMyFault 可执行文件。

    Returns:
        形如 Header 的类型名；读不到时返回 None。
    """
    try:
        result = subprocess.run(
            [str(exe), '/accepteula', '/getdumptype'],
            capture_output=True,
            timeout=20,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        log.warning('查询转储类型失败', exc_info=True)
        return None

    output = (result.stdout + result.stderr).decode('utf-8', 'replace')
    for line in output.splitlines():
        if 'dump type is set to' in line:
            return line.split('set to', 1)[1].strip().strip('"')
    return None
