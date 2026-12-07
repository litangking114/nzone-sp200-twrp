#!/system/bin/sh
# 备选方案：按 super 内偏移建立只读 loop 映射。
#
# ！！默认不要启用！！
# 本机原厂 sepolicy 对 init 的 loop_device:blk_file allowxperm 只有
#   { 0x4c00-0x4c01 0x4c03 0x4c08-0x4c09 0x4c82 }
# 缺少 LOOP_SET_STATUS64(0x4C04)，losetup -o 会 EPERM。
# 要使用本脚本，必须先用 magiskpolicy/sepolicy-inject 给 init 补：
#   allowxperm init loop_device:blk_file ioctl { 0x4c02 0x4c04 0x4c05 0x4c0a }
# 然后让 init.recovery.mt6853.rc 的 on fs 执行本脚本，并改用 loop fstab。
#
# 偏移与 stock super 一致（当前 LOS 只缩小了 system，起始扇区未变）：
#   system      2,097,152
#   hw_product  3,584,032,768
#   cust        5,614,075,904
#   vendor      5,706,350,592   (本方案不挂 /vendor，仅备份用)
#   odm         6,668,943,360

S=/dev/block/by-name/super
LOG=/tmp/loophack.log
exec >"$LOG" 2>&1

for i in 0 1 2 3 4; do
    [ -e /dev/block/loop$i ] || mknod /dev/block/loop$i b 7 $i
done

losetup -r -o 2097152    /dev/block/loop0 "$S"
losetup -r -o 3584032768 /dev/block/loop1 "$S"
losetup -r -o 5614075904 /dev/block/loop2 "$S"
losetup -r -o 5706350592 /dev/block/loop3 "$S"
losetup -r -o 6668943360 /dev/block/loop4 "$S"

for i in 0 1 2 3 4; do
    echo "loop$i: $(losetup /dev/block/loop$i 2>&1)"
done
