#!/bin/bash
S="/mnt/d/Desktop/Zheteng/Andorid/Devices/NZONE/TWRP/work/stock_recovery_ramdisk/sepolicy"
echo "init dev_type lnk"; sesearch -A -s init -t dev_type -c lnk_file "$S" 2>&1 | head -8
echo "init block_device lnk"; sesearch -A -s init -t block_device -c lnk_file "$S" 2>&1 | head -8
