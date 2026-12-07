#!/bin/bash
S="/mnt/d/Desktop/Zheteng/Andorid/Devices/NZONE/TWRP/work/stock_recovery_ramdisk/sepolicy"
echo "recovery -> recovery_exec"; sesearch -A -s recovery -t recovery_exec -c file "$S" 2>&1 | head -8
echo "type recovery_exec"; seinfo -x -t recovery_exec "$S" 2>&1 | head -6
