# 凯哥报销小工具

Windows 桌面小工具：把一堆报销图片 / 发票 PDF 一次扫描出来，按你要的版式排好，直接打印或导出 PDF。

- 单文件 exe，无控制台窗口，双击即用
- 图片排版：每行 1–8 张任意设置，A4 / A3 / A5 / B5 / Letter / 自定义纸张，拖拽调整顺序
- PDF 打印：文件夹里所有 PDF 逐页渲染成缩略图，可预览后再打印
- 发票模式：纸张固定 240×140mm，一页一张，不裁切
- 适配比例：整页（不裁切）/ 1:1 / 4:3 / 3:4 / 3:2 / 2:3 / 16:9 / 9:16
- 在线升级：检查更新 → 下载新版本 → 校验 SHA256 → 自动替换并重启

## 下载

到 [Releases](https://github.com/kaige2019/kaige-baoxiao-tool/releases/latest) 下载最新的 `凯哥报销小工具.exe`。

## 使用

1. 双击 `凯哥报销小工具.exe`
2. 左上「图片排版 / PDF 打印」切换模式，点「选择文件夹」
3. 左侧调纸张、每行张数、比例、间距；右侧拖拽调整顺序
4. 点「打印」，在系统打印窗口里选打印机；或选「Microsoft Print to PDF」存成 PDF

## 自建升级

1. 改 `app.py` 里的 `VERSION`
2. 运行 `pwsh -File .\build.ps1`（自动打包、生成 `version.json`）
3. 把 `release\凯哥报销小工具_v<版本>.exe` 上传到 GitHub Release，标签 `v<版本>`
4. 提交更新后的 `version.json`

客户端「检查更新」会读 `main/version.json`，比对版本号后下载替换。

## 开发

```
python app.py                 # 直接跑界面
python app.py --selftest      # 启动后自检，结果写 %TEMP%\KaigeBaoxiao\selftest.json
pwsh -File .\build.ps1        # 打包 exe
```

依赖：`pywebview`、`pythonnet`、`pypdfium2`、`pillow`、`pyinstaller`

## 运行日志

`%TEMP%\KaigeBaoxiao\error.log`
