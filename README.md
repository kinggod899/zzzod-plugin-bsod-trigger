# 手动蓝屏（bsod_trigger）

用微软官方 Sysinternals 的 [NotMyFault](https://learn.microsoft.com/sysinternals/downloads/notmyfault)
在一条龙里主动制造内核级故障或资源泄漏。重心不是「怎么崩」，而是**崩完不留垃圾**。

## ⚠️ 先读这段

这个插件会让电脑蓝屏、或者彻底僵住。**它会终止所有未保存的工作**，
游戏、浏览器、正在跑的其他自动化全部重来。

「系统挂起」那一档更狠：不走正常停机流程，只能长按电源强制断电，
未落盘的写入会丢、正在写的文件可能损坏。

不接受的请不要安装。

## 四种效果

| 效果 | 命令 | 破坏性 | 后果 |
| --- | --- | --- | --- |
| 内存泄漏 | `/leak N` | 安全 | 不崩不重启，跑满时长自动停，系统回收内存 |
| 蓝屏崩溃 | `/crash N` | 走正常停机 | 缓存 flush 到盘，磁盘数据不坏；未保存程序全丢 |
| 指定 stop code | `<code>` | 走正常停机 | 同上，用于复现特定错误码 |
| 系统挂起 | `/hang N` | **危险** | 画面冻结、鼠标不动、须长按电源；文件系统有风险 |

## 为什么崩溃不留垃圾

Windows 默认每次崩溃都往 `C:\Windows\MEMORY.DMP` 写内核转储，还可能在
`C:\Windows\Minidump` 攒小文件。转储对「只想崩一下」毫无价值，所以触发前把
注册表 `CrashControl\CrashDumpEnabled` 改成 0：不写转储、蓝屏页也不再等写盘。

原始值先备份到 `plugin_data/bsod_trigger/crash_control_backup.txt`，崩溃重启后还原。

## 崩溃之后谁收拾

蓝屏那一瞬间进程连同界面一起消失，触发链后面的代码根本跑不到。所以恢复不能挂在
「用户再运行一次应用」上，钩子在**工厂构造函数**里（`heal.py`）：

一条龙每次启动都会扫描插件、实例化工厂，走到这里看一眼 `pending_crash.txt` 在不在。
在就说明上次是崩着退出的，还原转储策略、删残留的 `myfault` 驱动服务项、删自恢复
计划任务，然后清标记。没标记时开销就是一次 `exists()`。

**还原失败会保留标记**。注册表写入要管理员权限，写不进去就留着下次启动再试。
反过来「删了标记但没还原」才是最坏结局：策略永远停在关掉的状态，而且没人知道改过。

## 两个实跑踩过的坑（已修）

**坑一：注册表写成功 ≠ 生效。** 第一次实跑时日志写着「转储已关闭」、写调用也返回成功，
但崩溃时内核读到的还是旧值 3，照样写了 Minidump。改动只在内存 hive 里，没落盘就被
崩溃带走了。现在写完立刻 `RegFlushKey`（ctypes 调 advapi32，`winreg` 不暴露这个函数）
并重新读句柄核对，核对不过就中止触发。

**坑二：标记文件全变 `\x00`。** 崩溃后 `pending_crash.txt`（41 字节）和
`crash_control_backup.txt`（32 字节）只剩零字节，内容还在页缓存里没写盘。这会让自愈
钩子读不出开机时刻，判定直接失效。现在两个文件写完都 `flush + fsync`，
`restore_backup` 也会识别全零内容、不当有效备份。

## 看不到蓝屏页？

实跑踩过：转储创建失败（`volmgr` 事件 161，`BugCheckProgress 0x45`）会让 Windows
跳过蓝屏渲染直接重启，看到的只是一闪而过的花屏。

设置里有「崩完停在蓝屏页（不自动重启）」开关，打开后把 `AutoReboot` 设成 0，
系统会停在蓝屏页显示 bugcheck 代码，需手动按电源键重启。

## 必须是管理员

NotMyFault 要加载内核驱动 `myfault.sys`。**非管理员进程下它连 `/leak` 都只打印用法**
（实测：`/getdumptype` 能工作，四个动手类参数全被拒）。一条龙启动器本身由 pyuac 提权，
插件跑在框架进程里天然是管理员。

## 安装

一条龙里 **插件 → 插件管理 → 导入 ZIP**，选 Release 里的 `bsod_trigger.zip`。

## 开发

```shell
# 校验（需要脚本目录在 PYTHONPATH）
set PYTHONPATH=scripts
python scripts/validate_plugin.py --repo . --strict

# 打包
python scripts/build_zip.py --repo . --out dist
```

本地调试时把 `bsod_trigger/` 整个目录放到主仓 `plugins/.dev/` 下即可，
一条龙会直接加载，不需要打包。

## 已知边界

- **开机不满 3 分钟不执行**（崩溃类）：Windows 连续判定启动失败会进自动修复界面，那时一条龙不会起来。
- **BitLocker**：正常由 TPM 放行；如果崩溃前后固件状态变了，会要求恢复密钥，重启后停在恢复页。
- **笔记本**：没插电且电量低时，重启过程中可能直接关机。
- **0x0A / 0x0B 依赖环境**：分别需要 VBS 和 Hyper-V，没开时无反应。
