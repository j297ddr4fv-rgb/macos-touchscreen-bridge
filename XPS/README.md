# 把 Linux 触屏笔电用作 Mac 的触摸副屏

[![Bridge license MITNC-1.0](https://img.shields.io/badge/Bridge-MITNC--1.0-b42318.svg)](../LICENSES/LicenseRef-MITNC-1.0.txt) [![Upstream license MIT](https://img.shields.io/badge/Upstream-MIT-2463a6.svg)](../LICENSES/MIT.txt)

[项目首页](../README.md) · [English setup](SETUP.md) · [测试数据](Evidence/public-build.md)

我们手上已经有一台 Dell XPS 13 触屏笔电。第一步是让它全屏显示 Mac 的扩展桌面，第二步才是让手指点到的地方收到触摸。Linux 继续管理内置的 ELAN 触摸屏，Mac 通过雷电网络传送画面，同时接收触点。

常见的外接触摸屏由 USB 线把实体数字化器接到 Mac。这里，显示和输入可以分别处理。Mac 在枚举自己创建的 USB 触摸设备时写入目标显示器的 UUID。确认 WindowServer 已经把两者关联后，才转发 Linux 端采集的触点。AppKit 测试窗口收到了 `NSTouchTypeDirect`，完成轻点、拖动和双指缩放。

**可以借鉴的部分**包括 [USB 设备与显示器的绑定](Mac/Bind.hpp)、[触点的按下和释放](Mac/Reports.hpp)、[坐标换算](SDK/README.md)和[焦点变化时的暂停与恢复](session.py)。其他笔电需要核实各自的面板型号、输入协议、窗口判断和缩放比例。具体改动位置和帧格式见[移植指南](PORTING.md)。实测使用扩展桌面，镜像模式会被程序拒绝。

> [!WARNING]
> 这是针对特定组合的实验。Chromium 159 网页区域曾在静止按住约 0.18 秒后失去输入响应。请避开支付、删除等敏感控件，发生异常时不要连续补点。详见[已知问题](#chromium-窗口失去输入响应)。

## 2026 年 12 月 31 日启动修复

部分机器上，WindowServer 已经确认绑定，回查最近 15 秒的日志却找不到对应记录。旧版会报 `No verified XPS attachment` 并停止转发。

新版在创建虚拟 USB 设备前订阅本次绑定事件。看到 `BackBoard confirmed (live)` 表示实时记录通过校验，`BackBoard confirmed (history)` 表示通过历史记录确认。两种方式都要求设备编号和目标屏幕匹配。无法确认时，程序仍会阻止输入。这个修复只处理启动校验，Chromium 的按压问题仍需单独注意。

## 不依赖 ms 的独立使用方式

### 先核对环境

- Mac mini，Apple silicon，macOS 27.0（26A425），Xcode 27 SDK。需要先有名为 `XPS-HEVC-60` 的非主屏，逻辑尺寸 1440 × 900，2× 缩放。创建虚拟屏和配置 Sunshine 的步骤由现有投屏方案负责。
- Dell XPS 13 9340，Ubuntu 24.04.4，GNOME Shell 46，ELAN900C 04F3:4216 面板。Moonlight 全屏显示 Mac 的 `Desktop` 串流，分辨率 2880 × 1800。画面裁切、旋转或黑边都会影响坐标。
- 两机通过雷电 IPv4 网络互通。Mac 使用已核实主机公钥的 SSH 别名。Linux 登录账号应具备目标触摸设备的读权限，桌面用户必须能访问当前 GNOME 会话总线。不要为了测试给全部输入设备开放权限。
- 下方命令从各自机器上的 `XPS/` 目录执行。编译和离线测试不需要连接 Linux，也不要求管理员权限。Mac 的实机 USB 控制器需要管理员授权，程序使用 `sudo -n`。只运行已经审阅过的源代码，不为可被普通用户改写的程序配置永久免密提权。

### 在 Mac 上编译和离线测试

```sh
./Mac/build.sh
./Mac/pad.sh
/usr/bin/python3 -B -m unittest discover -v -s Tests
```

### 在 Linux 上准备前台窗口检查

用 GNOME 桌面账号执行。第一条命令在单独的 D-Bus 会话运行测试，不读取真实桌面窗口。检查[扩展源码](Linux/gnome/)后再安装。GNOME 可能需要在下次登录时才能发现新扩展。

```sh
GIO_USE_VFS=local dbus-run-session -- gjs -m Tests/gnome_focus.js
(cd Linux/gnome && gnome-extensions pack --extra-source=focus.js .)
gnome-extensions install Linux/gnome/xps-touch-focus@j297ddr4fv-rgb.github.io.shell-extension.zip
gnome-extensions enable xps-touch-focus@j297ddr4fv-rgb.github.io
```

Moonlight 需要使用 `stream <Mac 的雷电地址> Desktop`，并带独立参数 `--resolution 2880x1800 --display-mode fullscreen`。实际程序路径、所属账号、窗口类别、全屏状态和前台窗口都要匹配。锁屏或检查失败时停止转发。诊断命令和卸载方法见[配置说明](SETUP.md)。

### 在 Mac 上配置并分阶段验证

```sh
mkdir -p "$HOME/.config/xps-touch"
cp -n profile.example.json "$HOME/.config/xps-touch/profile.json"
```

编辑复制出来的文件。[示例](profile.example.json)中的地址仅用于说明。填入本机 SSH 别名 `ssh_host`、Linux 地址 `linux_address`、Mac 串流地址 `stream_address`、Mac 雷电路由接口 `interface`、Linux 桌面账号 `desktop_user` 和 Moonlight 实际可执行文件绝对路径 `moonlight_executable`。也可以通过 `XPS_TOUCH_CONFIG` 指定另一个绝对路径。无需在文件里放密码或私钥。

```sh
/usr/bin/python3 -IB bridge.py check-config
/usr/bin/python3 -IB bridge.py simulate --seconds 10
/usr/bin/python3 -IB bridge.py probe
```

依次验证配置、跨机内存回放和设备状态。确认显示器参数正确、`focused` 为真、`contacts` 为零，再进行下一步。如已在使用触摸桥，先停止原有会话。

**下面的命令会发出真实触摸输入。** 请先把无敏感操作的测试窗口放到副屏，抬起手指。首次建议只运行 10 秒，必要时在启动它的终端按 Control-C 结束。

```sh
/usr/bin/python3 -IB bridge.py live --seconds 10
```

若后台进程已经可以非交互地取得必要权限，日常开关可使用同一份源码中的会话控制器。以下三条命令按需分别执行。关闭触摸会保留视频。

| Mac 命令 | 作用 |
| --- | --- |
| `/usr/bin/python3 -IB session.py on` | 启动并管理原生触摸 |
| `/usr/bin/python3 -IB session.py status` | 查看运行、暂停或保护状态 |
| `/usr/bin/python3 -IB session.py off` | 释放面板、停止等待并撤掉虚拟 USB 设备 |

## 可选的 ms 投屏集成

以下命令适合已有 MacExtendedDisplay 和配套 `display-control` 的环境。通用安装请使用上方独立模式。仓库没有打包视频发送端、接收端或原有虚拟屏管理程序。

| 在 Mac 终端执行 | 效果 |
|---|---|
| `ms on` | 打开原有扩展屏，等待全屏 Moonlight 就绪后尝试启用触摸 |
| `ms status` | 查看屏幕、串流和原生触摸状态 |
| `ms touch off` | 只关闭触摸桥，保留画面和原有鼠标输入 |
| `ms touch on` | 为已经打开的扩展屏重新启用触摸 |
| `ms touch status` | 查看触摸是否工作和本次会话触点统计 |
| `ms touch sdk` | 打印 Swift 原始触摸报告解码器的路径 |
| `ms touch mapping` | 输出设备、坐标变换和报告字段的 JSON 说明 |
| `ms off` | 先停触摸，再按原有流程关闭扩展屏 |

启动时先把手从 XPS 屏上抬开。切出 Moonlight 时，触摸屏会交还 Linux。切回同一串流进程后，程序会重新检查窗口、触点和显示器。手动停用后不会因为切回窗口而恢复，下次执行 `ms on` 会再尝试开启。

**如果触摸或鼠标异常**，先切出 Linux 端 Moonlight，或在 Mac 执行 `ms touch off`。还可尝试按住 Mac 键盘上的 Control 和 Option 约 1.2 秒。这个快捷键已写入程序，尚未用实体键盘专门验证。停止触摸后，Moonlight 自身可能仍把手指当作鼠标。

## 切换窗口后的恢复

已经连接的 Moonlight 暂时失去焦点时，触摸会交还 Linux。即使在重新绑定期间再次切走或手指仍按着，服务也会等待。回到同一个串流进程，焦点稳定且手指全部抬起后再接管。手动执行 `ms touch off` 仍会终止等待，不会自行重开。

若状态显示“等待”或“保护中”，先让 Moonlight 保持前台并抬手几秒。若明确显示“已停止”并附带错误，可用 `ms touch on` 重新开启，无需重启整条串流。实际断流、损坏数据和更换接收进程仍会停止旧会话。

## Chromium 窗口失去输入响应

在这台 macOS 27.0 上，Chrome 159 网页区域静止按住约 0.18 秒后可能只收到按下，随后不响应点击。ChatGPT 窗口也出现过相近的手势记录。Computer Use 保护无法覆盖此问题。不要反复补点，窗口退出时可能出现迟到的点击。重连触摸设备未能解开已经卡住的页面。

同版本 Chrome for Testing 162.0.8228.0 开启原生网页触摸功能 `MacDirectTouchEvents` 后，11 次触摸均收到结束事件。测试时的 ChatGPT 版本内置 Chromium 159，尚未验证可用的应用内修复。触摸桥仍按原配置运行。见[脱敏测试数据](Evidence/chromium-touch.json)。

## Computer Use 自动保护

独立会话控制器和可选的 `ms` 集成都启用此保护。检测到 ChatGPT Computer Use 辅助进程启用了与自动操作相关的输入过滤器，触摸桥会停止转发，释放 Linux 触摸屏并撤掉 Mac 虚拟触摸设备。视频串流继续。期间 Moonlight 可能把触摸当作鼠标，原生多指暂时不可用。

过滤器清除后，程序等待约 1 秒，再核对同一 Moonlight 进程、窗口焦点、手指是否全部离屏以及显示器绑定。实测从测试窗口关闭到恢复约 3 秒。用 `ms touch status` 查看状态。在保护期间执行 `ms touch off` 会取消自动恢复。

保护只查询 Quartz 过滤器的状态与所属程序，不读取输入内容。它按本机观察到的特征判断，不会只因辅助进程驻留就停用触摸。系统接口报错时会先暂停。若客户端更新后过滤器特征变化，或操作与手势恰好同时发生，仍可能漏判。保护影响正常使用时，可临时执行 `ms touch off`，待操作结束后再执行 `ms touch on`。

## 开发应用时的坐标换算

**普通 AppKit 触摸直接使用 `touch.location(in: view)`。** 只有直接读取 XPS 的第 1 号原始 USB HID 报告时，才需要把 X、Y 恢复到整块屏幕的范围。

使用 [Swift 解码器](SDK/XPSTouch.swift)和[接入示例](SDK/README.md)。Swift 项目把 `ms touch sdk` 输出的文件加入目标后，调用 `XPSTouch.touches(bytes, in: view)` 即可取得视图内的触点位置。已有代码如果手动乘过 2，迁移时删掉原来的乘法。不要在原生 AppKit 输入、Linux 触摸数据或窗口坐标上重复换算。

例如，XPS 原始值约 (8192, 8192) 对应 1440 × 900 屏幕的中心 (720, 450)。漏掉还原会误算成 (360, 225)，越靠右下，误差越大。修复不改变 HID 字节和系统触摸行为。

在钢琴应用的离线复现里，直接按完整报告量程解读只命中 1/25 个目标键。通过解码器，25/25 个键全部命中。另从单指位置摘要重建了 124 个按下状态采样，解码结果和已修复钢琴的判键结果完全一致。十指报告、部分抬起、空报告及嵌套视图另有测试覆盖。

## 验证结果

- 测试应用从 AppKit 的手势识别器收到了带有设备信息的 `NSTouchTypeDirect`。中心点落在 (720, 450)，并完成单击、拖动、双指缩放。每个识别器都可能收到同一根手指，不能把回调条数当作手指数。
- 最终版 90 秒真机测试中，Linux 记录 32 次按下。macOS 记录 32 次进入、32 次按下、32 次抬起、32 次离开。988 份 USB 输入报告全部完成。使用者确认触摸有效且鼠标正常。这轮实际同时最多一指。双指缩放通过受控的 AppKit 测试，十指通过软件回放。
- 之前的测试版保留了悬停状态。用户在 ChatGPT 中遇到触摸和鼠标同时失效，断开设备时系统取消了 29 条路径。新版删除辅助触点，抬指时同时清掉 Tip Switch 与 In Range。复测没有残留取消，尚不能证明此前问题只有一个原因。
- 雷电 SSH 回显的 100 次采样中位数为 0.829 毫秒，95 分位为 1.042 毫秒。这个值不包含屏幕采样、应用处理和视频回传。
- 12 月 31 日的[全部 79 项测试](Evidence/tests-2026-12-31.txt)通过，其中新增 11 项绑定验证测试。初版的 68 项自动测试覆盖报告格式、坐标、两万次连续点按、异常断流、焦点变化、控制命令与安装回滚。安装后已实际用 `ms touch on` 和 `ms touch status` 确认接入。为保持当前串流，未主动执行真实的整套关屏再开屏操作。

原始计数摘要见 [results.json](Evidence/results.json)，测试窗口记录见 [appkit.txt](Evidence/appkit.txt)，初版测试清单见 [tests.txt](Evidence/tests.txt)。

## 延迟和坐标

同一对机器、同一条雷电 SSH 链路，用合成触点从 Linux 开始处理时计时。最终版本并行向 GNOME Shell 查询锁屏与焦点，必须同时通过，才能把触点交给 Mac。触点统计延后到抬指后写入，Mac 端维持已验证的 1,000 Hz USB 中断设置。

| 软件链路 | 中位数 | 95 分位 |
|---|---:|---:|
| 初版首触到 Mac 收包 | 5.39 ms | 7.01 ms |
| 优化版首触到 Mac 收包，首轮 | 2.37 ms | 2.95 ms |
| 优化版首触到 Mac 收包，复测 300 次 | 2.42 ms | 3.01 ms |
| 优化版移动到 Mac 收包，复测 900 次 | 0.35 ms | 0.44 ms |

首轮优化测试有一次约 35 ms 的异常长等待。复测的首触最大值为 7.41 ms。两端时钟经双向采样对齐，单向结果存在约 0.2–0.3 ms 的估计不确定性。这里没有测触摸芯片扫描、应用绘制、视频编码、解码和面板刷新。60 Hz 显示器一帧约 16.7 ms，手指到屏幕画面变化所用的时间会更长。

在 AppKit 专用测试窗口还做了四轮 5 × 5 对照。旧版和候选版各测 50 次，100 次均命中目标整数坐标。Linux 开始处理到 AppKit 接收的估计中位数为 7.71 ms 和 4.78 ms。候选版同时试了即时 USB 中断，Mac 收包至 AppKit 回调的中位数反而从 2.02 ms 变为 2.11 ms，因此最终安装只保留 Linux 端提速和坐标修正。4.78 ms 是候选版本的测量值。

最后的坐标修正改为一次量化，并限制最右、最下坐标，避免舍入落到屏外。对 3,409 个横轴值和 2,017 个纵轴值逐一检查后，相对理想映射的单轴最大数值误差分别为 0.044 和 0.028 个逻辑点。2,340 个整数轴目标均可往返还原。上述误差描述数字映射精度，不能当作手指落点的实测物理偏差。没有添加移动平滑，以免引入额外等待。

安装优化版后最初观察到的 36 次手指按下都有相应的离开，无悬停或重复路径。旧版持续回放到 15 分钟检查点时为 1,905 对按下和抬起。此为中途检查结果。最终版另完成 60 秒本地回放和 15 秒跨机回放。

详见 [延迟统计](Evidence/timing.json)、[100 次坐标与延迟样本](Evidence/grid.csv) 和 [坐标全范围检查](Evidence/accuracy.json)。

## 为什么最小化只要点一次

[Apple 的触屏 MacBook Pro 指南](https://support.apple.com/en-hk/guide/macbook-pro-proled-xdr/apd7ae4404d0/2026/mac/27) 描述了先轻点放大窗口三个按钮、再选操作的行为。该说明针对 PROLED XDR 触控显示屏。在这台 27.0 的虚拟扩展屏上，系统可能直接执行最小化。

[Vibepollo 的 27.2.1 测试](https://github.com/benjweaver/Vibepollo/blob/macos/docs/macos_touch.md) 也记录了触摸被正确识别而窗口按钮未放大。[Apollo 的测试报告](https://github.com/ClassicOldSong/Apollo/pull/1624) 在 27.3 测试版中观察到了放大效果。没有证据表明升级必然解决这台机器上的差异。触摸桥不改写窗口按钮或模拟第二次点击。

## 工作原理与边界

1. Linux 按设备名、I²C 总线、厂商与产品编号和直接触摸属性寻找 ELAN 面板，打开只读输入设备后降到桌面用户。程序按 `SYN_REPORT` 收集各手指的状态。
2. Mac 通过既有的严格主机密钥校验 SSH 配置走 Thunderbolt `bridge0`，用标准输入传递采集程序。没有给 Linux 安装开机服务，没有开放监听端口。
3. Mac 用 [IOUSBHostControllerInterface](https://developer.apple.com/documentation/iousbhost/iousbhostcontrollerinterface) 在用户空间实现一个独立的 USB 控制器，只提供一个触摸屏。系统枚举设备时，程序将 XPS 显示器 UUID 写入自己创建的 HID 设备。开始接收触摸前，控制程序还会核对 WindowServer 的设备编号和显示器 UUID。
4. 该屏幕为 2880 × 1800，逻辑尺寸 1440 × 900。在本机 27.0 实测中，未校正的触摸会放大两倍，因此只对匹配的 2× 虚拟屏做坐标修正。显示器编号可能随每次连接改变，程序会重新获取。
5. 被动监测中，两台屏幕的 `touchCapabilities` 都可能变成 1。这个标志不足以证明输入送到了哪台屏，程序会查验具体的设备关联记录。

Mac 原本已关闭 SIP，测得的表现只适用于这组系统与硬件。程序未改动 SIP、AMFI、功能开关和启动参数。启用 SIP 时的表现及其他版本、缩放和应用组合尚待验证。

## 可选集成的安装与恢复

仅在已有配套 `ms` 和 `display-control` 时使用。请先完成前面的构建、独立配置和测试。安装器会核对启动脚本版本和所有者，并保留备份。若检查失败，继续使用独立模式。安装位置为 `~/Library/Application Support/MacExtendedDisplay/XPSTouch`，原启动器备份与该目录同级。运行状态和最近一次诊断保存在 `run/`，日常会话不记录触摸坐标。

```sh
/usr/bin/python3 -IB Integration/install.py check
ms touch off
/usr/bin/python3 -IB Integration/install.py install
```

旧版启动器如果尚无 `touch` 子命令，首次安装可跳过中间一行。升级前必须先停止已有触摸会话。

只想停用触摸可用 `ms touch off`。完全恢复原版 `ms` 时，在同一目录执行下列命令。

```sh
/usr/bin/python3 -IB Integration/install.py restore
```

恢复工具会停止触摸，核对备份并还原原版命令，保留触摸组件以便排查。它不会关闭视频串流。

## 复测

- `XPS_TEST_VIEW=1 python3 -B Tests/test_sdk.py` 在已连接的 XPS 上使用隐藏窗口检查坐标。它不会抢焦点、接管触摸或发出按键。

- `python3 -B bridge.py probe` 只读取设备能力、屏幕和雷电回显。若当前触摸桥正在使用设备，请先结束该次触摸会话。
- `python3 -B bridge.py simulate --seconds 60` 在 XPS 生成模拟帧，在 Mac 内存里打包 HID 报告，不向系统发送触摸。
- `python3 -B Tests/endurance.py --seconds 60` 在本地管道持续回放，不需要 XPS，不创建触摸设备。
- `python3 -B Tests/check_direct.py --cover-xps` 用真实 USB 触摸设备测试一个专用窗口。需要扩展屏已连接，且先执行 `ms touch off`。只在可以暂时停止操作时使用。程序会覆盖 XPS 副屏并取得键盘焦点，向测试区发送固定手势，随后退出。检测到失焦会停止。

- `python3 -B Tests/latency.py` 在全屏串流连接时运行。生成测试数据，测量传输和前台检查耗时，不发送系统触摸。
- `python3 -B Tests/test_calibration.py --metrics` 计算两轴全范围映射误差。
- `python3 -B Tests/grid.py --cover-xps --save grid.json` 需要单独占用副屏和键盘焦点，先关闭实际触摸。使用合成触点检查 25 个网格位置。结束后可用 `ms touch on` 恢复真机触摸。

## 许可与署名

本项目在 `XPS/` 目录和仓库首页中的自有内容采用 [MIT + NO CLAUDE 1.0](../LICENSES/LicenseRef-MITNC-1.0.txt)。第 2 条排除 Anthropic 及条款指定的关联方。独立用户为自身目的选择工具时适用第 2(c) 条。再分发时请保留相应声明和限制。

Draco Glasser 的原始研究继续采用 [MIT 许可证](../LICENSES/MIT.txt)。[此前版本](https://github.com/j297ddr4fv-rgb/macos-touchscreen-bridge/tree/052a7ddb557d397bea5296ccddab500b5de459ad)已授予的 MIT 权利保持有效。各文件的许可范围见[仓库说明](../LICENSE)。

## 参考

- [glasses666/macos27-external-touch](https://github.com/glasses666/macos27-external-touch) 记录了外接触摸屏的显示器绑定问题。原始研究与文档 © 2026 Draco Glasser。本独立仓库延续了[早期 XPS 分支](https://github.com/j297ddr4fv-rgb/macos27-external-touch/tree/304865b104434457f4fe0db8aec20791828801c6)，保留原始提交和[上游说明](../UPSTREAM.md)。
- [karstx/usbip-macos](https://github.com/karstx/usbip-macos) 提供了研究用户态 USB 主控制器的线索。这里用本地固定触摸设备实现，未安装 USB/IP 客户端。
- [CakeAL/touch-mac](https://github.com/CakeAL/touch-mac) 与 [housi-native-touch](https://github.com/chenye168/housi-native-touch) 记录了 USB 设备枚举时的显示属性处理。
- [Apple 的 NSTouch 说明](https://developer.apple.com/documentation/appkit/nstouch/touchtype/direct) 和 [手势识别器说明](https://developer.apple.com/documentation/appkit/nsgesturerecognizer/allowedtouchtypes) 提供了验证直接触摸的依据。

实机启停记录见 [Computer Use 保护验证](Evidence/computer-use.txt)。会话控制器可以自动恢复。独立限时 `live` 试用遇到输入过滤器时结束。底层合成报告测试不具备自动切换功能。
