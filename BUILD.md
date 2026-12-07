# NZONE S7 Pro TWRP 构建 / 重打包说明

> 目标：构建 TWRP 11 的 `recovery.img`，再用脚本剥掉内核、换成原厂 `recovery_ramdisk` 的 v0 header，
> 得到可直接刷进 32MB `recovery_ramdisk` 分区的镜像。
>
> 手机不在手边也能完成第 1–4 步；第 5 步以后需要真机。

---

## 0. 目录说明

```
TWRP/
  device/huawei/huawei_mt6853/   # 修正版设备树（可直接放进 TWRP 源码）
    BoardConfig.mk
    twrp_huawei_mt6853.mk
    recovery.fstab
    prebuilt/kernel              # 原厂 recovery 内核（20.2MB Image.gz，仅构建用）
    recovery/root/               # 会被打进 ramdisk 的 init/脚本
  assets/stock/                  # 原厂 sepolicy/contexts/静态 f2fs 工具
  tools/
    prepare_assets.py            # 从 TWRP/work 的 stock dump 复制资产
    bootimg_tools.py             # bootimg + cpio 解析/打包
    repack_twrp.py               # 核心：TWRP recovery.img -> 32MB ramdisk-only
    inspect_image.py             # 查看 header / ramdisk 内容
    make_selftest.py             # 合成 TWRP 镜像做离线自测
  work/                          # 之前的解包产物（stock ramdisk/kernel/vendor）
  out/                           # 输出
```

---

## 1. 构建环境（WSL2 Ubuntu 20.04）

TWRP 11 源码约 30–50GB，建议：

`C:\Users\<你>\.wslconfig`：

```ini
[wsl2]
memory=12GB
processors=4
swap=8GB
```

然后 PowerShell：

```powershell
wsl --shutdown
```

WSL 内安装依赖：

```bash
sudo apt update
sudo apt install -y git-core gnupg flex bison build-essential zip curl \
  zlib1g-dev libc6-dev-i386 libncurses5-dev lib32ncurses5-dev \
  x11proto-core-dev libx11-dev lib32z1-dev libgl1-mesa-dev libxml2-utils \
  xsltproc unzip fontconfig python3 python3-pip
```

---

## 2. 同步 TWRP 11 源码

```bash
mkdir -p ~/twrp && cd ~/twrp
repo init --depth=1 -u https://github.com/minimal-manifest-twrp/platform_manifest_twrp_aosp.git -b twrp-11
repo sync -j4 --force-sync --no-clone-bundle --no-tags
```

> 网络受限时给 git 配代理；`repo` 本身也要能访问 GitHub。

---

## 3. 放入设备树

Windows 下设备树在：

```
D:\Desktop\Zheteng\Andorid\Devices\NZONE\TWRP\device\huawei\huawei_mt6853
```

WSL 内：

```bash
mkdir -p ~/twrp/device/huawei
cp -a /mnt/d/Desktop/Zheteng/Andorid/Devices/NZONE/TWRP/device/huawei/huawei_mt6853 \
      ~/twrp/device/huawei/
```

确认 `prebuilt/kernel` 已存在（20,266,069 B，原厂 recovery Image.gz）。

---

## 4. 构建 + 重打包

### 4.1 构建 recovery.img

```bash
cd ~/twrp
source build/envsetup.sh
lunch twrp_huawei_mt6853-eng
mka recoveryimage -j4
```

产物通常在：

```
out/target/product/huawei_mt6853/recovery.img
```

> 这个镜像含 55MB 内核，**不要直接刷**；下一步会剥掉内核。

### 4.2 重打包成 32MB ramdisk-only

在 Windows（Python 3.10+）或 WSL（Python 3.8+）均可：

```bash
cd /mnt/d/Desktop/Zheteng/Andorid/Devices/NZONE/TWRP
python3 tools/repack_twrp.py \
  --twrp-image ~/twrp/out/target/product/huawei_mt6853/recovery.img \
  --out out/twrp_recovery_ramdisk.img
```

脚本会：

- 解出 TWRP ramdisk，patch `sys.usb.configfs 1`；
- 把 `/system/bin/recovery` 移到 `/sbin/recovery` 并 patch `init.recovery.service.rc`（原厂 recovery 域的文件 entrypoint 只认 rootfs）；
- 覆盖原厂 `sepolicy`/contexts；
- 加入 `init.recovery.mt6853.rc`、`init.recovery.qcom.rc`、`dmnodes.sh`、`loophack.sh`；
- 加 `/system/etc/twrp.fstab`；
- 预置 `/linkerconfig/ld.config.txt`；
- 把原厂静态 f2fs 工具放到 `/system/bin/{make_f2fs,fsck.f2fs,resize.f2fs}`；
- 克隆 stock v0 header，pad 到 33,554,432；
- 打印 LK `ramdisk_merge` 的体积估算（TWRP cpio + recovery_vendor cpio）。

### 4.3 检查

```bash
python3 tools/inspect_image.py out/twrp_recovery_ramdisk.img
python3 tools/inspect_image.py out/twrp_recovery_ramdisk.img --grep init.recovery
```

硬性检查：

- header `ANDROID! v0`，`kernel_size=0`，`page_size=2048`；
- 文件大小正好 `33,554,432`；
- `ramdisk_size` 非 0，gzip 能解；
- 输出里有 `init.recovery.mt6853.rc`、`sbin/dmnodes.sh`、`sepolicy`、`vendor_file_contexts`。

离线自测（不需要真 TWRP 构建）：

```bash
python3 tools/make_selftest.py
python3 tools/repack_twrp.py --twrp-image out/selftest_twrp.img --out out/selftest_repacked.img
```

---

## 4.5 GitHub Actions 线上构建（可选，先试这个）

仓库里已经放了 `.github/workflows/build-twrp.yml`，可以直接让 GitHub 的 runner 构建，不需要本地 WSL。

### 4.5.1 建仓库

把本目录（`TWRP/`）作为 Git 仓库根：

```bash
cd /mnt/d/Desktop/Zheteng/Andorid/Devices/NZONE/TWRP
git init
git add .
git commit -m "NZONE SP200 TWRP device tree + CI"
# 在 GitHub 建一个 public repo，然后：
git remote add origin https://github.com/<你>/<repo>.git
git push -u origin main
```

> `device/huawei/huawei_mt6853/prebuilt/kernel` 现在是 **20,266,069 B 的 stock `Image.gz`**（BoardConfig 里 `BOARD_KERNEL_IMAGE_NAME := Image.gz`），低于 GitHub 网页 25MB 单文件上限；整个仓库约 25MB，可以直接网页上传，也可以 `git push`。

### 4.5.2 触发

GitHub 仓库 → **Actions** → **Build TWRP recovery_ramdisk (NZONE SP200)** → **Run workflow**：

- `twrp_branch`: `twrp-11`
- `jobs`: `2`（标准 runner 2 核，别写太大）
- `gzip_level`: `9`

构建完成后在 run 页面的 **Artifacts** 下载：

```
twrp-recovery-ramdisk-<run_number>.zip
  └─ twrp_recovery_ramdisk.img          (33,554,432 B)
  └─ twrp_recovery_ramdisk.img.manifest.txt
```

这个 artifact 已经是 **repack 后的 32MB 镜像**，不是 TWRP 源码构建出的 80MB recovery.img，可直接刷 `recovery_ramdisk`。

### 4.5.3 线上构建的现实限制

- GitHub 标准 runner：**2 核 / 7GB RAM / 约 14GB 可用磁盘**。
  workflow 已做：
  - `jlumbroso/free-disk-space` 清理 Android SDK/dotnet/haskell 等（通常腾 25–35GB）；
  - 8GB swap；
  - `repo sync --depth=1 -c`；
  - `mka -j2`。
- TWRP 11 首次构建通常 **1.5–4 小时**；job 上限 6 小时。
- 如果 OOM：把 swap 加到 12GB，或把 `jobs` 降到 1；如果仍不行，用 **larger runner / 自托管 runner**。
- 如果 `repo sync` 因 `--depth=1` 失败：删掉 workflow 里的 `--depth=1` 再跑（下载量更大，但兼容性更好）。
- 如果构建因 22.04 的 `libncurses5` 缺失失败：workflow 已尝试安装；仍失败时改用 `container: ubuntu:20.04` 的 larger runner，或本地 WSL 20.04。
- 公开仓库 Actions 免费；私有仓库会消耗 minutes。

---

## 4.6 Action-TWRP-Builder 路线（教程同款，推荐）

> **2026-12-07 已成功跑通一次**：Action run `47736925204`（fork 的 Recovery Build）→ Release tag `47736925204` 的 `recovery.img`（37,175,296 B）→ 本地 repack 产出
> `out/twrp_recovery_ramdisk.img`（33,554,432 B，sha256 `f8b581096a7b86f7cdec96179d09e953d3911b5821f7d0145626ab66a2d75869`）。
> 注意 TWRP 11 的 init.rc 实际在 `system/etc/init/hw/init.rc`，repack 脚本已兼容并额外加 `/init.rc` 软链。


如果按 info1.txt 的教程走，不用本仓库的 workflow，而是 fork
`momo54181/Action-TWRP-Builder`，让它去 clone 一个**扁平设备树仓库**：

- 设备树仓库：`https://github.com/litangking114/nzone-sp200-twrp-device`
- Action 仓库：`https://github.com/litangking114/Action-TWRP-Builder`（已 fork）

在 fork 的 **Actions → Recovery Build → Run workflow** 填：

| 输入 | 值 |
|---|---|
| `MANIFEST_URL` | `https://github.com/minimal-manifest-twrp/platform_manifest_twrp_aosp` |
| `MANIFEST_BRANCH` | `twrp-11` |
| `DEVICE_TREE_URL` | `https://github.com/litangking114/nzone-sp200-twrp-device` |
| `DEVICE_TREE_BRANCH` | `main` |
| `DEVICE_PATH` | `device/huawei/huawei_mt6853` |
| `COMMON_TREE_URL` | 留空 |
| `COMMON_PATH` | 留空 |
| `DEVICE_NAME` | `huawei_mt6853` |
| `MAKEFILE_NAME` | `twrp_huawei_mt6853` |
| `BUILD_TARGET` | `recovery` |

构建完成后 Action 会把 `recovery.img` 发到 **Release**。这个文件**不能直接刷**
（含构建内核、不是 stock v0 ramdisk），下载后跑：

```bash
cd /mnt/d/Desktop/Zheteng/Andorid/Devices/NZONE/TWRP
python3 tools/repack_twrp.py --twrp-image /path/to/recovery.img --out out/twrp_recovery_ramdisk.img
```

再按 §5 刷 `recovery_ramdisk`。

> 与本仓库 `.github/workflows/build-twrp.yml` 的区别：Action-TWRP-Builder 只负责
> 编译出 `recovery.img`，repack 在本地做；本仓库 workflow 则在云端直接 repack 成 32MB。
> 教程路线不需要把 `tools/`、`assets/stock/` 放进设备树仓库。

## 5. 刷入 / 回滚（需要真机）

### 5.1 先备份当前 recovery_ramdisk

```bash
adb shell su -c 'dd if=/dev/block/by-name/recovery_ramdisk of=/tmp/rr.img bs=1M'
adb pull /tmp/rr.img
sha256sum rr.img
```

与 `ROM/baseline-2026-09-02/.../SHA256SUMS.txt` 比对；如果设备从未刷过 recovery，应与 baseline 一致。

### 5.2 刷入

```bash
adb reboot bootloader
fastboot flash recovery_ramdisk out/twrp_recovery_ramdisk.img
fastboot reboot
# 回到系统后：
adb reboot recovery
```

也可以从系统里 `su -c 'reboot recovery'`，或写 misc 的 `boot-recovery`（之前已验证有效）。

### 5.3 第一轮只看四件事

```bash
adb devices
adb shell getprop init.svc.twrp_aptouch
adb shell ls -l /vendor/bin/aptouch_daemon /dev/device-mapper /dev/block/dm-*
adb shell 'cat /tmp/dmnodes.log 2>/dev/null; dmesg | grep -iE "avc|thp|dm-|loop" | tail -50'
```

- 屏幕是否亮、是否出 TWRP 界面；
- ADB 是否认；
- touch 是否能点；
- TWRP 的 Mount/Backup 里是否能看到 system/hw_product/cust/odm。

### 5.4 回滚

```bash
fastboot flash recovery_ramdisk <stock_recovery_ramdisk-current.img>
# 若一直自动进 recovery（misc BCB 残留）：
fastboot flash misc ROM/work/misc_zero.bin
```

只刷 `recovery_ramdisk` 不影响系统启动；最坏走 BROM/mtkclient 写回。

---

## 6. 失败分支

### 6.1 黑屏 / 不进 TWRP

- 先确认 LK 是否把镜像当 ramdisk：`fastboot getvar partition-size:recovery_ramdisk` 应为 `0x2000000`。
- 若 LK 验签：用 `ROM/tools/avbtool.py` 生成 `--flags 2` 的 `recovery_vbmeta` 并刷入（大概率不需要，BL 已 orange）。
- 若显示不亮：TWRP 11 minui 会自动读 fb；检查 `ro.minui.pixel_format` 与 dmesg 的 fb 信息。

### 6.2 TWRP 起来了但触摸不动

```bash
adb shell getprop init.svc.twrp_aptouch
adb shell ls -l /dev/thp /dev/input /vendor/firmware/ts
adb shell dmesg | grep -i thp
```

- 若 `twrp_aptouch` 没起来：看 `/tmp/dmnodes.log` 同级；确认 `/vendor/bin/aptouch_daemon` 存在（LK merge 是否生效）。
- 若进程起来但无事件：把 `start twrp_aptouch` 从 `on fs` 提前到 `on init`，或加 `wait /dev/input/eventX`。
- 仍不行：从 stock 拷 `/sbin/hwservicemanager` 到 ramdisk，并在 rc 里 `start hwservicemanager`（原厂 recovery 会启动它）。

### 6.3 ADB 不认

- 本机必须 configfs；确认 `init.rc` 已 patch 成 `sys.usb.configfs 1`，且 `/sys/class/udc` 有控制器。
- 看 `dmesg | grep -i configfs`、`ls /config/usb_gadget/g1`。
- `ro.adb.secure=0` 已写进 `/prop.default`。

### 6.4 dm / 逻辑分区挂载失败

- 看 `/dev/device-mapper` 是否存在；不存在则 `dmnodes.sh` 没跑或 mknod 被拒。
- 看 `dmesg | grep -i "device-mapper\|dm-"`。
- 如果 TWRP 在 `CreateLogicalPartitions()` 崩：退回 loop 方案，但**必须先补 sepolicy xperm**（原厂缺 `LOOP_SET_STATUS64`）。用 `magiskpolicy` / `sepolicy-inject` / `checkpolicy` 给原厂 sepolicy 补：

```
allowxperm init loop_device:blk_file ioctl { 0x4c02 0x4c04 0x4c05 0x4c0a }
```

> 不同版本的工具对 `allowxperm` 语法支持不一样；若 `magiskpolicy` 不支持，改用 `sepolicy-inject` 或离线重新编译 policy。

然后把 fstab 换成 loop 条目，并在 `init.recovery.mt6853.rc` 的 `on fs` 中启用 `/sbin/loophack.sh`。

### 6.5 SELinux denial

- `adb shell dmesg | grep avc` 或 `adb shell cat /sys/fs/pstore/console-ramoops*`（如果 pstore 可读）。
- 原厂策略是 enforcing 且不能 `setenforce 0`；只能补 allow 规则（`magiskpolicy`/`sepolicy-inject`）或调整 TWRP 行为。
- 不要用 TWRP 自带 sepolicy（没有 `aptouch_daemon` 域）。

---

## 7. 需要用户提供的原镜像

目前离线资产已足够搭好设备树和脚本。真机回来后需要：

1. **当前 `recovery_ramdisk` 的 fresh dump**（确认仍是原厂、header/大小没变）：
   ```bash
   adb shell su -c 'dd if=/dev/block/by-name/recovery_ramdisk of=/tmp/rr_now.img bs=1M'
   adb pull /tmp/rr_now.img
   ```
2. 当前 super 的 `lpdump`（确认 LOS flash 后 system resize、其余起始扇区未动）。
3. `/sys/class/udc`、`/sys/class/graphics/fb0`、`/sys/class/leds` 的现场值。
4. 如果你打算走“文章预编译 TWRP 提取 ramdisk”的备选路线，需要文章蓝奏云那个 TWRP 镜像（提取码 3qox / 476j）。

第 1 项如果 sha 与 baseline 不一致，请把新 dump 发我，我按新 header 重新生成模板。
