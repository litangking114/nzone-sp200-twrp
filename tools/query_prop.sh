#!/bin/bash
S="/mnt/d/Desktop/Zheteng/Andorid/Devices/NZONE/TWRP/work/stock_recovery_ramdisk/sepolicy"
echo "init -> exported2_system_prop"
sesearch -A -s init -t exported2_system_prop -c property_service -p set "$S" 2>&1 | head -6
echo "init -> default_prop"
sesearch -A -s init -t default_prop -c property_service -p set "$S" 2>&1 | head -6
echo "init -> exported_system_radio_prop"
sesearch -A -s init -t exported_system_radio_prop -c property_service -p set "$S" 2>&1 | head -6
