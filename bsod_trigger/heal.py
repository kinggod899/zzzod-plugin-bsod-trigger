"""开机自愈：崩溃重启后把改动还原干净。

这一段必须和"运行应用"解耦。原因很直接：蓝屏那一瞬间进程连同界面一起消失，
触发链后面的代码根本跑不到。如果恢复只挂在"用户再运行一次这个应用"上，
那崩溃后转储会一直关着、计划任务会一直留着，直到他想起来跑一遍 —— 那就成了
残留改动，与"不留后遗症"相反。

钩子放在工厂构造函数里：一条龙每次启动都会扫描插件、实例化工厂，走到这里
时看一眼有没有崩溃标记。没有标记就是空操作，开销是一次 exists()。

**标记只在真的还完原之后才删**。注册表写入需要管理员权限，一条龙的图形界面
未必总是提权运行；写不进去就保留标记和备份，下次启动再试。反过来"删了标记但
没还原"才是最坏的结局 —— 策略永远停在关掉的状态，而且再没人知道曾经改过。
"""

from __future__ import annotations

from pathlib import Path

from one_dragon.utils.log_utils import log

from . import const, dumper, runner

# 容差：写标记和计算开机时刻之间有微小间隔，太紧会把"没崩"误判成"崩了"
_BOOT_TIME_TOLERANCE_SECONDS = 30.0


def _read_marked_boot_at(mark_file: Path) -> float | None:
    """从标记文件里读出上次记录的开机时刻。"""
    try:
        for line in mark_file.read_text(encoding='utf-8').splitlines():
            name, _, raw = line.partition('=')
            if name.strip() == 'boot_at':
                return float(raw.strip())
    except (OSError, ValueError):
        log.error('读取崩溃标记失败', exc_info=True)
    return None


def _finish(mark_file: Path, backup_file: Path) -> bool:
    """还原收尾。备份还在说明没还成功，此时不能删标记。

    Args:
        mark_file: 崩溃标记文件。
        backup_file: 转储策略备份文件。

    Returns:
        是否已经彻底还完原（标记可以安全删除）。
    """
    if backup_file.exists():
        return False
    mark_file.unlink(missing_ok=True)
    return True


def heal_if_needed(plugin_data_dir: Path) -> str | None:
    """如果上次崩过，把转储策略、计划任务、驱动残留全部还原。

    Args:
        plugin_data_dir: plugin_data/<APP_ID>/ 目录。

    Returns:
        做了什么的一句话说明；没有待恢复的东西时返回 None。
    """
    mark_file = plugin_data_dir / const.MARK_FILE_NAME
    backup_file = plugin_data_dir / const.BACKUP_FILE_NAME

    if not mark_file.exists():
        return None

    marked_boot_at = _read_marked_boot_at(mark_file)
    # 标记里的开机时刻早于本次开机时刻 → 中间真的重启过，也就是真崩了
    crashed = (
        marked_boot_at is not None
        and marked_boot_at < runner.boot_time() - _BOOT_TIME_TOLERANCE_SECONDS
    )

    restored = dumper.restore_backup(backup_file)
    runner.remove_leftover_service()
    runner.unregister_resume_task(const.RESUME_TASK_NAME)
    settled = _finish(mark_file, backup_file)

    if not settled:
        log.warning('还原崩溃转储策略失败，保留标记待下次启动重试')
        return '还原转储策略失败（需要管理员权限），已保留标记，下次启动重试'

    if not crashed:
        return '上次触发未生效，已清理标记'
    return '上次崩溃已生效，已还原转储策略' if restored else '上次崩溃已生效，转储策略本来就是关的'
