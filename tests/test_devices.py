import copy
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import drive_helper


def disk(name='/dev/sda', tran='usb', mounted=None, fs='exfat'):
    return {"name":name,"type":"disk","tran":tran,"rm":False,"size":100000000,"fstype":None,"label":None,"serial":"SERIAL","uuid":None,"maj:min":"8:0","mountpoints":[None],"children":[{"name":name+'1',"type":"part","tran":None,"size":90000000,"fstype":fs,"label":"FILES","uuid":"UUID","maj:min":"8:1","mountpoints":[mounted]}]}


class DeviceTest(unittest.TestCase):
    def scan(self, data):
        with patch('drive_helper.command',return_value=json.dumps({'blockdevices':data})):
            return drive_helper.scan()

    def test_only_usb_devices(self):
        devices = self.scan([disk(),disk('/dev/mmcblk0','mmc','/'),disk('/dev/nvme0n1','nvme',None)])
        self.assertEqual(len(devices),1)
        self.assertTrue(devices[0]['usable'])

    def test_whole_device_vfat_without_partition_table(self):
        d=disk(fs='vfat');d.pop('children')
        d.update(fstype='vfat',uuid='BINOCULAR-STORAGE')
        devices=self.scan([d])
        self.assertEqual(len(devices),1)
        self.assertTrue(devices[0]['usable'])
        self.assertEqual(devices[0]['node'],'/dev/sda')
        self.assertEqual(devices[0]['filesystem'],'vfat')

    def test_usb_boot_disk_and_mounted_disks_blocked(self):
        for mounted in ('/','/boot/firmware','/media/other'):
            self.assertFalse(self.scan([disk(mounted=mounted)])[0]['usable'])

    def test_mounted_sibling_blocks_entire_usb_disk(self):
        d = disk()
        sibling=copy.deepcopy(d['children'][0])
        sibling.update(name='/dev/sda2',**{'maj:min':'8:2','mountpoints':['/']})
        d['children'].append(sibling)
        self.assertTrue(all(not x['usable'] for x in self.scan([d])))

    def test_encrypted_filesystem_blocked(self):
        self.assertFalse(self.scan([disk(fs='crypto_LUKS')])[0]['usable'])

    def test_replaced_device_changes_identifier(self):
        d=disk();first=self.scan([d])[0]['id']
        d['children'][0]['uuid']='REPLACED'
        self.assertNotEqual(first,self.scan([d])[0]['id'])

    def test_helper_rejects_arguments(self):
        with patch('drive_helper.scan',return_value=[]):
            for action,token in [('shell','8:1'),('mount','../../etc'),('eject','--all')]:
                with self.assertRaises(ValueError):
                    drive_helper.perform(action,token)


class MountRootTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.root=self.base/'managed-drives'
        root_patch=patch.object(drive_helper,'ROOT',self.root)
        root_patch.start();self.addCleanup(root_patch.stop)
        # Tests run unprivileged. Only root ownership is simulated; directory
        # creation, no-follow opens, chmod and permission assertions are real.
        real_fstat=os.fstat
        def root_owned(fd):
            values=list(real_fstat(fd));values[4]=0
            return os.stat_result(values)
        owner_patch=patch('drive_helper.os.fstat',side_effect=root_owned)
        owner_patch.start();self.addCleanup(owner_patch.stop)

    def mode(self,path):return stat.S_IMODE(path.stat().st_mode)

    def test_service_umask_does_not_block_parent_and_remains_private(self):
        previous=os.umask(0o077)
        try:
            drive_helper.prepare_mount_root()
            self.assertEqual(self.mode(self.root),0o755)
            probe=self.root/'private-file';probe.write_bytes(b'private')
            self.assertEqual(self.mode(probe),0o600)
            self.assertEqual(self.mode(self.base),0o700)
        finally:os.umask(previous)

    def test_existing_root_repaired_without_changing_children(self):
        self.root.mkdir(mode=0o700)
        child=self.root/'mounted-volume';child.mkdir(mode=0o700)
        source=child/'clip.MP4';source.write_bytes(b'original');source.chmod(0o600)
        for _ in range(2):
            drive_helper.prepare_mount_root()
            self.assertEqual(self.mode(self.root),0o755)
            self.assertEqual(self.mode(child),0o700)
            self.assertEqual(self.mode(source),0o600)
            self.assertEqual(source.read_bytes(),b'original')

    def test_symlink_root_refused_without_chmod_of_target(self):
        outside=self.base/'elsewhere';outside.mkdir(mode=0o700)
        self.root.symlink_to(outside,target_is_directory=True)
        with patch('drive_helper.os.fchmod') as chmod:
            with self.assertRaises(OSError):drive_helper.prepare_mount_root()
            chmod.assert_not_called()
        self.assertEqual(self.mode(outside),0o700)

    def test_non_root_owned_directory_refused_before_chmod(self):
        self.root.mkdir(mode=0o700)
        with patch('drive_helper.os.fstat',return_value=SimpleNamespace(st_uid=1234)), patch('drive_helper.os.fchmod') as chmod:
            with self.assertRaisesRegex(ValueError,'owned by root'):drive_helper.prepare_mount_root()
            chmod.assert_not_called()
        self.assertEqual(self.mode(self.root),0o700)

    def mount(self,already_mounted):
        token='8:0:0123456789abcdef';target=self.root/token.replace(':','-')
        if already_mounted:
            self.root.mkdir(mode=0o700);target.mkdir(mode=0o700)
        device=dict(id=token,node='/dev/sda',usable=True,major='8:0',filesystem='vfat',
                    mounts=[str(target)] if already_mounted else [])
        real_stat=os.stat
        def device_stat(path,*args,**kwargs):
            if str(path)=='/dev/sda':return SimpleNamespace(st_mode=stat.S_IFBLK,st_rdev=os.makedev(8,0))
            return real_stat(path,*args,**kwargs)
        previous=os.umask(0o077)
        try:
            with patch('drive_helper.scan',return_value=[device]), patch('drive_helper.os.stat',side_effect=device_stat), \
                    patch('drive_helper.pwd.getpwnam',return_value=SimpleNamespace(pw_uid=1234,pw_gid=1234)), \
                    patch('drive_helper.command') as command, patch('drive_helper.validate_mount') as validate:
                result=drive_helper.perform('mount',token)
                self.assertEqual(result,{'path':str(target)})
                self.assertEqual(self.mode(self.root),0o755)
                validate.assert_called_once_with(device,target)
                if already_mounted:
                    command.assert_not_called()
                    self.assertEqual(self.mode(target),0o700)
                else:
                    command.assert_called_once_with(['/usr/bin/mount','-t','vfat','-o',
                        'ro,nosuid,nodev,noexec,uid=1234,gid=1234,umask=0077','--','/dev/sda',str(target)])
        finally:os.umask(previous)

    def test_new_whole_device_mount_keeps_source_protections(self):self.mount(False)

    def test_existing_mount_parent_repaired_without_remount(self):self.mount(True)


if __name__ == '__main__':
    unittest.main()
