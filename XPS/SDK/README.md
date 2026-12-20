# XPSTouch 开发补丁

## 先分清坐标来自哪里

| 输入来源 | 取坐标的方式 |
|---|---|
| AppKit 原生触摸 | 直接用 `touch.location(in: view)`。不要再乘缩放系数。 |
| `IOHIDManager` 读取 XPS Direct Touch 的第 1 号输入报告 | 使用 `XPSTouch.touches(report, in: view)`。它一次性完成报告还原、屏幕原点、Y 轴方向、窗口和视图的转换。 |
| Linux 到 Mac 的 128 字节数据包 | 这是驱动内部数据，尚未做 USB 坐标折半，不能交给这个解码器。 |

直接使用仓库中的 [XPSTouch.swift](XPSTouch.swift)。把该文件加入工程的应用目标，或在此目录执行下列命令。已安装可选启动器时，`ms touch sdk` 也会返回文件路径。

```sh
xcrun swiftc XPSTouch.swift main.swift -o MyTouchApp
```

## 原始 HID 读取方式

把设备筛选设为 `IOHIDManagerSetDeviceMatching(manager, XPSTouch.deviceMatching)`。以下函数在 AppKit 主线程上执行，传入原始报告和接收触摸的视图。

```swift
@MainActor
func handleReport(_ bytes: UnsafeBufferPointer<UInt8>, in view: NSView) {
    guard view.window?.isKeyWindow == true,
          let active = XPSTouch.touches(bytes, in: view) else {
        // 在这里释放先前按下的所有键。
        return
    }
    for finger in active {
        let p = finger.location
        print(finger.id, p.x, p.y)
    }
    // active 是当前仍按下的完整集合。上帧存在、本帧缺失的 ID 需要抬起。
}
```

输入报告缓冲区只在回调执行期间有效。若需要跨线程，先复制数据。应用失去焦点、设备拔出或解码失败时也要释放按键。使用原始报告时，避免对同一触点再处理一次 AppKit 事件。

## 其他语言

从 [mapping.json](mapping.json) 读取设备筛选条件和字段布局。可选启动器提供 `ms touch mapping` 命令。坐标还原要用浮点计算，手指编号、接触面积和原生 AppKit 位置不乘以 2。

- 从每个触点的偏移 2 和 4 读取小端无符号 16 位 X 和 Y。只处理 Tip Switch 为 1 的触点。报告末字节包含这一帧的记录数，其中可能有抬指记录。
- 屏幕左上角为原点时，归一化坐标是 `(2.0 * x / 32767, 2.0 * y / 32767)`。原始读数约 (8192, 8192) 应对应屏幕中心 (720, 450)。
- AppKit 全局点为 `(frame.minX + u * frame.width, frame.maxY - v * frame.height)`。用 XPS 的完整 `frame`，不要用 `visibleFrame`、主屏尺寸或窗口大小替代。
- 最后调用窗口和视图的坐标转换接口。不要手动减标题栏高度。窗口移动、嵌套视图和翻转视图都要重新换算。

这里的 2 是当前 XPS 桥为 1440 × 900 @2× 做的逆变换。换屏、变更显示配置或改 HID 报告格式时需重新验证。旧程序若已自行乘以 2，迁移时应移除原先的换算。
