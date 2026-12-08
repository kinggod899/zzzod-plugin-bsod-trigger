"""插件常量：身份与运行行为。"""

APP_ID = "bsod_trigger"
APP_NAME = "手动蓝屏"
DEFAULT_GROUP = False  # 不进一条龙默认列表：蓝屏会重启整机，进默认列表太危险
NEED_NOTIFY = False
INTERNAL_APP = False

# NotMyFault 命令行版可执行文件名。放插件 assets/ 下，不依赖系统里装没装。
NOTMYFAULT_EXE_NAME = "notmyfaultc64.exe"

# 转储策略注册表位置
CRASH_CONTROL_KEY = r"SYSTEM\CurrentControlSet\Control\CrashControl"
# 崩溃后残留的驱动服务名，恢复时顺手删掉
LEFTOVER_SERVICE_NAME = "myfault"

# ─── 效果类型 ─────────────────────────────────────────────
# 取值来自 notmyfaultc64.exe 自己打印的用法表（实测 v4.6）。
EFFECT_CRASH = "crash"
EFFECT_HANG = "hang"
EFFECT_LEAK = "leak"
EFFECT_BUGCHECK = "bugcheck"
EFFECT_ALLOWED: tuple[str, ...] = (
    EFFECT_CRASH, EFFECT_HANG, EFFECT_LEAK, EFFECT_BUGCHECK,
)

# crash 类型（/crash N）
#   0x01 High IRQL fault (Kernel-mode)   0x02 Buffer overflow
#   0x03 Code overwrite                  0x04 Stack trash
#   0x05 High IRQL fault (User-mode)     0x06 Stack overflow
#   0x07 Hardcoded breakpoint            0x08 Double Free
#   0x09 Trigger HAL Timer Watchdog      0x0A Secure Kernel initiated
#   0x0B Hypervisor initiated
CRASH_TYPE_DEFAULT = "0x01"
CRASH_TYPE_ALLOWED: tuple[str, ...] = (
    "0x01", "0x02", "0x03", "0x04", "0x05", "0x06",
    "0x07", "0x08", "0x09", "0x0A", "0x0B",
)

# hang 类型（/hang N）
#   0x01 Hang with IRP   0x02 Hang with DPC   0x03 Deadlock
HANG_TYPE_DEFAULT = "0x01"
HANG_TYPE_ALLOWED: tuple[str, ...] = ("0x01", "0x02", "0x03")

# leak 类型（/leak N）
#   0x01 Paged Leak   0x02 Nonpaged Leak
LEAK_TYPE_DEFAULT = "0x01"
LEAK_TYPE_ALLOWED: tuple[str, ...] = ("0x01", "0x02")

# leak 默认每秒泄漏多少 KB、持续多少秒
LEAK_RATE_DEFAULT_KB = 1000
LEAK_RATE_MAX_KB = 1024 * 1024
LEAK_DURATION_DEFAULT_SECONDS = 30
LEAK_DURATION_MAX_SECONDS = 3600

# bugcheck 模式直接触发指定 stop code，形如 0x19 / 0x133
BUGCHECK_CODE_DEFAULT = "0x19"

# 崩溃后残留的驱动服务名同上；系统连续崩溃会触发启动修复，开机不满这个秒数就不许再崩一次
MIN_UPTIME_SECONDS = 180

# CrashControl\AutoReboot 的取值：1 自动重启，0 停在蓝屏页等人按键
AUTO_REBOOT_ON = 1
AUTO_REBOOT_OFF = 0

# 崩溃前后靠这两个文件交接状态，都放在 plugin_data/<APP_ID>/ 下
MARK_FILE_NAME = "pending_crash.txt"
BACKUP_FILE_NAME = "crash_control_backup.txt"
# 自恢复计划任务名。只在"崩溃后自动拉起一条龙"时存在，用完即删。
RESUME_TASK_NAME = "OneDragon-BsodResume"
