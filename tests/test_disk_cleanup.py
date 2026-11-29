"""Exercise disk cleanup retries against real files, hashes and deletion audits."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import drive_helper as helper
from core import DriveItemMissing, Transfers
from tests.test_transfer import FakeHardware

DEVICE='8:1:0123456789abcdef'


class DiskCleanupTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.hw=FakeHardware(self.temp.name)
        self.config=self.root/'config.json';self.config.write_text('{}')
        self.commands=[];self.fail_restore=False
        self.hw.delete_verified=self.delete_file
        self.engine=Transfers(self.hw,self.root/'history.json')
        (self.hw.src/'first.jpg').write_bytes(b'first')
        (self.hw.src/'second.mp4').write_bytes(b'second')
        # Explicit files make the manifest order deterministic across filesystems.
        self.engine.start(DEVICE,['first.jpg','second.mp4'],layout='original');self.job=self.wait()
        self.assertEqual(self.job['state'],'complete',self.job)

    def tearDown(self):
        self.wait();self.temp.cleanup()

    def wait(self):
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            if self.engine.operation.acquire(False):
                self.engine.operation.release();return self.engine.snapshot()[0]
            time.sleep(.005)
        self.fail('Operation did not finish')

    def command(self,args):
        self.commands.append(args)
        if 'remount,ro,nosuid,nodev,noexec' in args:
            for fd in Path('/proc/self/fd').iterdir():
                try:
                    if os.readlink(fd).startswith(str(self.hw.src)):
                        self.assertNotEqual(os.stat(fd).st_nlink,0,'Removed original still open during RO remount')
                except FileNotFoundError:pass
            if self.fail_restore:
                self.fail_restore=False
                raise RuntimeError('simulated RO restoration failure')

    def delete_file(self,device,entry,check,progress,verified=None):
        def emit(event):
            if 'bytes' in event:progress(event['bytes'])
            if event.get('ready'):verified()
        with patch.object(helper,'validate_mount'),patch.object(helper,'nas_root',side_effect=lambda c:self.hw.nas()), \
                patch.object(helper,'command',side_effect=self.command),patch.object(helper.os.path,'ismount',return_value=True):
            result=helper.delete_file({},self.hw.src,entry,config_path=str(self.config),
                                      emit=emit,check=check,confirm=lambda:{'delete':True})
        if result=={'missing':True}:raise DriveItemMissing(entry['path'])
        self.assertEqual(result,{'deleted':True})

    def delete(self):
        token=self.engine.prepare_delete(self.job['id'])
        self.engine.delete_verified(token['token'],token['confirmation'])
        return self.wait()['cleanup']

    def backup(self,name):return self.hw.dst/self.job['destination']/'data'/name

    def audit(self):
        path=self.hw.dst/self.job['destination']/'deleted.jsonl'
        return [json.loads(line)['path'] for line in path.read_text().splitlines()]

    def test_success_closes_removed_files_restores_ro_and_records_both_deletions(self):
        c=self.delete()
        self.assertEqual((c['state'],c['files'],c['verified_files'],c['missing_files']),('complete',2,2,0))
        self.assertEqual((c['bytes'],c['phase_bytes'],c['total_bytes']),(11,22,22))
        self.assertEqual(self.audit(),['first.jpg','second.mp4'])
        self.assertEqual(list(self.hw.src.iterdir()),[])
        self.assertEqual(self.backup('first.jpg').read_bytes(),b'first')
        self.assertEqual(self.backup('second.mp4').read_bytes(),b'second')

    def test_uncertain_unlink_retry_checks_absent_backup_and_deletes_only_remaining(self):
        self.fail_restore=True;c=self.delete()
        self.assertEqual((c['state'],c['files']),('failed',0))
        self.assertFalse((self.hw.src/'first.jpg').exists())
        self.assertTrue((self.hw.src/'second.mp4').exists())
        self.assertEqual(self.commands[-1][0],'/usr/bin/umount');self.assertEqual(self.audit(),[])
        self.commands=[];c=self.delete()
        self.assertEqual((c['state'],c['files'],c['verified_files'],c['missing_files']),('complete_with_missing',1,1,1))
        self.assertEqual((c['bytes'],c['phase_bytes'],c['total_bytes']),(6,17,17))
        self.assertEqual(c['missing_paths'],['first.jpg']);self.assertEqual(self.audit(),['second.mp4'])
        self.assertEqual(len(self.commands),2)
        # The missing item has no receipt: reappearance is checked afresh.
        self.engine=Transfers(self.hw,self.root/'history.json')
        self.assertEqual(self.engine.snapshot()[0]['cleanup'],c)
        (self.hw.src/'first.jpg').write_bytes(b'changed');c=self.delete()
        self.assertEqual(c['state'],'failed');self.assertTrue((self.hw.src/'first.jpg').exists())
        (self.hw.src/'first.jpg').write_bytes(b'first');c=self.delete()
        self.assertEqual((c['state'],c['files'],c['previous_deleted_files']),('complete',1,1))
        self.assertEqual(self.audit(),['second.mp4','first.jpg'])

    def test_missing_or_corrupt_backup_stops_before_other_original_deletion(self):
        (self.hw.src/'first.jpg').unlink()
        for corrupt in (True,False):
            if corrupt:self.backup('first.jpg').write_bytes(b'corrupt')
            else:self.backup('first.jpg').unlink()
            c=self.delete()
            self.assertEqual((c['state'],c['files'],c['missing_files']),('failed',0,0))
            self.assertTrue((self.hw.src/'second.mp4').exists())
            self.assertEqual(self.commands,[]);self.assertEqual(self.audit(),[])

    def test_generic_errors_are_not_absence_and_do_not_continue(self):
        for error in (FileNotFoundError('disconnected'),PermissionError('denied'),OSError('I/O error'),DriveItemMissing('wrong-path')):
            with patch.object(self.hw,'delete_verified',side_effect=error):c=self.delete()
            self.assertEqual((c['state'],c['files'],c['missing_files']),('failed',0,0))
            self.assertEqual(len(list(self.hw.src.iterdir())),2)

    def test_all_absent_verifies_only_backups_without_deletion_receipts(self):
        for path in self.hw.src.iterdir():path.unlink()
        c=self.delete()
        self.assertEqual((c['state'],c['files'],c['verified_files'],c['missing_files']),('complete_with_missing',0,0,2))
        self.assertEqual((c['bytes'],c['phase_bytes'],c['total_bytes']),(0,11,11))
        self.assertEqual(self.audit(),[]);self.assertEqual(self.commands,[])
