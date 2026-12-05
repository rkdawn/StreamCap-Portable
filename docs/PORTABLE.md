# Windows 绿色版

本仓库基于 [ihmily/StreamCap](https://github.com/ihmily/StreamCap)，单独维护 Windows x64 绿色包及已有修复。1.01 是个人修复测试版，不是上游官方版本。

## 下载与启动

从本仓库 [v1.01 Release](https://github.com/rkdawn/StreamCap-Portable/releases/tag/v1.01) 下载：

| 文件 | 大小 | FFmpeg |
| --- | ---: | --- |
| `StreamCap_1.01_Win_x64_Portable.zip` | 247.80 MiB | 内置，推荐 |
| `StreamCap_1.01_Win_x64_noFF_Portable.zip` | 169.68 MiB | 需自行提供 |

1. 将整个压缩包解压到可写目录。
2. 打开 `StreamCap` 文件夹，双击 `StreamCap.exe`。
3. 保留 `_internal` 和 `portable.flag`，不要只复制 EXE，也不要直接从压缩包中运行。
4. noFF 版需要将 FFmpeg 加入 PATH，或将 `ffmpeg.exe` 放入程序目录下的 `data/ffmpeg/`。

两种版本均包含 Python、Flet 和 Node，无需另外安装开发环境。分发包没有 Authenticode 代码签名；运行前请核对来源与 SHA-256。

## 数据、迁移与更新

- `data/config/`：设置、录制列表、账号与 Cookie，首次运行后生成。
- `data/logs/`：运行日志；`data/tmp/`：临时文件。
- `downloads/`：默认录制目录，位于 EXE 同级。
- 移动前先退出程序，再整体移动文件夹；中文和含空格路径已测试。
- 更新时解压到新目录，再复制旧 `data`，按需迁移录制文件。不要用空目录覆盖旧数据。
- 自定义的外部录制绝对路径不会随目录移动，需要重新核对。
- 不自动迁移原版或安装版的 AppData 数据，不自动创建安装项或快捷方式。
- 不要放入不可写目录。`data` 可能含登录信息，分享软件时不要把自己的数据一起打包。

## 校验

Release 同时提供每个 ZIP 的 `.sha256` 与 `.manifest.json`。前者记录压缩包 SHA-256，后者记录分发文件清单。

PowerShell 校验示例：

```powershell
Get-FileHash -Algorithm SHA256 .\StreamCap_1.01_Win_x64_Portable.zip
```

1.01 的 SHA-256：

```text
7841824b18250183cf7af367043dd6caae4d01fe0f65c58a9caadce46aa021aa  StreamCap_1.01_Win_x64_Portable.zip
88895b4dcb392386bab1661edab0e8a6be27c2d64ea22b96ab9c09d90e019ab8  StreamCap_1.01_Win_x64_noFF_Portable.zip
```

## 源码与验证范围

- 基于上游提交 `e1e8dbf1657df58f363e6de7a9ce739c340dba55`，保留上游历史和 Apache-2.0 许可证；修改摘要见 [1.01 变更](./releases/v1.01.md)。
- 绿色模式通过 `tools/windows_test_runtime.py` 在应用导入前启用；`portable.flag` 只对打包程序生效，直接运行源码仍沿用源码运行的数据路径。
- `tools/build_windows_test.py --portable` 负责构建暂存、测试版本信息及数据路径隔离，`tools/package_windows_portable.py` 生成两种 ZIP。上游元数据版本不代表个人包版本；1.01 信息由专用构建流程加入。
- 发布前回归测试发现 66 项：65 项通过，1 项 POSIX 专项在 Windows 跳过。
- 已验证全新解压启动、程序目录内保存数据、窗口尺寸恢复、最大化退出后恢复，以及中文和空格路径迁移。
- 以上不代表所有平台登录、长时间直播录制、断流重连、外部通知或 Linux/macOS 兼容性均已实测。
- 本机备份、回退快照、测试运行数据与交接记录不属于公开分发内容。
