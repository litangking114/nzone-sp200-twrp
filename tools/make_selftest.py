import os, sys, stat
sys.path.insert(0, os.path.abspath('tools'))
from bootimg_tools import CpioEntry, write_cpio, compress_ramdisk_gzip, build_ramdisk_only_image, read_file

root = 'out/selftest_root'
os.makedirs(root, exist_ok=True)

def w(p, data, mode=0o644, symlink=False):
    full = os.path.join(root, p)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    if symlink:
        if os.path.lexists(full):
            os.unlink(full)
        os.symlink(data, full)
    else:
        with open(full, 'wb') as f:
            f.write(data if isinstance(data, bytes) else data.encode())
        os.chmod(full, mode)

w('init.rc', '''import /init.recovery.${ro.hardware}.rc

on early-init
    setprop sys.usb.configfs 0

service recovery /sbin/recovery
    seclabel u:r:recovery:s0

service adbd /system/bin/adbd --root_seclabel=u:r:su:s0
    seclabel u:r:adbd:s0
''', 0o750)
w('prop.default', 'ro.secure=1\nro.adb.secure=1\nro.debuggable=0\n# test\n', 0o644)
w('system/bin/recovery', b'fake twrp recovery\n', 0o750)
w('init.recovery.service.rc', 'on boot\n\nservice recovery /system/bin/recovery\n    socket recovery stream 422 system system\n    seclabel u:r:recovery:s0\n', 0o644)
w('sbin/busybox', b'fake busybox\n', 0o755)
w('system/bin/init', b'fake init\n', 0o755)
w('system/bin/adbd', b'fake adbd\n', 0o755)
w('system/etc/ld.config.txt', 'dir.system = /system\n', 0o644)
w('twres/fonts/test.txt', 'font\n', 0o644)
w('etc', 'system/etc', symlink=True)
w('init', 'system/bin/init', symlink=True)
w('sepolicy', b'fake twrp policy', 0o644)
w('plat_file_contexts', '/sbin(/.*)? u:object_r:rootfs:s0\n', 0o644)

entries = []
ino = 100
for dirpath, dirnames, filenames in os.walk(root):
    rel = os.path.relpath(dirpath, root).replace(os.sep, '/')
    if rel != '.':
        entries.append(CpioEntry(rel, stat.S_IFDIR | 0o755, ino=ino, nlink=2))
        ino += 1
    for name in filenames:
        p = os.path.join(dirpath, name)
        relp = os.path.relpath(p, root).replace(os.sep, '/')
        st = os.lstat(p)
        if stat.S_ISLNK(st.st_mode):
            entries.append(CpioEntry(relp, stat.S_IFLNK | 0o777, data=os.readlink(p).encode(), ino=ino))
        else:
            entries.append(CpioEntry(relp, stat.S_IFREG | (st.st_mode & 0o7777), data=open(p, 'rb').read(), ino=ino))
        ino += 1

cpio = write_cpio(entries)
gz = compress_ramdisk_gzip(cpio)
stock = read_file('../ROM/baseline-2026-09-02/2026-09-02_COCO-AN00_11.0.1.170_rooted-baseline/01-boot-chain/recovery_ramdisk-current.img')
img = build_ramdisk_only_image(stock[:2048], gz, 1024 * 1024)
open('out/selftest_twrp.img', 'wb').write(img)
print('synthetic', len(cpio), len(gz), len(img))
