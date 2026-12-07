# TWRP 适配工作区（NZONE S7 Pro / SP200-M / COCO-AN00）

这里的文件是「把 TWRP 移植到本机」的离线脚手架，配套分析见
[TWRP适配分析.md](TWRP适配分析.md)。

## 结论摘要

- 本机只能做 **ramdisk-only**：`recovery_ramdisk` 32MB，内核在 `recovery` 分区。
- 内核 **不能 permissive**（`CONFIG_SECURITY_SELINUX_DEVELOP` 未开），必须用原厂 recovery sepolicy。
- LK 会把 `recovery_vendor` 的 cpio **merge** 进 initramfs，所以不要 mount recovery_vendor；直接起 `/vendor/bin/aptouch_daemon`。
- super 偏移与文章一致；但 `losetup -o` 被原厂 loop xperm 挡住，主方案走 **原生 liblp/dm**。

## 目录

| 路径 | 用途 |
|---|---|
| `device/huawei/huawei_mt6853/` | 修正版设备树，可直接放进 TWRP 11 源码 |
| `assets/stock/` | 原厂 sepolicy/contexts、静态 f2fs 工具、prop 参考 |
| `tools/repack_twrp.py` | TWRP recovery.img → 32MB ramdisk-only |
| `tools/prepare_assets.py` | 从 `work/` 的 stock dump 重建 `assets/stock` |
| `tools/inspect_image.py` | 查看 header/ramdisk 内容 |
| `tools/make_selftest.py` | 无需真 TWRP 构建的离线自测 |
| `BUILD.md` | 本地 WSL 构建 + GitHub Actions 线上构建、重打包、刷入、失败分支 |
| `.github/workflows/build-twrp.yml` | GitHub Actions 一键构建 workflow |

## 云端编译（用户指定：Action-TWRP-Builder）

- 扁平设备树仓库：`https://github.com/litangking114/nzone-sp200-twrp-device`
- Fork：`https://github.com/litangking114/Action-TWRP-Builder`
- 参数和步骤见 `BUILD.md` §4.6；产物 `recovery.img` 下载后还要用
  `tools/repack_twrp.py` 转成 32MB 镜像。
- 本仓库的 `.github/workflows/build-twrp.yml` 是另一种“云端直接 repack”方案，
  按教程路线时**不使用**它。

## 快速自测

```bash
cd TWRP
python tools/make_selftest.py
python tools/repack_twrp.py --twrp-image out/selftest_twrp.img --out out/selftest_repacked.img
python tools/inspect_image.py out/selftest_repacked.img --grep init.recovery
```

## 当前状态

- [x] 设备树、fstab、init rc、dmnodes/loophack
- [x] stock policy/contexts/f2fs 工具资产
- [x] bootimg/cpio 解析与 repack 脚本
- [x] 合成镜像自测通过
- [ ] TWRP 11 源码构建（本地 WSL 或 GitHub Actions，见 BUILD.md §4 / §4.5）
- [ ] 真机试刷与首轮日志
