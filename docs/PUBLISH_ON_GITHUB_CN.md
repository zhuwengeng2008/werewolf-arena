# 把训练场放到自己的 GitHub：操作步骤

**先审核，再公开。** 此目录是公开候选版，不能保证所有第三方代码、权重和赛事派生数据都已取得再分发许可。

1. 先运行 `python -B VERIFY_PUBLIC.py`，成功后查看 `docs/GITHUB_RELEASE_CHECKLIST.md`，决定 README、第三方署名与授权。
2. 若赛事平台没有授权发布派生投票数据，请先移除 `data/latest_anonymized/` 并重新运行哈希清单生成程序；不能直接沿用旧 `PUBLIC_MANIFEST.json`。
3. 在 GitHub 网页创建 **空仓库** `werewolf-arena-lab`（先设为 Private），不勾选自动初始化 README。
4. 在本地解压本目录，用终端执行：

```bash
git init -b main
git add .
git commit -m "Import Arena Lab V3.3 research release candidate"
git remote add origin https://github.com/YOUR_ACCOUNT/werewolf-arena-lab.git
git push -u origin main
```

5. 若许可证审核完成，由项目负责人添加适当的 `LICENSE` 和 `NOTICE`，再次运行静态扫描、依赖检查，并将仓库改为 Public。
6. 真实比赛原始 ZIP、密钥、个人信息、内部链接和未经批准的研究数据**不要**上传；含敏感历史的原始 Git 历史也不要直接推送。

如果网络访问不方便，可以在 GitHub 网页上传解压后的内容；GitHub 不会自动把 ZIP 解压成仓库树。
