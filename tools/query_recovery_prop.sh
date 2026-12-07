#!/bin/bash
S="/mnt/d/Desktop/Zheteng/Andorid/Devices/NZONE/TWRP/work/stock_recovery_ramdisk/sepolicy"
echo "recovery -> recovery_prop"; sesearch -A -s recovery -t recovery_prop -c property_service -p set "$S" 2>&1 | head -4
echo "recovery -> default_prop"; sesearch -A -s recovery -t default_prop -c property_service -p set "$S" 2>&1 | head -4
echo "recovery -> exported_default_prop"; sesearch -A -s recovery -t exported_default_prop -c property_service -p set "$S" 2>&1 | head -4
