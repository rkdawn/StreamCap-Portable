"""Package full and noFF portable ZIPs in the upstream Windows delivery format."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def instructions(noff):
    variant = "noFF 精简绿色版" if noff else "完整绿色版（推荐）"
    ffmpeg = "不含 FFmpeg。首次使用前请自行安装 FFmpeg 并加入 PATH，或将 ffmpeg.exe 放入 data/ffmpeg/。" if noff else "已包含 FFmpeg，无需另外安装。"
    return f"""StreamCap 1.01 Windows x64 {variant}

使用方式
1. 将整个 ZIP 解压到可写目录，例如 D:\\Apps\\StreamCap。
2. 双击 StreamCap.exe。不要直接在压缩包内运行，不要单独移动 EXE。
3. 首次启动可能稍慢，请等待首页出现。

{ffmpeg}
两种版本均包含 Python、Flet 和 Node，不要求另装开发环境。

文件与数据
- StreamCap.exe：直接启动。
- _internal/：程序及依赖，必须保留。
- portable.flag：绿色模式标记，必须保留。
- data/config/：设置、录制列表、账号与 Cookie（运行后生成）。
- data/logs/：运行日志；data/tmp/：临时文件。
- downloads/：默认录制目录；手动选择的外部录制目录不随文件夹迁移。

迁移和更新
先退出程序，再整体移动文件夹，配置会随 data/ 保留。
更新请解压到新目录，再复制旧版的 data/；不要用空 data/ 覆盖旧数据。
若配置中设置过录制绝对路径，迁移后请在设置中核对保存目录。
本版不自动读取或迁移安装版及原版 AppData 中的数据，也不自动添加快捷方式或安装注册项。
请不要放在 Program Files 等不可写目录；启动时若提示无写入权限，移到可写目录再运行。

data/ 可能包含账号和 Cookie，分享程序前不要把自己的 data/ 一起打包。

修复与验证范围
包含已有录制、监控、路径、设置、转码及窗口尺寸记忆修复。
本版为个人 1.01 修复测试版，并非上游官方发布。
真实直播平台长时间录制、断流重连等仍需使用验收。
程序未做 Authenticode 代码签名；遇到 Windows 提示时请先核对来源和 SHA-256。

交付形式参照上游：Windows ZIP，解压后运行 StreamCap.exe。
上游项目：https://github.com/ihmily/StreamCap
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=ROOT / "dist/windows-portable-1.01/StreamCap")
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    assert (bundle / "StreamCap.exe").is_file()
    assert (bundle / "portable.flag").is_file()
    assert not (bundle / "data").exists(), "Refusing to package used runtime data"
    assert not (bundle / "downloads").exists(), "Refusing to package recordings"
    files = sorted(p for p in bundle.rglob("*") if p.is_file())
    assert not any(p.name.lower().startswith("unins") for p in files)
    outputs = ROOT / "outputs"
    outputs.mkdir(exist_ok=True)
    manifests = []
    for noff in (False, True):
        name = "StreamCap_1.01_Win_x64_noFF_Portable.zip" if noff else "StreamCap_1.01_Win_x64_Portable.zip"
        target = outputs / name
        if target.exists():
            raise FileExistsError(f"Preserve existing release before rebuilding: {target}")
        selected = [p for p in files if not (noff and p.relative_to(bundle).as_posix().startswith("_internal/ffmpeg/"))]
        file_hashes = {}
        with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED, compresslevel=7) as archive:
            for p in selected:
                relative = p.relative_to(bundle).as_posix()
                archive.write(p, "StreamCap/" + relative)
                file_hashes[relative] = hashlib.sha256(p.read_bytes()).hexdigest()
            archive.writestr("StreamCap/使用说明.txt", instructions(noff).encode("utf-8-sig"))
        with zipfile.ZipFile(target) as archive:
            assert archive.testzip() is None
            names = archive.namelist()
            assert "StreamCap/StreamCap.exe" in names
            assert "StreamCap/portable.flag" in names
            assert ("StreamCap/_internal/ffmpeg/ffmpeg.exe" in names) != noff
            assert "StreamCap/_internal/node/node.exe" in names
        sha256 = hashlib.sha256(target.read_bytes()).hexdigest()
        (outputs / (name + ".sha256")).write_text(sha256 + "  " + name + "\n", encoding="ascii")
        manifest = {"file": name, "version": "1.01", "portable": True, "bundled_ffmpeg": not noff,
                    "bundled_node": True, "size_bytes": target.stat().st_size, "sha256": sha256,
                    "file_sha256": file_hashes}
        (outputs / (name + ".manifest.json")).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        manifests.append({k: v for k, v in manifest.items() if k != "file_sha256"})
        print(json.dumps(manifests[-1]), flush=True)


if __name__ == "__main__":
    main()
