#!/bin/bash
S="/mnt/d/Desktop/Zheteng/Andorid/Devices/NZONE/TWRP/work/stock_recovery_ramdisk/sepolicy"
echo "init recovery_socket"; sesearch -A -s init -t recovery_socket -c sock_file "$S" 2>&1 | head -6
echo "recovery recovery_socket"; sesearch -A -s recovery -t recovery_socket -c sock_file "$S" 2>&1 | head -6
echo "file ctx recovery socket"; grep -a "socket/recovery" /mnt/d/Desktop/Zheteng/Andorid/Devices/NZONE/TWRP/work/stock_recovery_ramdisk/plat_file_contexts
