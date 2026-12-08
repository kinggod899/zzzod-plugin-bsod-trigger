"""手动蓝屏插件的应用工厂。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.application.application_config import ApplicationConfig
from one_dragon.base.operation.application.application_factory import ApplicationFactory
from one_dragon.base.operation.application_base import Application
from one_dragon.utils.log_utils import log

from . import const, heal
from .app import BsodTriggerApp
from .config import BsodTriggerConfig

if TYPE_CHECKING:
    from zzz_od.context.zzz_context import ZContext


class BsodTriggerFactory(ApplicationFactory):

    def __init__(self, ctx: ZContext) -> None:
        ApplicationFactory.__init__(self, const)
        self.ctx: ZContext = ctx
        self._heal_after_crash()

    def _heal_after_crash(self) -> None:
        """一条龙每次启动都会实例化工厂，借这里做崩溃后的自愈。

        蓝屏时进程连同触发链一起消失，恢复代码永远跑不到，所以不能把它放在
        应用执行流程里 —— 见 heal.py 的说明。这里出错只记日志，不能让插件加载失败。
        """
        try:
            detail = heal.heal_if_needed(self.data_dir)
        except Exception:
            log.error('崩溃后自愈失败', exc_info=True)
            return
        if detail is not None:
            log.info(f'手动蓝屏插件: {detail}')

    def create_application(self, instance_idx: int, group_id: str) -> Application:
        return BsodTriggerApp(self.ctx, instance_idx=instance_idx, group_id=group_id)

    def create_config(self, instance_idx: int, group_id: str) -> ApplicationConfig:
        return BsodTriggerConfig(instance_idx=instance_idx, group_id=group_id)

    # 不覆写 create_run_record：DEFAULT_GROUP=False 时不保存完成状态。
    # 蓝屏会把进程连同记录写入一起掐掉，就算存了也是半截，不如不存。
