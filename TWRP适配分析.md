# NZONE S7 Pro（SP200 / COCO-AN00）TWRP 适配分析

> 依据：酷安文章《Hi nova9z / 雷鸟FF1 TWRP 移植记录》+ 本机已有 dump/镜像离线分析。
> 日期：2026-12-04。**手机不在手边，本文全部结论来自离线取证；标注 [待上机] 的条目需要回机后验证。**
>
> 设备树与重打包脚本已经落地：[README.md](README.md) / [BUILD.md](BUILD.md) / `device/huawei/huawei_mt6853/` / `tools/`。

---

## 0. 结论先行

**可行，但不能照抄文章。** 文章的 8 项修复里，约 60–70% 的思路可复用；本机有 3 个硬差异会让“原样照做”直接失败：

| # | 文章做法 | 本机实际 | 必须改成 |
|---|---|---|---|
| 1 | 把含 54MB 内核的 TWRP 镜像刷进 `recovery_ramdisk`（其分区 88MB） | `recovery_ramdisk` 只有 **32MB**；内核在独立的 `recovery` 分区（20.2MB gz / 55.7MB raw），`recovery_ramdisk` 里的镜像是 **kernel_size=0 的 v0 纯 ramdisk** | **只做 ramdisk 镜像**，复用原厂 recovery 内核；克隆 stock header，payload 换成 TWRP ramdisk，pad 到 33,554,432 |
| 2 | 内核 cmdline 带 `androidboot.selinux=permissive`，TWRP 在 permissive 下跑 | 本机内核 `CONFIG_SECURITY_SELINUX_DEVELOP` **未开**，`sel_write_enforce` 被编译成 NULL ⇒ **运行时无法 setenforce 0 / permissive**；策略里也没有任何 permissive 域 | **换用原厂 recovery sepolicy**。已用 setools 验证：原厂 `recovery` 域权限足够跑 TWRP（blk_file rw、graphics/input、mount、capability 全给），且定义了 `aptouch_daemon` 域和 `init → aptouch_daemon` 自动迁移 |
| 3 | `mount ext4 recovery_vendor /vendor` 后再启动 aptouch | 本机 LK 内置 `lib/ramdisk_merge`（字符串 `recovery_ramdisk_merge`、`rd_vendor`、`process_ramdisk_pre_merge vendor`），启动 recovery 时把 `recovery_vendor` 的 cpio **合并进 initramfs** ⇒ `/vendor/...` 在 init 起来前已经存在 | **不要 mount recovery_vendor**（会遮盖或失败）；只加 `service twrp_aptouch /vendor/bin/aptouch_daemon` + `start twrp_aptouch` |

另外两个“好消息”：

- **super 布局与文章逐字节相同**。文章 loophack 的 4 个偏移在本机全部对得上；只差补一个 vendor（见 §2.2）。但本机策略不允许 `losetup -o` 需要的 `LOOP_SET_STATUS64`，所以偏移只作备选，主方案改用原生 liblp/dm。
- 本机 fastbootd 由 LK 自身实现（`is-userspace: yes`），**不需要** TWRP 再带 fastbootd；文章第 8 项“fastbootd 无法写分区”对本机基本无关。

**预期成功率（两三轮调试内）**：

| 能力 | 概率 | 备注 |
|---|---|---|
| TWRP 启动 + 显示 | 80% | 4.14 内核有 fbdev；TWRP 11 的 minui 会按 `fb0` 的 `red.offset` 自动识别像素格式 |
| 触摸 | 60–70% | 依赖 LK 合并出的 `/vendor` + aptouch 域；时序是主要风险 |
| ADB | 70% | 必须走 configfs（MTU3，无 legacy android_usb）；TWRP init 已带 configfs 分支，只需把 `sys.usb.configfs` 从 0 改成 1 |
| 原生 liblp/dm 挂载逻辑分区 | 60–70% | 内核 dm-linear 内置；原厂策略允许 `dm_device:chr_file ioctl`（无 xperm 限制）；需 `/dev/device-mapper` 节点 |
| loop 挂载（文章的 loophack） | 25–35% | **原厂策略的 `allowxperm init loop_device` 没有 `LOOP_SET_STATUS64(0x4C04)`**，`losetup -o` 会被 EPERM；要先改策略 |
| 解密 /data | 0–5% | recovery_vendor 里没有 keymaster@3.0 service，LOS 是 FBE；不承诺 |
| MTP | 20% | 文章也报 MTP 不可用；建议先禁用 |
| TWRP 自带 fastbootd | 40% | 可选；本机 LK 已有 fastbootd |

**推荐路线**：TWRP 11 源码 + 修正版 SP200 设备树 → 构建出 recovery.img → 提取 ramdisk → 换原厂 sepolicy/contexts → 注入 init 脚本（原生 liblp/dm 为主，loop 为备选）→ 重打包成 stock v0 header → 刷 `recovery_ramdisk`。
**备选路线**：下载文章作者的 TWRP，提取 ramdisk，换掉 QCOM USB/挂载脚本和 sepolicy 后重打包（能省构建，但二进制行为不可控）。

---

## 1. 文章 8 项修复逐条对照

| 文章修复 | 原理 | 本机是否适用 | 本机做法 |
|---|---|---|---|
| ① `libadbd_auth.so` P1/P2 两处跳转补丁 | 跳过华为魔改库里的 adb 握手失败分支 | **不直接适用**：本机 stock recovery ramdisk 里没有 `libadbd_auth.so`（只有 `libadbd.so` / `libadbd_services.so`）；TWRP 自带的 AOSP adbd 用自己的库 | 先不补。`/system/bin/adbd` 在原厂 `plat_file_contexts` 里已被标成 `adbd_exec`，`adbd` 域 entrypoint 也允许 `adbd_exec`，理论上可直接握手。若失败：先加 `ro.adb.secure=0`；仍失败再按本机实际库反汇编找偏移（文章偏移不可平移） |
| ② `TARGET_RECOVERY_PIXEL_FORMAT := BGRA_8888` | 编译期强制 BGRA，避免显示初始化崩溃 | **不适用**：本机 stock prop 是 `ro.minui.pixel_format=RGBX_8888`（`recovery_vendor/default.prop`）；TWRP 11 的 `graphics_fbdev.cpp` 会读 `fb0` 的 `vi.red.offset` 自动选格式（0→RGBA，24→RGBX，8/16→BGRA） | BoardConfig 写 `RGBX_8888`；真正决定显示的是内核 fb 的 var info，不靠这个宏 |
| ③ 改 `init.recovery.usb.rc`：mount recovery_vendor + 启动 aptouch | recovery_vendor 在文章机上是可挂载的 ext4；TWRP 不会自己挂 | **一半适用**：aptouch 服务要加；**mount 不要**（本机 LK 已合并 vendor cpio） | 新建 `init.recovery.mt6853.rc`：`service twrp_aptouch /vendor/bin/aptouch_daemon` + `start twrp_aptouch`（用文章同款 `twrp_aptouch` 名字，避免和 vendor rc 里的 `aptouch` 重名）；firmware 已在 `/vendor/firmware/ts/`，库在 `/vendor/lib64` |
| ④ `sbin/capture_logs.sh` 的 `do_loops()` + `recovery.fstab` 改为 `/dev/block/loopN` | 用 losetup 按 super 内偏移映射逻辑分区，绕开 TWRP 的 liblp/dm 崩溃 | **偏移适用，但方法被策略挡住**：本机原厂策略 `allowxperm init loop_device:blk_file ioctl { 0x4c00-0x4c01 0x4c03 0x4c08-0x4c09 0x4c82 }` **没有 `LOOP_SET_STATUS64(0x4C04)`** ⇒ `losetup -o` 在 init 域会 EPERM（recovery 域更只有 `dev_type` 通用 xperm，也不行） | **第一版走原生 liblp/dm**（dm 的 chr_file ioctl 没有 xperm 限制）；loop 只作备选，且必须先用 `magiskpolicy`/`sepolicy-inject` 给 init 补 `0x4c02/0x4c04/0x4c05/0x4c0a` 的 allowxperm |
| ⑤ 注释掉 `system/etc/recovery.fstab` 里 super 及 system/vendor/odm 动态分区行 | 避免 TWRP 扫到 `logical` 行时 liblp 崩溃 | **有条件适用**：本机内核 dm-linear 内置、策略允许 dm chr_file ioctl；只有缺 `/dev/device-mapper` 节点时才可能崩 | 第一版保留 `system/hw_product/cust/odm` 的 `logical` 行，**不写 vendor**（`/vendor` 要留给 LK merge 的 recovery_vendor）；init 里提前 mknod `/dev/device-mapper`；若仍崩，再退回 loop + 补策略 |
| ⑥ “镜像头部跟常规安卓不一样，换个头” | 文章机型 recovery 镜像头是华为定制 | **不适用**：本机 `recovery_ramdisk` 是标准 `ANDROID!` **v0**，`kernel_size=0`，page 2048，cmdline 是 QCOM 模板串 | 克隆 stock header 的 2048 字节，只改 `ramdisk_size`；末尾 pad 0 到 33,554,432。不要重新生成 header |
| ⑦ fastbootd 无法写分区：mknod `/dev/device-mapper`、`/dev/mapper/control` | 让 fastbootd 的 libdm 能建 dm-linear | **本机不需要**：LK 自带 fastbootd，PC 侧 `fastboot flash system` 已实测可用 | 不把 fastbootd 放进 TWRP。若以后要：`/system/bin/fastbootd` 需额外标成 `rootfs`（原厂 `fastbootd` 域只认 rootfs entrypoint），并在 init 里 mknod dm 节点 |
| ⑧ “mpt 不可用，无法解密 data” | 缺 keymaster/teecd/vold 链 | **同样无解，而且更彻底** | 不承诺 /data；MTP 先 `TW_EXCLUDE_MTP := true`；备份只做 boot/recovery/super/metadata 等 |

---

## 2. 本机关键事实（全部离线取证）

### 2.1 引导链 / 关键分区

| 分区 | 大小 | 实际内容 |
|---|---:|---|
| `boot` | 27,262,976 | v2，kernel 20,266,069 B（gz）+ ramdisk 283,425 B |
| `ramdisk` | 2,097,152 | 独立 ramdisk |
| `recovery` | 47,185,920 | v2，kernel 20,266,069 B（gz）+ **1051 B 空 ramdisk** |
| `recovery_ramdisk` | **33,554,432** | **v0，kernel_size=0**，ramdisk 29,735,418 B（gz）→ 63,378,176 B cpio |
| `recovery_vendor` | 16,777,216 | v2，kernel_size=0，ramdisk 12,386,099 B（gz）→ 33,368,064 B cpio（`vendor/...`） |
| `recovery_vbmeta` | 1,048,576 | AVB |
| `super` | 7,314,866,176 | 动态分区容器 |

结论：本机的 recovery 是 **kernel 与 ramdisk 分离** 的华为布局。TWRP 只需替换 `recovery_ramdisk`；`recovery` 内核保持原厂即可。

### 2.2 super 布局（`lpdump` 实测）

| 逻辑分区 | super 内起始扇区 | 字节偏移 | 大小（stock） | 当前 LOS 文件系统 |
|---|---:|---:|---:|---|
| system | 4096 | **2,097,152** | 3,581,935,616 | **ext4，已 resize 到 1,884,483,584** |
| hw_product | 7,000,064 | **3,584,032,768** | 2,030,043,136 | erofs |
| cust | 10,964,992 | **5,614,075,904** | 92,274,688 | erofs |
| vendor | 11,145,216 | **5,706,350,592** | 962,592,768 | erofs |
| odm | 13,025,280 | **6,668,943,360** | 645,922,816 | erofs |

文章 `do_loops()` 里的 4 个偏移（system / hw_product / cust / odm）与本机**完全一致**；只少 vendor 一项。当前 LOS 只缩小了 system，后续分区起始扇区未动 ⇒ 偏移本身仍可用；但**本机原厂策略不允许 `LOSETUP -o` 所需的 `LOOP_SET_STATUS64`**，所以这些偏移更适合作为“原生 liblp 失败后的备选”，且需先补策略（见 §2.4）。回机后仍建议用 `lpdump` 复核一次 [待上机]。

### 2.3 LK 会把 recovery_vendor 合并进 initramfs（关键）

`lk.img` 里的字符串：

```
rd_recovery
rd_vendor
target_ramdisk
process_ramdisk_pre_merge ramdisk.
process_ramdisk_pre_merge vendor.
recovery_ramdisk_merge
[RAMDISK_M]decomp_buf / decomp_size / comp_size / real merged size
lib/ramdisk_merge/ramdisk_merge.c
```

含义：recovery 启动时 LK 把 `recovery_ramdisk` 和 `recovery_vendor` 分别解压，合并成一个 initramfs 再交给内核。因此：

- 内核起来时 `/vendor/bin/aptouch_daemon`、`/vendor/lib64/libthp.so`、`/vendor/firmware/ts/*` 已经存在；
- 文章式 `mount ext4 recovery_vendor /vendor` 在本机要么失败（不是 ext4），要么把合并出来的 `/vendor` 盖掉；
- 只需在 init 里 `start twrp_aptouch`；
- TWRP ramdisk 不要自带同名 `/vendor` 文件，避免和 merge 结果冲突。

合并有大小上限（`work_buf_size_mblock ... is not allowed over`）。stock 合并量 = 63.4MB + 33.4MB ≈ **96.8MB**，能过；TWRP ramdisk 估算 45–55MB + 33.4MB ≈ 78–88MB，也在 stock 已证明的范围内。若 TWRP 开了全语言包导致超限，先关 `TW_EXTRA_LANGUAGES`。

### 2.4 SELinux：不能 permissive，但原厂策略够用

- 内核 `CONFIG_SECURITY_SELINUX_DEVELOP` 未设置；Linux 4.14 `selinuxfs.c` 里 `#define sel_write_enforce NULL` ⇒ `/sys/fs/selinux/enforce` 不可写，`enforcing=0` 也不生效。
- 原厂 recovery `sepolicy`（v30）用 setools 检查：`permissives_count = 0`，`recovery`、`aptouch_daemon`、`init` 全是 enforcing。
- 但原厂 `recovery` 域权限很宽：
  - `dev_type:blk_file { append getattr ioctl lock map open read write }`（所有块设备，含 boot/super/misc/loop/dm）
  - `graphics_device:chr_file rw`、`input_device:chr_file r`
  - `fs_type:filesystem mount/remount/unmount`
  - `capability { dac_override dac_read_search sys_admin sys_rawio sys_module ... }`
  - `rootfs:file execute/entrypoint`、`system_file/system_lib_file/vendor_file_type execute/read`
  - `cache_recovery_file`、`recovery_data_file` 等读写
- `adbd` 域 entrypoint 允许 `adbd_exec` 和 `rootfs`；原厂 `plat_file_contexts` 已把 `/system/bin/adbd` 标成 `adbd_exec`。
- `aptouch_daemon` 域存在，允许 `thp_device:chr_file rw`、`sysfs_touchscreen` 读写、`vendor_file` 读；`vendor_file_contexts` 把 `/vendor/bin/aptouch_daemon` 标成 `aptouch_daemon_exec`，并有 `type_transition init aptouch_daemon_exec:process aptouch_daemon` ⇒ 从 init 启动会自动进 aptouch 域。
- 缺口只有：
  - `fastbootd` 域 entrypoint 只允许 `rootfs`（`/system/bin/fastbootd` 默认是 `system_file`）⇒ 要用 TWRP fastbootd 必须补 file context。
  - **loop 偏移法被 xperm 卡住**：`init` 对 `loop_control_device` 有 rw（`losetup -f` 可以用），但对 `loop_device:blk_file` 的 allowxperm 只有 `{ 0x4c00-0x4c01 0x4c03 0x4c08-0x4c09 0x4c82 }`，**缺 `LOOP_SET_STATUS64(0x4C04)`** ⇒ `losetup -o` 会被 EPERM；`recovery` 域只有 `domain dev_type` 的通用 xperm（0x5450/0x5451/0x1268/0x1272），同样不行。要用文章 loophack，必须先给 init 补 `allowxperm ... { 0x4c02 0x4c04 0x4c05 0x4c0a }`。
  - `init` 不能写已存在的 rootfs 文件（只能 create 目录项）⇒ TWRP init 的 `copy /system/etc/ld.config.txt /linkerconfig/ld.config.txt` 会失败；**构建时预置 `/linkerconfig/ld.config.txt`** 即可。
  - `/dev/device-mapper`（`dm_device:chr_file`）recovery 有 rw，且**没有 allowxperm 限制** ⇒ 原生 liblp/libdm 可行，dm 相关 ioctl 不会被 xperm 拦。

结论：**不要换 TWRP 自带 sepolicy**；用原厂 `sepolicy` + 原厂 `plat_file_contexts` / `vendor_file_contexts` / `*_property_contexts`，再按需补 1–2 条 file context。

### 2.5 内核能力（从原厂 recovery 内核解出 `IKCFG`）

- Linux 4.14.141，arm64，MT6853。
- `CONFIG_EROFS_FS=y`（含华为扩展）、`CONFIG_HW_F2FS_FS=y`（注意：`CONFIG_F2FS_FS` 反而未开，是华为分支）、`CONFIG_EXT4_FS=y`。
- `CONFIG_BLK_DEV_LOOP=y`，`LOOP_MIN_COUNT=16`；`CONFIG_INPUT_UINPUT=y`。
- `CONFIG_BLK_DEV_DM=y`、`DM_CRYPT/VERITY`；dm-linear 随 BLK_DEV_DM 提供。
- `CONFIG_USB_MTU3_DUAL_ROLE=y`、`CONFIG_USB_CONFIGFS=y`、`CONFIG_USB_F_FS=y`；**没有** `CONFIG_USB_ANDROID` / legacy gadget。
- `CONFIG_FUSE_FS=y`、`CONFIG_ASHMEM=y`、`CONFIG_FB=y`。
- initramfs 解压支持 gzip/bzip2/lzma/xz/lzo/lz4。
- `CONFIG_SECURITY_SELINUX_DEVELOP` 未开（见 §2.4）。

### 2.6 显示与触摸

- 原厂 `recovery_vendor/default.prop`：`ro.minui.pixel_format=RGBX_8888`，`ro.sf.lcd_density=480`。
- `recovery_vendor` 内含：
  - `/vendor/bin/aptouch_daemon`（395,688 B）
  - `/vendor/lib64/libthp.so`（981,880 B）+ `libafehal*.so`（多份算法库）+ `libc_secshared.so`
  - `/vendor/firmware/ts/`：GPIKA6250/6320/6330.img、TSHB9V020.bin、TSHB9W250.img
  - `/vendor/etc/init/aptouch_daemon.rc`（`service aptouch /system/vendor/bin/aptouch_daemon`，`on boot start aptouch`）
- 这些文件在 recovery 启动时由 LK merge 到 `/vendor`，无需挂载。

### 2.7 当前系统状态（LOS 18.1）

- system：ext4，1,884,483,584 B（fastbootd 自动 resize）。
- vendor/odm/cust/hw_product：erofs。
- /data：f2fs + FBE，TWRP 无法解密。
- BL 已解锁，`verifiedbootstate=orange`；fastbootd 可用；`adb reboot recovery` / misc `boot-recovery` 均可进 recovery。
- 原厂 `recovery_ramdisk` 镜像已备份（`ROM/baseline-.../01-boot-chain/recovery_ramdisk-current.img`，sha 可查 `SHA256SUMS.txt`）。

---

## 3. 总体方案

### 3.1 镜像形态

```
[2048B stock v0 header] [gzip cpio ramdisk] [0x00 padding 到 33,554,432]
```

- header 从 `recovery_ramdisk-current.img` 前 2048 字节原样克隆；只改 offset 16 的 `ramdisk_size`。
- 不要 kernel；不要 v2 header；不要 AVB footer（除非上机发现 LK 验签）。
- gzip 压缩（LK merge 走的是 gzip 解压路径，stock 也是 gzip；不要用 xz/lz4 冒险）。
- 镜像文件必须 pad 到 33,554,432（stock dump 就是整分区大小）。

### 3.2 运行环境：TWRP init + 原厂 sepolicy

- 保留 TWRP 自己的 `/init`、`/init.rc`、`/twres`、`/system/lib64`；recovery 二进制由 repack 从 `/system/bin/recovery` 移到 `/sbin/recovery`。
- 用原厂 `sepolicy` + contexts 覆盖 TWRP 的（后处理阶段做）。
- 原厂策略下：
  - `/sbin/recovery` → `rootfs`，`recovery` 域 entrypoint 允许；
  - `/system/bin/adbd` → `adbd_exec`，`adbd` 域 entrypoint 允许；
  - `/system/bin/ueventd` 若是指向 `init` 的 symlink → `init_exec`，`ueventd` 域 entrypoint 允许；
  - `/twres`、`/sbin/*` 在 rootfs，`recovery` 域可读/执行。
- **不要**把 TWRP 的 sepolicy 带进来：它没有 `aptouch_daemon` 域，且本机无法 permissive。
- TWRP 默认把 recovery 二进制装在 `/system/bin/recovery`；原厂 `recovery` 域的文件 entrypoint **只有 rootfs**，`system_file` 会被 setexeccon 拒绝。所以 repack 会把二进制移到 **`/sbin/recovery`（rootfs）**，并把 `init.recovery.service.rc` 的路径改成 `/sbin/recovery`——和原厂 recovery 完全一致。
- 原厂策略只允许 recovery 写 `recovery_prop`（不是 `default_prop`）；repack 会往 `plat_property_contexts` 补 `twrp.` / `ro.twrp.` → `recovery_prop`，否则 TWRP 的 `twrp.crash_counter` 等属性会被拒。

### 3.3 分区：第一版走原生 liblp/dm

- 本机内核 `dm-mod` 内置 `dm-linear.o`（`Makefile` 里 `dm-mod-y += ... dm-linear.o`），不是模块；不需要 insmod。
- 原厂策略对 `dm_device:chr_file` 只给基础 `ioctl`，**没有 allowxperm** ⇒ libdm 的 `DM_DEV_CREATE` / `DM_TABLE_LOAD` / `DM_DEV_SUSPEND` 不会被 xperm 拦。
- 需要 `/dev/device-mapper` 节点；init 里先 mknod（读 `/sys/class/misc/device-mapper/dev`），不要依赖 ueventd。
- fstab 给 `system`、`hw_product`、`cust`、`odm` 加 `logical` 标志；TWRP 的 `Prepare_Super_Volume()` 会用挂载点反推逻辑分区名，因此**挂载点必须与逻辑分区同名**。
- **逻辑 vendor 不要写进 fstab**：要映射它就得挂到 `/vendor`，会盖掉 LK merge 的 recovery_vendor，aptouch 立刻失去库和固件。vendor 的备份改用别的办法（见 §6）。
- 若 TWRP 在 `CreateLogicalPartitions()` 处崩溃，再退回 loop；但 loop 需要先补策略 xperm（见 §2.4）。
- ⚠️ TWRP 的 `Prepare_Super_Volume()` 会把逻辑分区的 `Can_Be_Backed_Up` / `Can_Be_Wiped` **强制设为 false**（`partitionmanager.cpp`）：fstab 里的 `backup=1` 会被覆盖。**不能单独备份 system/vendor/odm**；要么备份 `/super` 原始镜像（7.3GB，需外置存储），要么用 loop 方案（需补策略）。boot/recovery/recovery_ramdisk/dtbo/vbmeta 不受影响，可正常备份。

### 3.4 触摸

- 不 mount、不拷贝；直接用 LK merge 出来的 `/vendor`。
- `init.recovery.mt6853.rc`：

```rc
service twrp_aptouch /vendor/bin/aptouch_daemon
    class main
    user root
    group root

on fs
    start twrp_aptouch
```

> 原厂 rc 写的是 `group root system shell dsm log wakelock`；TWRP 的 `/etc/group` 未必有 `dsm`/`wakelock`，service 会因 setgroups 失败而不启动。先用 `group root`，确认能跑再按需补组。

- `aptouch_daemon` 由 `vendor_file_contexts` 标成 `aptouch_daemon_exec`，init 执行时按 `type_transition` 自动进入 `u:r:aptouch_daemon:s0`。
- 如果 TWRP init 也解析了 `/vendor/etc/init`（取决于 `ro.boot.init_rc` 是否为空），原厂 `aptouch_daemon.rc` 会再定义一个 `aptouch`，路径是 `/system/vendor/bin/aptouch_daemon`（通常不存在）。用 `twrp_aptouch` 这个名字就是为了不和它撞名；原厂那个起不来也不影响我们。
- 若触摸无反应：先 `adb shell getprop init.svc.twrp_aptouch`、`dmesg | grep -i thp`、`ls -l /dev/thp /dev/input`；再考虑把 `start twrp_aptouch` 提前到 `on init`/`on early-fs`，或在 TWRP 启动前 `wait /dev/input/eventX`。
- 若 aptouch 进程起来但触摸无事件：检查是否需要 `hwservicemanager`（原厂 recovery 会 `start hwservicemanager`）；TWRP ramdisk 没有的话可从 stock 拷 `/sbin/hwservicemanager`，策略里有对应域。

### 3.5 USB / ADB（必须 configfs）

- 本机是 MTU3 dual-role，只有 configfs；TWRP 默认 `on early-init setprop sys.usb.configfs 0` 会走 legacy，必失败。
- 后处理把 TWRP `init.rc` 里的 `setprop sys.usb.configfs 0` 改成 `1`；TWRP init 已有 `on fs && sys.usb.configfs=1` 建 gadget、`on property:sys.usb.ffs.ready=1 && sys.usb.config=adb` 绑 ffs.adb 的逻辑。
- 设备端 `sys.usb.controller` 由 init 从 `/sys/class/udc` 读取；TWRP init 是 AOSP init，具备该逻辑。
- `service adbd /system/bin/adbd --root_seclabel=u:r:su:s0`；原厂策略有 `adbd`/`su` 域。
- 建议加 `ro.adb.secure=0`、`ro.debuggable=1` 到 `prop.default`，避免钥匙串问题。

### 3.6 显示

- BoardConfig `TARGET_RECOVERY_PIXEL_FORMAT := "RGBX_8888"`，`TARGET_SCREEN_DENSITY := 480`，`TW_THEME := portrait_hdpi`。
- TWRP 11 的 minui 会按 fb var 自动识别；即使宏写错也能显示，只是可能偏色。
- 背光路径待上机确认（`/sys/class/leds/lcd-backlight/brightness` 或 MTK 的 `mt65xx_leds`）；不确定就先不设 `TW_BRIGHTNESS_PATH`。

### 3.7 明确不做

- 不承诺解密 /data；不做 MTP；不把 fastbootd 放进 TWRP；不刷 recovery 内核；不动 vbmeta（除非 LK 验签失败）。

---

## 4. 具体改动清单

### 4.1 BoardConfig.mk（关键项）

```make
TARGET_ARCH := arm64
TARGET_ARCH_VARIANT := armv8-a
TARGET_CPU_VARIANT := cortex-a55
TARGET_2ND_ARCH := arm
TARGET_2ND_ARCH_VARIANT := armv7-a-neon
TARGET_2ND_CPU_VARIANT := cortex-a55

BOARD_KERNEL_PAGESIZE := 2048
BOARD_KERNEL_BASE := 0x80000000
BOARD_KERNEL_CMDLINE := androidboot.hardware=qcom msm_rtb.filter=0x237 ehci-hcd.park=3 lpm_levels.sleep_disabled=1 androidboot.bootdevice=7824900.sdhci slub_min_objects=12 unmovable_isolate1=2:192M,3:224M,4:256M androidboot.selinux=enforcing buildvariant=user
BOARD_KERNEL_IMAGE_NAME := Image.gz

# 仅供构建；最终镜像会剥掉内核
TARGET_FORCE_PREBUILT_KERNEL := true
TARGET_PREBUILT_KERNEL := $(DEVICE_PATH)/prebuilt/kernel

# 构建期放大，避免 55MB 内核触发 image too large；最终 repack 成 32MB
BOARD_RECOVERYIMAGE_PARTITION_SIZE := 100663296

BOARD_SUPER_PARTITION_SIZE := 7314866176
BOARD_SUPER_PARTITION_GROUPS := huawei_dynamic_partitions
BOARD_HUAWEI_DYNAMIC_PARTITIONS_PARTITION_LIST := system vendor odm hw_product cust
BOARD_HUAWEI_DYNAMIC_PARTITIONS_SIZE := 7310671872

TARGET_RECOVERY_PIXEL_FORMAT := "RGBX_8888"
TARGET_SCREEN_DENSITY := 480
TW_THEME := portrait_hdpi
TW_EXTRA_LANGUAGES := false          # 控制 LK merge 体积
TW_INCLUDE_CRYPTO := false
TW_INCLUDE_FBE := false
TW_EXCLUDE_MTP := true
TW_USE_TOOLBOX := true
TW_NO_SCREEN_BLANK := true
TW_INPUT_BLACKLIST := "hbtp_vm"   # 与原厂 touch 虚拟鼠标同名则屏蔽；没有也无害
```

> `prebuilt/kernel` 放原厂 recovery 内核的 **gzip 版**（`stock_recovery_kernel.bin` 20,266,069 B；BoardConfig 用 `Image.gz`）。构建产物里的内核不会被刷入，仅用于过构建系统；用 gz 是为了让 GitHub 仓库单文件 <25MB、方便网页上传。

### 4.2 recovery.fstab（TWRP v2：设备在前）

> 注意 v2 的 flags 列：整列以 `flags=` 开头，多个 flag 用**逗号**分隔（`Process_TW_Flags()` 对 fstab_ver=2 的 separator 是 `,`，不是 `;`）。不要把 `flags=` 放在中间。

```
# 原始分区
/dev/block/by-name/boot             /boot              emmc   defaults                         flags=backup=1,flashimg=1
/dev/block/by-name/recovery         /recovery          emmc   defaults                         flags=backup=1,flashimg=1
/dev/block/by-name/recovery_ramdisk /recovery_ramdisk  emmc   defaults                         flags=backup=1,flashimg=1
/dev/block/by-name/dtbo             /dtbo              emmc   defaults                         flags=backup=1,flashimg=1
/dev/block/by-name/vbmeta           /vbmeta            emmc   defaults                         flags=backup=1,flashimg=1
/dev/block/by-name/misc             /misc              emmc   defaults                         defaults
/dev/block/by-name/metadata         /metadata          ext4   noatime,nosuid,nodev,discard     flags=backup=1,wait
/dev/block/by-name/cache            /cache             ext4   noatime,nosuid,nodev,discard     flags=wipeingui,wait
/dev/block/by-name/userdata         /data              f2fs   noatime,nosuid,nodev,discard     flags=display="Data",wipeingui,wait

# super 逻辑分区：原生 liblp（挂载点必须与逻辑分区同名）
/dev/block/by-name/system           /system            ext4   ro                               flags=logical,backup=1,wait
/dev/block/by-name/hw_product       /hw_product        erofs  ro                               flags=logical,backup=1,wait
/dev/block/by-name/cust             /cust              erofs  ro                               flags=logical,backup=1,wait
/dev/block/by-name/odm              /odm               erofs  ro                               flags=logical,backup=1,wait
# 逻辑 vendor 故意不写：写它就必须挂 /vendor，会盖掉 LK merge 的 recovery_vendor
```

**备选（loop，需先补策略 xperm）**：把上面 4 行 logical 换成

```
/dev/block/loop0                    /system            ext4   ro                               flags=backup=1,wait
/dev/block/loop1                    /hw_product        erofs  ro                               flags=backup=1,wait
/dev/block/loop2                    /cust              erofs  ro                               flags=backup=1,wait
/dev/block/loop4                    /odm               erofs  ro                               flags=backup=1,wait
```

并在 init 的 `on fs` 里 `exec /system/bin/sh /sbin/loophack.sh`。loop 方案必须先把 `init` 域对 `loop_device` 的 xperm 补上 `0x4c02/0x4c04/0x4c05/0x4c0a`，否则 `losetup -o` 会失败。

注意：

- system 当前是 ext4、其余 erofs；这里写显式类型。TWRP 的 `Check_FS_Type()` 仍会用 blkid 覆盖；若恢复 EMUI 后 system 变 erofs，把 system 那行改成 `erofs`。
- `/super` 不需要写进 fstab：TWRP 检测到 super 后会自己 `Setup_Super_Partition()`，生成 7.3GB 的 raw 备份项；只有外置存储/OTG 才有意义。逻辑分区的 `backup=1` 会被 `Prepare_Super_Volume()` 覆盖成 false（见 §3.3）。
- 逻辑 vendor 的备份见 §6：用 dm/loop 手动映射到 `/vendor_logical`，或在 PC 上按偏移提取。

### 4.3 `init.recovery.mt6853.rc`（设备树 recovery/root/）

> 原厂 recovery 的 cmdline 里 `androidboot.hardware` 可能是 `qcom`（stock header 里就是 qcom），而运行态 `ro.hardware=mt6853`。为防 TWRP 按 `ro.hardware` 找错名字，**同时放一份 `init.recovery.qcom.rc`（内容相同）**。

```rc
# LK 已把 recovery_vendor 合并进 initramfs，/vendor 已存在，禁止再 mount recovery_vendor

on init
    # TWRP 的 init.rc 直接 mount configfs 到 /config，但不建目录
    mkdir /config 0770 shell shell
    setprop sys.usb.configfs 1

on fs
    # 原生 liblp 需要 /dev/device-mapper；先建节点，不依赖 ueventd
    exec /system/bin/sh /sbin/dmnodes.sh
    # 如果改用 loop 备选，再放开这一行（需先补 sepolicy xperm）
    # exec /system/bin/sh /sbin/loophack.sh

service twrp_aptouch /vendor/bin/aptouch_daemon
    class main
    user root
    group root

on fs
    start twrp_aptouch

on boot
    # 调试期强制 ADB；正式版可删
    setprop sys.usb.config adb
```

若 TWRP init 的 `init.rc` 里 `setprop sys.usb.configfs 0` 没被后处理改掉，这里的 `on init` 仍能覆盖（`on init` 在 `on early-init` 之后执行）。

### 4.4 `sbin/dmnodes.sh`（原生 liblp 前置）

```sh
#!/system/bin/sh
# 用 /sys/class/misc/device-mapper/dev 的 major:minor 建节点
DEV=$(cat /sys/class/misc/device-mapper/dev 2>/dev/null)
[ -n "$DEV" ] || exit 0
MAJ=${DEV%%:*}; MIN=${DEV##*:}
mkdir -p /dev/mapper
[ -e /dev/device-mapper ] || mknod /dev/device-mapper c "$MAJ" "$MIN"
[ -e /dev/mapper/control ] || mknod /dev/mapper/control c "$MAJ" "$MIN"
ls -l /dev/device-mapper /dev/mapper/control
```

### 4.5 `sbin/loophack.sh`（仅 loop 备选；要先补策略）

> 原厂策略缺 `LOOP_SET_STATUS64` 的 allowxperm；不补策略这条脚本会 EPERM。**第一版不要启用。**

```sh
#!/system/bin/sh
# 只读映射 super 内的逻辑分区
# 注意：原厂策略缺 LOOP_SET_STATUS64(0x4C04) 的 allowxperm，未补策略时 losetup -o 会 EPERM
S=/dev/block/by-name/super
LOG=/tmp/loophack.log
exec >"$LOG" 2>&1

for i in 0 1 2 3 4; do
    [ -e /dev/block/loop$i ] || mknod /dev/block/loop$i b 7 $i
done

losetup -r -o 2097152    /dev/block/loop0 "$S"   # system
losetup -r -o 3584032768 /dev/block/loop1 "$S"   # hw_product
losetup -r -o 5614075904 /dev/block/loop2 "$S"   # cust
losetup -r -o 5706350592 /dev/block/loop3 "$S"   # vendor
losetup -r -o 6668943360 /dev/block/loop4 "$S"   # odm

for i in 0 1 2 3 4; do
    echo "loop$i: $(losetup /dev/block/loop$i 2>&1)"
done
```

回机后先跑 `lpdump` 复核起始扇区；若 LOS 的 metadata 把后续分区挪了，改这 5 个数字。

### 4.6 sepolicy / contexts

后处理时用原厂文件覆盖 TWRP ramdisk 根目录：

```
sepolicy
plat_file_contexts
plat_property_contexts
plat_service_contexts
plat_seapp_contexts
plat_hwservice_contexts
vendor_file_contexts
vendor_property_contexts
vendor_seapp_contexts
vendor_hwservice_contexts
vendor_service_contexts
```

并按需追加（原厂策略已定义这些 type）：

```
# 仅当需要 TWRP fastbootd 时
/system/bin/fastbootd    u:object_r:rootfs:s0

# 可选：让 recovery 写 ro.twrp.*（不加也不影响主流程）
```

**预置** `/linkerconfig/ld.config.txt`（从 TWRP 的 `/system/etc/ld.config.txt` 复制），避免 init 因不能写 rootfs 文件而复制失败。

若上机出现关键 denial，可在设备上用 Magisk 的 `magiskpolicy` 对原厂 sepolicy 做二进制注入（`--load/--save`），再把新策略塞回 ramdisk；不要试图 `setenforce 0`。

### 4.7 后处理 / 重打包

建议写一个 Python 脚本（离线可跑）：

1. 从 TWRP `recovery.img` 提取 ramdisk（boot v2 → gzip cpio）。
2. 解包 cpio，做以下修改：
   - `init.rc`：`setprop sys.usb.configfs 0` → `1`；
   - 加入 `init.recovery.mt6853.rc` + 同内容 `init.recovery.qcom.rc`、`sbin/dmnodes.sh`（loop 备选再加 `sbin/loophack.sh`）；
   - 覆盖 sepolicy/contexts（§4.6）；
   - 预置 `/linkerconfig/ld.config.txt`；
   - `prop.default` 加 `ro.adb.secure=0`、`ro.debuggable=1`；
   - 放原厂静态 f2fs 工具：`mkfs.f2fs`、`fsck.f2fs_s`、`resizf2fs` → `/system/bin/{mkfs.f2fs,make_f2fs,fsck.f2fs,resize.f2fs}`（都是静态链接，已确认；TWRP 优先用 `mkfs.f2fs`，避免它走 `make_f2fs -g android` 分支）；
   - 可选：放 `/system/bin/fastbootd` 并补 file context。
3. 重新打 cpio（newc），gzip。
4. 读 stock `recovery_ramdisk-current.img` 前 2048 字节作 header，改 `ramdisk_size`。
5. 拼 header + gzip，pad 到 33,554,432，输出。
6. 自检：gzip 能解、cpio 条目数、关键文件存在、`ramdisk_size` 正确、文件总长 33,554,432。

### 4.8 刷入 / 回滚

```bash
# 备份（已有 baseline，仍建议再 dd 一份并比对 sha）
adb shell su -c 'dd if=/dev/block/by-name/recovery_ramdisk of=/tmp/rr.img bs=1M'
adb pull /tmp/rr.img

# 刷入
adb reboot bootloader
fastboot flash recovery_ramdisk twrp_recovery_ramdisk.img
fastboot reboot            # 先回系统
adb reboot recovery        # 再进 recovery（或 misc 写 boot-recovery）

# 回滚
fastboot flash recovery_ramdisk stock_recovery_ramdisk-current.img
# 或 BROM/mtkclient 写回同一镜像

# 若一直自动进 recovery（misc BCB 残留），清 BCB 后再重启
fastboot flash misc ROM/work/misc_zero.bin
```

若 LK 验签导致不进 TWRP：

```bash
# 用 avbtool 生成关闭校验的 recovery_vbmeta（flags=2）
python ROM/tools/avbtool.py make_vbmeta_image --flags 2 --output recovery_vbmeta_noverify.img
fastboot flash recovery_vbmeta recovery_vbmeta_noverify.img
```

（先确认解锁状态为 orange；大概率不需要。）

---

## 5. 风险与缓解

| 风险 | 概率/影响 | 缓解 |
|---|---|---|
| LK merge 超限（TWRP ramdisk + vendor > 96MB） | 中 / 起不来 | 关 `TW_EXTRA_LANGUAGES`、删多余主题语言；实测 TWRP cpio 大小后再定；必要时精简 recovery_vendor（可回滚） |
| TWRP ramdisk 压缩后 > 32MB | 中 / 刷不进 | 关语言包、`TW_EXCLUDE_MTP`、删未用主题；用 gzip（不要 xz） |
| 原厂策略在 init 阶段有 denial | 中 / 卡启动 | 用 `dmesg`/`adb` 看 AVC；预置 ld.config；用 magiskpolicy 注入 allow；不要 permissive |
| 触摸不起来 | 中 / 只能按键 | 检查 `init.svc.twrp_aptouch`、`/dev/thp`、`/vendor/firmware/ts`；把 `start twrp_aptouch` 提前；确认 LK merge 生效 |
| 原生 liblp 在 `CreateLogicalPartitions()` 崩 | 中 / 黑屏重启 | 先建 `/dev/device-mapper`；不行再退回 loop（需补 xperm） |
| loop 偏移被 LOS metadata 改动 | 低 / 挂载失败 | 上机先 `lpdump`；原生 liblp 自适应 metadata，优先 |
| 原厂策略缺 `LOOP_SET_STATUS64` xperm | 高（若用 loop）/ 挂载失败 | 主方案不用 loop；要用就先 `magiskpolicy`/`sepolicy-inject` 补 `0x4c04` 等 |
| 显示不亮/偏色 | 低 / 可用但难看 | TWRP 自动识别 fb；确认 `ro.minui.pixel_format` 与 fb var；必要时换 `TARGET_RECOVERY_PIXEL_FORMAT` |
| AVB 验签 | 低 / 不进 TWRP | 刷 flags=2 的 recovery_vbmeta；保留 stock 备份 |
| 数据丢失 | 低（只刷 recovery_ramdisk） | 不动 userdata/metadata；TWRP 里不要点 Format Data；先备份 |
| 变砖 | 很低 | recovery_ramdisk 与系统启动独立；最坏 BROM 写回 stock 镜像 |

---

## 6. 手机回来后验证清单（按顺序）

```bash
# 0) 记录当前状态
adb shell su -c 'getprop ro.boot.hardware; getprop ro.hardware; cat /proc/cmdline'
adb shell su -c 'ls -l /sys/class/udc; for f in /sys/class/udc/*; do echo $f; done'
adb shell su -c 'cat /sys/class/graphics/fb0/virtual_size; cat /sys/class/graphics/fb0/bits_per_pixel'
adb shell su -c 'ls -l /sys/class/leds; cat /sys/class/leds/lcd-backlight/max_brightness 2>/dev/null'
adb shell su -c 'ls -l /dev/thp /dev/touch /dev/input 2>&1'
adb shell su -c 'ls -l /dev/block/by-name/super /dev/block/by-name/recovery_ramdisk'

# 1) 复核 super 布局（有 lpdump 就用，没有就 dump 2MB metadata 到 PC 用 ROM/tools 解析）
adb shell su -c 'lpdump --slot 0 /dev/block/by-name/super' 2>&1 | head -80
# 或：
adb shell su -c 'dd if=/dev/block/by-name/super of=/tmp/lp_meta.bin bs=4096 count=512'
adb pull /tmp/lp_meta.bin

# 2) 备份 recovery_ramdisk + 校验
adb shell su -c 'dd if=/dev/block/by-name/recovery_ramdisk of=/tmp/rr.img bs=1M'
adb pull /tmp/rr.img
sha256sum rr.img   # 与 baseline SHA256SUMS 比对（stock 时）

# 3) 刷 TWRP 后第一轮只看四件事
#    - 屏幕是否亮、是否出 TWRP 界面
#    - `adb devices` 是否认
#    - `adb shell` 后 `getprop init.svc.twrp_aptouch`、`ls /vendor/bin/aptouch_daemon`
#    - `adb shell` 后 `ls -l /dev/device-mapper /dev/block/dm-*`、`mount | grep dm-`
```

第一轮不要做任何写操作；确认显示/ADB/触摸/dm 挂载后再备份 boot。若 dm 映射失败，再看 `/tmp/loophack.log`（loop 备选）。

---

## 7. 备选路线

1. **文章预编译 TWRP 提取 ramdisk**
   - 下载文章蓝奏云镜像（提取码 3qox / 476j），在隔离目录解包；
   - 若它是含内核的 88MB 镜像，只取 ramdisk；
   - 必改：`init.rc` 的 configfs、QCOM USB 控制器/路径、fstab 偏移与 mount 点、sepolicy 换原厂、去掉 `mount recovery_vendor`；
   - 优点：省构建；缺点：TWRP 二进制为 SD690 编译，显示/触摸/输入行为未知。

2. **自编内核（仅当原厂策略实在挡不住）**
   - 华为开源仓库 `HwFans/MXWM_AN00_02_HM_opensource`（MXW-AN00，同 MT6853 平台）可作内核源码参考；
   - 打开 `CONFIG_SECURITY_SELINUX_DEVELOP=y` 后可 permissive，彻底绕开策略；
   - 代价：MTK 内核 + DTB + 签名/AVB，工作量和变砖风险都高，非必要不做。

3. **现有 SP200 设备树**
   - `KevinLmK0702/twrp_device_huawei-mt6853`（分支 `SP200`）是 twrpdtgen 生成的骨架；
   - 问题：`BOARD_SUPER_PARTITION_SIZE` 写成 9,126,805,504（本机 7,314,866,176）；没有 `prebuilt/kernel`；fstab 是旧的静态 by-name 写法、没有动态分区；没有 pixel format / touch / init / sepolicy 方案；
   - 可以当目录骨架，但配置基本要重写。

4. **论坛现成包**
   - 可搜“COCO-AN00 TWRP”“畅享20 Plus TWRP”“SP200 TWRP”；若有同平台成品，优先提取 ramdisk 适配，风险最低。

---

## 8. 参考

- 文章原文：`TWRP/info.txt`
- 文章设备树：`https://github.com/hmjz7371/android_device_huawei_nova9z`
- SP200 骨架树：`https://github.com/KevinLmK0702/twrp_device_huawei-mt6853`（分支 `SP200`）
- 本机 baseline：`ROM/baseline-2026-09-02/2026-09-02_COCO-AN00_11.0.1.170_rooted-baseline/`
- 本机分析产物：`TWRP/work/`（stock ramdisk 解包、内核 config、sepolicy 查询脚本）
- super 布局：`00-manifest/lpdump-super.txt`、`KNOWN-FACTS.md` §2.2
- SELinux：`TWRP/work/stock_recovery_ramdisk/sepolicy`（setools 查询结果见 §2.4）
