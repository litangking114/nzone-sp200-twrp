#!/system/bin/sh
# 为 TWRP 的原生 liblp/libdm 准备 /dev/device-mapper 节点。
# 由 init.recovery.mt6853.rc 的 on fs 以 init 域执行（exec，阻塞到脚本结束）。
# 原厂策略：init 对 dm_device:chr_file 有 rw，dev_type:dir 有 create。

LOG=/tmp/dmnodes.log
exec >"$LOG" 2>&1

# 保险：给 TWRP configfs 一个确定的 UDC 名（AOSP init 通常自己会设）
UDC=$(ls /sys/class/udc 2>/dev/null | head -n 1)
if [ -n "$UDC" ]; then
    setprop sys.usb.controller "$UDC"
    echo "sys.usb.controller=$UDC"
fi

DEV=$(cat /sys/class/misc/device-mapper/dev 2>/dev/null | tr -d ' \n\r')
if [ -z "$DEV" ]; then
    echo "no /sys/class/misc/device-mapper/dev"
    exit 0
fi

MAJ=${DEV%%:*}
MIN=${DEV##*:}
echo "device-mapper major:minor = $MAJ:$MIN"

mkdir -p /dev/mapper

if [ ! -e /dev/device-mapper ]; then
    mknod /dev/device-mapper c "$MAJ" "$MIN"
fi
if [ ! -e /dev/mapper/control ]; then
    mknod /dev/mapper/control c "$MAJ" "$MIN"
fi

ls -l /dev/device-mapper /dev/mapper/control
