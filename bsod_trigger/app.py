"""手动蓝屏：用微软官方 NotMyFault 主动制造内核级故障或资源泄漏。

四种效果，破坏性差很多，代码里按"系统会不会挂"分两条路走：

1. **leak（泄漏）** —— 不崩不重启。工具跑满指定秒数自己退出，系统回收内存。
   最安全的一档，随时可以中断，用来观察内存曲线或测 OOM 行为。
2. **crash / bugcheck（崩溃）** —— 走内核正常停机流程，缓存会 flush 到盘，
   文件系统安全。这条路上会先把崩溃转储关掉，避免留垃圾。
3. **hang（挂起）** —— 不走停机流程，系统直接僵住，只能长按电源强制断电。
   **这一档有文件系统风险**：未落盘的写入会丢，正在写的文件可能损坏。

崩溃/挂起类的前后顺序不能改：**先把后路铺好，再动手**。因为一旦动手，
本进程马上就会消失，后面的代码一行都跑不到。
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.base.operation.application.application_const import DEFAULT_GROUP_ID
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from zzz_od.application.zzz_application import ZApplication

from . import const, dumper, heal, runner
from .config import BsodTriggerConfig

if TYPE_CHECKING:
    from zzz_od.context.zzz_context import ZContext

STATUS_LEAK = '泄漏'
STATUS_DESTRUCTIVE = '破坏性'


class BsodTriggerApp(ZApplication):

    def __init__(self, ctx: ZContext, instance_idx: int | None = None,
                 group_id: str = DEFAULT_GROUP_ID) -> None:
        ZApplication.__init__(
            self,
            ctx=ctx,
            app_id=const.APP_ID,
            op_name=const.APP_NAME,
            need_check_game_win=False,
        )
        self._instance_idx: int = (
            instance_idx if instance_idx is not None else ctx.current_instance_idx
        )
        self._group_id: str = group_id

    # ─── 路径与配置 ──────────────────────────────────────

    @property
    def data_dir(self) -> Path:
        """插件数据目录，崩溃前后都从这里读写标记。"""
        return self.ctx.get_plugin_data_dir(const.APP_ID)

    @property
    def mark_file(self) -> Path:
        return self.data_dir / const.MARK_FILE_NAME

    @property
    def backup_file(self) -> Path:
        return self.data_dir / const.BACKUP_FILE_NAME

    @property
    def config(self) -> BsodTriggerConfig:
        return self.ctx.run_context.get_config(
            app_id=const.APP_ID,
            instance_idx=self._instance_idx,
            group_id=self._group_id,
        )

    @property
    def plugin_root(self) -> Path:
        """插件包根目录（工厂和 const 所在的那一层）。"""
        return Path(__file__).resolve().parent

    # ─── 1. 恢复上次残留 ─────────────────────────────────

    @operation_node(name='恢复上次残留', is_start_node=True, screenshot_before_round=False)
    def restore_last_run(self) -> OperationRoundResult:
        """再兜一次上次的残留。

        正常路径上，开机时工厂构造函数里的 heal 钩子已经把残留清掉了
        （见 heal.py），这里多数时候是空操作。留着它是为了覆盖一种情况：
        heal 钩子当时因为文件被占用之类的原因没跑成功，手动再运行一次应用
        还能补救，不至于永久停在被改过的状态。
        """
        detail = heal.heal_if_needed(self.data_dir)
        return self.round_success(detail if detail is not None else '没有待恢复的标记')

    # ─── 2. 检查环境 ─────────────────────────────────────

    @node_from(from_name='恢复上次残留')
    @operation_node(name='检查环境', screenshot_before_round=False)
    def check_env(self) -> OperationRoundResult:
        """任何一项不满足就中止，不碰系统。

        返回值同时用来分支：泄漏走安全的独立路径，其余三种走破坏性路径。
        """
        exe = runner.find_notmyfault(self.plugin_root)
        if exe is None:
            return self.round_fail(
                f'插件 assets 目录下找不到 {const.NOTMYFAULT_EXE_NAME}，'
                f'请把 NotMyFault 命令行版放进去'
            )

        if not runner.is_elevated():
            return self.round_fail('当前进程不是管理员，NotMyFault 无法加载内核驱动')

        # 顺带记一条工具自己看到的转储类型，方便对照注册表读数。
        # 实测：非管理员时 NotMyFault 连 /leak 都只打印用法，所以这个值
        # 只有在管理员进程里才有参考意义。
        dump_type = runner.get_dump_type(exe)
        if dump_type:
            log.info(f'NotMyFault 报告的转储类型: {dump_type}')

        effect = self.config.effect

        if effect == const.EFFECT_LEAK:
            # 泄漏不会崩，不用管开机时长和启动修复
            return self.round_success(STATUS_LEAK, data=exe)

        uptime = runner.system_uptime_seconds()
        if uptime < const.MIN_UPTIME_SECONDS:
            return self.round_fail(
                f'系统刚开机 {int(uptime)} 秒，连续崩溃会触发启动修复，本次不执行'
            )

        return self.round_success(STATUS_DESTRUCTIVE, data=exe)

    # ─── 3a. 泄漏路径（安全） ────────────────────────────

    @node_from(from_name='检查环境', status=STATUS_LEAK)
    @operation_node(name='执行内存泄漏', screenshot_before_round=False)
    def run_leak(self) -> OperationRoundResult:
        """跑内存泄漏。不会崩，跑满时长工具自己退出，内存由系统回收。

        这条路上不动转储策略、不写崩溃标记、不注册自恢复任务 —— 因为系统
        根本不会重启，那些准备全是多余的副作用。
        """
        delay = self.config.delay_seconds
        if delay > 0:
            log.info(f'{delay} 秒后开始泄漏')

        exe = runner.find_notmyfault(self.plugin_root)
        if exe is None:
            return self.round_fail('NotMyFault 不见了')

        args = runner.build_args(const.EFFECT_LEAK, self.config)
        before = self._free_memory_mb()

        try:
            proc = runner.launch(exe, args)
        except OSError:
            log.error('启动 NotMyFault 失败', exc_info=True)
            return self.round_fail('启动 NotMyFault 失败')

        log.info(f'开始泄漏 {args}，改按 Ctrl+C 或关闭一条龙可以中断')

        # 工具自己按 /duration 退出，这里等它；留一点余量避免边界抖动
        budget = self.config.leak_duration_seconds + delay + 30
        deadline = time.time() + budget
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            time.sleep(1)
        else:
            proc.kill()
            log.warning('泄漏进程超时未退出，已强制结束')

        after = self._free_memory_mb()
        return self.round_success(
            f'泄漏结束，可用内存 {before:.0f} MB -> {after:.0f} MB'
        )

    # ─── 3b. 破坏性路径：先铺后路 ───────────────────────

    @node_from(from_name='检查环境', status=STATUS_DESTRUCTIVE)
    @operation_node(name='准备恢复条件', screenshot_before_round=False)
    def prepare(self) -> OperationRoundResult:
        """崩之前必须先把后路铺好。

        备份失败就不往下走 —— 没有备份就关转储，等于把用户的原始设置弄丢。
        转储关不掉也不走 —— 那等于明知会留垃圾还崩。
        """
        # 记下备份是本次新写的还是之前就有的：本次新写但后面失败，要把它删掉，
        # 否则一个"从没成功改过"的旧备份会一直留着，下次还原时把系统改回更早的值
        backup_is_new = not self.backup_file.exists()

        if not dumper.save_backup(self.backup_file):
            return self.round_fail('无法备份当前转储策略，为免弄丢原始设置，本次不执行')

        if not dumper.disable_dump(keep_bsod_page=self.config.keep_bsod_page):
            if backup_is_new:
                self.backup_file.unlink(missing_ok=True)
            return self.round_fail(
                '无法确认崩溃转储已关闭（需要管理员权限，或策略被组策略锁定），'
                '本次不执行，否则会留下转储垃圾'
            )

        try:
            self.mark_file.parent.mkdir(parents=True, exist_ok=True)
            content = (
                f'boot_at={runner.boot_time():.3f}\n'
                f'crash_type={self.config.effect}\n'
            )
            # 必须 fsync：写完立刻就要崩，不落盘的话重启后这文件只剩一串 \x00
            # （实测踩过），自愈钩子读不出开机时刻，判定就失效了
            with open(self.mark_file, 'w', encoding='utf-8') as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            dumper.restore_backup(self.backup_file)
            if backup_is_new:
                self.backup_file.unlink(missing_ok=True)
            return self.round_fail('无法写入崩溃标记，本次不执行')

        note = '转储已关闭，停屏等按键' if self.config.keep_bsod_page else '转储已关闭'
        # 再问一次工具，确认它眼里也是关的 —— 注册表读数和工具读数都通过才算稳
        exe = runner.find_notmyfault(self.plugin_root)
        if exe is not None:
            dump_type = runner.get_dump_type(exe)
            if dump_type:
                note += f'（工具报告 {dump_type}）'
        if self.config.auto_resume:
            note += '，自恢复任务已注册' if runner.register_resume_task(const.RESUME_TASK_NAME) \
                else '，自恢复任务注册失败'

        return self.round_success(note)

    # ─── 3c. 倒计时 ──────────────────────────────────────

    @node_from(from_name='准备恢复条件')
    @operation_node(name='倒计时', screenshot_before_round=False)
    def countdown(self) -> OperationRoundResult:
        """留出关掉其他程序的时间。配置为 0 时不停。"""
        delay = self.config.delay_seconds
        if delay <= 0:
            return self.round_success('不等待')
        log.info(f'{delay} 秒后触发 {self.config.effect}')
        return self.round_success(f'等待 {delay} 秒', wait=delay)

    # ─── 4. 触发 ─────────────────────────────────────────

    @node_from(from_name='倒计时')
    @operation_node(name='触发', screenshot_before_round=False)
    def trigger(self) -> OperationRoundResult:
        """起 NotMyFault。系统崩掉或僵住时这个节点不会有返回值。

        能走到轮询退出，只有两种可能：工具自己报错退了（系统没事），
        或者两分钟都没反应。两种都要把改动还原。

        注意 hang 这一档：系统僵住时这个进程根本没机会返回，所以超时分支
        在 hang 上通常不会触发 —— 人力长按电源才是实际结局。
        """
        exe = runner.find_notmyfault(self.plugin_root)
        if exe is None:
            self._rollback()
            return self.round_fail('NotMyFault 不见了')

        effect = self.config.effect
        args = runner.build_args(effect, self.config)

        try:
            proc = runner.launch(exe, args)
        except OSError:
            self._rollback()
            log.error('启动 NotMyFault 失败', exc_info=True)
            return self.round_fail('启动 NotMyFault 失败')

        log.info(f'已提交 {effect} 请求 {args}，等待系统响应')

        deadline = time.time() + 120
        while time.time() < deadline:
            if proc.poll() is not None:
                self._rollback()
                return self.round_fail(
                    f'NotMyFault 提前退出，返回码 {proc.returncode}，系统未受影响'
                )
            time.sleep(2)

        self._rollback()
        return self.round_fail('等待 120 秒系统仍无反应，已还原改动')

    # ─── 收尾 ────────────────────────────────────────────

    def _rollback(self) -> None:
        """把本次改动全部还原，让系统回到运行前的状态。

        还原失败时保留标记：下次启动的自愈钩子还会再试一次，
        比"标记删了但策略停在被改过的状态"安全。
        """
        dumper.restore_backup(self.backup_file)
        runner.unregister_resume_task(const.RESUME_TASK_NAME)
        if self.backup_file.exists():
            log.warning('还原崩溃转储策略失败，保留标记待下次启动重试')
            return
        self.mark_file.unlink(missing_ok=True)
        log.info('已还原崩溃转储策略')

    @staticmethod
    def _free_memory_mb() -> float:
        """当前可用物理内存（MB），用来给泄漏效果做前后对比。"""
        try:
            import psutil

            return psutil.virtual_memory().available / (1024 * 1024)
        except Exception:
            log.warning('读取内存用量失败', exc_info=True)
            return 0.0
