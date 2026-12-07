# GitHub Pages 部署

当前版本包含 8 类产品、167 份 FITS、1,186 条正式 result，按 15 个独立图层显示。GLOSTAR 的 3 份产品及 LMC 的 6 份产品分别可选；CGPS、G_Mosaic、MOS 各自使用同批次相邻天区拼接。

这是静态网站，无需在服务器安装 Python。仓库根目录保留 `index.html`、`atlas.css`、`.nojekyll` 与 `data/v6/`。原始 FITS、运行临时文件和虚拟环境不上传。

当前使用原仓库的 main 分支及根目录发布。提交并推送后，等待 `pages build and deployment` 工作流成功。

本地预览请在仓库目录运行 `python -m http.server 8765`，再访问 `http://localhost:8765`。压缩二进制瓦片通过 HTTP 加载，不支持双击 HTML 的 file:// 方式。

网页使用相对资源路径，支持仓库子路径部署。低倍加载概览，放大后按需加载更精细背景，目标切片和结果图也按需加载；公开网站不依赖本机 F:、G:、E: 盘。

重建与数据校验步骤参见 README.md 和 tools/。数据核验.json、WCS位置核验.json 记录本次发布的核验结果。
