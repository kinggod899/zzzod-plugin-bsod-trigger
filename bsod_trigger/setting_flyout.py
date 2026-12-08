"""手动蓝屏的设置弹窗。

按破坏性分三组摆，越靠下越狠，警告直接写在选项的 content 里 —— 用户不用
翻文档就知道勾这个会发生什么。
"""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout

from one_dragon.base.config.config_item import ConfigItem
from one_dragon_qt.utils.config_utils import get_prop_adapter
from one_dragon_qt.widgets.app_setting.app_setting_flyout import AppSettingFlyout
from one_dragon_qt.widgets.setting_card.combo_box_setting_card import (
    ComboBoxSettingCard,
)
from one_dragon_qt.widgets.setting_card.spin_box_setting_card import (
    SpinBoxSettingCard,
)
from one_dragon_qt.widgets.setting_card.switch_setting_card import (
    SwitchSettingCard,
)
from one_dragon_qt.widgets.setting_card.text_setting_card import TextSettingCard

from . import const
from .config import BsodTriggerConfig

# ─── 选项表 ──────────────────────────────────────────────
# ConfigItem 的 desc 会替换卡片的说明文字（见 combo_box_setting_card 的
# _update_desc），所以每一项都把「会发生什么」写进去。

_EFFECT_OPTIONS: list[ConfigItem] = [
    ConfigItem(
        '内存泄漏（安全，不崩不重启）', const.EFFECT_LEAK,
        desc='让内核持续泄漏内存，跑满时长后自动停止，系统会回收。最安全的一档，'
             '可以随时中断，适合观察内存曲线。',
    ),
    ConfigItem(
        '蓝屏崩溃（走正常停机，文件系统安全）', const.EFFECT_CRASH,
        desc='触发内核崩溃，系统走正常停机流程：缓存会 flush 到盘，然后自动重启。'
             '所有未保存的程序会丢，但磁盘数据不会坏。',
    ),
    ConfigItem(
        '指定 stop code 崩溃', const.EFFECT_BUGCHECK,
        desc='直接让系统以指定的 bugcheck 码停机，同样是正常停机流程。'
             '用于复现特定错误码的蓝屏。',
    ),
    ConfigItem(
        '系统挂起（危险，须长按电源）', const.EFFECT_HANG,
        desc='⚠ 让系统彻底僵住：画面冻结、鼠标不动、不自动重启，只能长按电源强制断电。'
             '不走正常停机流程，所以未落盘的写入会丢，正在写的文件可能损坏。',
    ),
]

_CRASH_TYPE_OPTIONS: list[ConfigItem] = [
    ConfigItem('0x01 高 IRQL 故障（内核态）', '0x01', desc='最经典的蓝屏，对应 0xD1'),
    ConfigItem('0x02 缓冲区溢出', '0x02', desc='对应 0xC2 BAD_POOL_CALLER'),
    ConfigItem('0x03 代码覆写', '0x03', desc='对应 0xC3 DRIVER_PORTION_MUST_BE_NONPAGED'),
    ConfigItem('0x04 栈破坏', '0x04', desc='对应 0xF7 DRIVER_OVERRAN_STACK_BUFFER'),
    ConfigItem('0x05 高 IRQL 故障（用户态）', '0x05', desc='用户态发起的高 IRQL 故障'),
    ConfigItem('0x06 栈溢出', '0x06', desc='内核栈溢出'),
    ConfigItem('0x07 硬编码断点', '0x07', desc='对应 0x80000003 BREAKPOINT，可能被调试器截获'),
    ConfigItem('0x08 重复释放', '0x08', desc='Double Free'),
    ConfigItem('0x09 触发 HAL 定时器看门狗', '0x09', desc='需要 HAL 看门狗支持'),
    ConfigItem('0x0A 安全内核发起', '0x0A', desc='需要开启基于虚拟化的安全（VBS）'),
    ConfigItem('0x0B Hypervisor 发起', '0x0B', desc='需要开启 Hyper-V，否则无反应'),
]

_HANG_TYPE_OPTIONS: list[ConfigItem] = [
    ConfigItem('0x01 IRP 挂起', '0x01', desc='⚠ 挂起 IRP 处理，系统僵死'),
    ConfigItem('0x02 DPC 挂起', '0x02', desc='⚠ 挂起 DPC，比 IRP 更容易彻底卡死'),
    ConfigItem('0x03 死锁', '0x03', desc='⚠ 制造内核死锁'),
]

_LEAK_TYPE_OPTIONS: list[ConfigItem] = [
    ConfigItem('0x01 分页池泄漏', '0x01', desc='泄漏分页池，可以被换出到磁盘，风险较低'),
    ConfigItem('0x02 非分页池泄漏', '0x02', desc='泄漏非分页池，直接吃物理内存，更容易拖垮系统'),
]


class BsodTriggerSettingFlyout(AppSettingFlyout):
    """手动蓝屏的设置弹窗。"""

    def _setup_ui(self, layout: QVBoxLayout) -> None:
        self.effect_opt = ComboBoxSettingCard(
            icon='', title='效果类型',
            content='选哪种效果。越靠后破坏性越大，警告写在每一项的说明里',
            options_list=_EFFECT_OPTIONS,
            margins=self.card_margins,
        )
        layout.addWidget(self.effect_opt)

        # ─── 泄漏参数 ───
        self.leak_type_opt = ComboBoxSettingCard(
            icon='', title='泄漏类型',
            content='只在效果类型选「内存泄漏」时生效',
            options_list=_LEAK_TYPE_OPTIONS,
            margins=self.card_margins,
        )
        layout.addWidget(self.leak_type_opt)

        self.leak_rate_opt = SpinBoxSettingCard(
            icon='', title='泄漏速率（KB/s）',
            content='每秒吃掉多少内存。1000 KB/s 跑 30 秒约 30 MB，很温和',
            minimum=1, maximum=1048576,
            margins=self.card_margins,
        )
        layout.addWidget(self.leak_rate_opt)

        self.leak_duration_opt = SpinBoxSettingCard(
            icon='', title='泄漏持续（秒）',
            content='到时间工具自己退出，泄漏的内存由系统回收',
            minimum=1, maximum=3600,
            margins=self.card_margins,
        )
        layout.addWidget(self.leak_duration_opt)

        # ─── 崩溃参数 ───
        self.crash_type_opt = ComboBoxSettingCard(
            icon='', title='崩溃类型',
            content='只在效果类型选「蓝屏崩溃」时生效',
            options_list=_CRASH_TYPE_OPTIONS,
            margins=self.card_margins,
        )
        layout.addWidget(self.crash_type_opt)

        self.bugcheck_opt = TextSettingCard(
            icon='', title='stop code',
            content='只在「指定 stop code 崩溃」时生效，形如 0x19、0x133',
            input_placeholder='0x19',
            margins=self.card_margins,
        )
        layout.addWidget(self.bugcheck_opt)

        # ─── 挂起参数 ───
        self.hang_type_opt = ComboBoxSettingCard(
            icon='', title='挂起类型',
            content='⚠ 只在效果类型选「系统挂起」时生效。三种都需要长按电源才能恢复',
            options_list=_HANG_TYPE_OPTIONS,
            margins=self.card_margins,
        )
        layout.addWidget(self.hang_type_opt)

        # ─── 通用 ───
        self.delay_opt = SpinBoxSettingCard(
            icon='', title='动手前等待（秒）',
            content='倒计时期间可以关掉不想丢的程序；破坏性效果会终止所有未保存的内容',
            minimum=0, maximum=300,
            margins=self.card_margins,
        )
        layout.addWidget(self.delay_opt)

        self.keep_page_opt = SwitchSettingCard(
            icon='', title='崩完停在蓝屏页（不自动重启）',
            content='开着能看到完整蓝屏界面、bugcheck 代码和进度，需要手动按电源键重启；'
                    '关着则十秒左右自动重启。对「内存泄漏」无效（不崩）',
            margins=self.card_margins,
        )
        layout.addWidget(self.keep_page_opt)

        self.resume_opt = SwitchSettingCard(
            icon='', title='崩溃重启后自动拉起一条龙',
            content='开启后会注册一个最高权限的登录计划任务；对「内存泄漏」无效（不重启）',
            margins=self.card_margins,
        )
        layout.addWidget(self.resume_opt)

    def init_config(self) -> None:
        config: BsodTriggerConfig = self.ctx.run_context.get_config(
            app_id=const.APP_ID,
            instance_idx=self.ctx.current_instance_idx,
            group_id=self.group_id,
        )
        self.effect_opt.init_with_adapter(get_prop_adapter(config, 'effect'))
        self.leak_type_opt.init_with_adapter(get_prop_adapter(config, 'leak_type'))
        self.leak_rate_opt.init_with_adapter(get_prop_adapter(config, 'leak_rate_kb'))
        self.leak_duration_opt.init_with_adapter(
            get_prop_adapter(config, 'leak_duration_seconds'))
        self.crash_type_opt.init_with_adapter(get_prop_adapter(config, 'crash_type'))
        self.bugcheck_opt.init_with_adapter(get_prop_adapter(config, 'bugcheck_code'))
        self.hang_type_opt.init_with_adapter(get_prop_adapter(config, 'hang_type'))
        self.delay_opt.init_with_adapter(get_prop_adapter(config, 'delay_seconds'))
        self.keep_page_opt.init_with_adapter(get_prop_adapter(config, 'keep_bsod_page'))
        self.resume_opt.init_with_adapter(get_prop_adapter(config, 'auto_resume'))
